import logging
import threading
from datetime import datetime, timedelta
from typing import Optional

from sqlalchemy import and_, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import (
    ESCALATIONS_FROM,
    ESCALATION_SWEEP_MINUTES,
    JOB_FINISH_GRACE_HOURS,
    JOB_START_GRACE_HOURS,
    STRIKES_TO_SUSPEND,
    STRIKE_WINDOW_DAYS,
    SUSPENSION_DAYS,
)
from app import disputes
from app.database import SessionLocal
from app.models.booking import Booking
from app.models.booking_detail import BookingDetail
from app.models.escalation import Complaint, PartnerEscalation
from app.models.partner import Partner


# =========================================================
# PARTNER ESCALATIONS
# A partner's first escalation in STRIKE_WINDOW_DAYS is a warning; the
# rest are strikes. STRIKES_TO_SUSPEND strikes in that window hide the
# partner from customers for SUSPENSION_DAYS. Every escalation also
# lowers their reliability score (see Partner.reliability_score).
# =========================================================

logger = logging.getLogger(__name__)

WARNING = "WARNING"
STRIKE = "STRIKE"


def _active_since(db: Session, partner_id, days: float, severity: str = None):
    query = db.query(PartnerEscalation).filter(
        PartnerEscalation.partner_id == partner_id,
        PartnerEscalation.status == "ACTIVE",
        PartnerEscalation.created_at > datetime.utcnow() - timedelta(days=days)
    )

    if severity:
        query = query.filter(PartnerEscalation.severity == severity)

    return query


def is_suspended(partner: Partner) -> bool:
    return bool(
        partner.suspended_until and partner.suspended_until > datetime.utcnow()
    )


def is_deactivated(partner: Partner) -> bool:
    return partner.deactivated_at is not None


def can_take_bookings(partner: Partner) -> bool:
    # Neither suspended for strikes nor removed by GigEzee
    if is_suspended(partner) or is_deactivated(partner):
        return False

    # Once GigEzee requires it, only partners whose ID check was approved
    # (BUG-15); off by default until existing partners are verified
    from app.app_config import setting

    if setting("require_verified_partner") >= 1:
        return (getattr(partner, "id_check_status", None) or "").upper() == "VERIFIED"

    return True


def _india_time(value: datetime) -> str:
    """A stored UTC time as partners read it, e.g. "14 Dec, 4:30 PM"."""
    local = value + timedelta(hours=5, minutes=30)
    hour = local.strftime("%I").lstrip("0")
    return f"{local.day} {local:%b}, {hour}:{local:%M %p}"


def _tell_partner(db: Session, partner: Partner, title: str, text: str, email: tuple) -> None:
    # Imported here: messaging reads settings, which import the database
    from app import messaging
    from app.models.user import User

    messaging.notify(
        db, db.get(User, partner.user_id), "partner", title, text,
        screen="partner", tab="home", email=email,
    )


def refresh_suspension(db: Session, partner: Partner, new_strike: bool, reason: Optional[str] = None):
    """
    Suspend the partner when a new strike takes them to the limit, and
    lift the suspension if an overturn takes them back under it. Either
    way the partner is told.
    """
    strikes = _active_since(db, partner.id, STRIKE_WINDOW_DAYS, STRIKE).count()

    if strikes < STRIKES_TO_SUSPEND:
        if is_suspended(partner):
            partner.suspended_until = None
            _tell_partner(
                db, partner, "Your suspension is lifted",
                "A strike was overturned, so you can get new jobs again. Go online when you're ready.",
                ("partner_suspension_lifted", {}),
            )
    elif new_strike and not is_suspended(partner):
        partner.suspended_until = (
            datetime.utcnow() + timedelta(days=SUSPENSION_DAYS)
        )
        # Stop new requests reaching them straight away
        partner.is_online = False

        until = _india_time(partner.suspended_until)
        latest = (reason or "").strip().rstrip(".") or "a strike from GigEzee"
        _tell_partner(
            db, partner, f"You're suspended until {until}",
            f"You have {strikes} strikes in the last {STRIKE_WINDOW_DAYS:g} days, so you won't "
            f"get new jobs until then. Latest: {latest}.",
            ("partner_suspended", {
                "until": until, "strikes": strikes, "days": f"{STRIKE_WINDOW_DAYS:g}", "reason": latest,
            }),
        )


def penalize(
    db: Session,
    partner: Partner,
    source: str,
    reason: str,
    booking_id=None,
    complaint_id=None,
    severity: Optional[str] = None
) -> Optional[PartnerEscalation]:
    """
    Record an escalation on the partner. Returns None if this job was
    already escalated for the same reason. The caller commits.
    """
    if severity not in (WARNING, STRIKE):
        earlier = _active_since(db, partner.id, STRIKE_WINDOW_DAYS).count()
        severity = WARNING if earlier == 0 else STRIKE

    escalation = PartnerEscalation(
        partner_id=partner.id,
        booking_id=booking_id,
        complaint_id=complaint_id,
        source=source,
        severity=severity,
        reason=reason
    )

    # A savepoint, so a duplicate only undoes this escalation
    try:
        with db.begin_nested():
            db.add(escalation)
    except IntegrityError:
        return None

    refresh_suspension(db, partner, new_strike=severity == STRIKE, reason=reason)

    return escalation


def _escalations_start() -> datetime:
    try:
        return datetime.fromisoformat(ESCALATIONS_FROM)
    except ValueError:
        return datetime.utcnow()


def _overdue_jobs(db: Session, status: str, source: str, grace_hours: float):
    # Jobs in this state past the grace period, not yet escalated for it
    overdue_before = datetime.utcnow() - timedelta(hours=grace_hours)

    return (
        db.query(Booking, Partner)
        .join(Partner, Partner.id == Booking.partner_id)
        .outerjoin(BookingDetail, BookingDetail.booking_id == Booking.id)
        .outerjoin(
            PartnerEscalation,
            and_(
                PartnerEscalation.booking_id == Booking.id,
                PartnerEscalation.source == source
            )
        )
        .filter(
            Booking.status == status,
            Booking.booking_time >= _escalations_start(),
            Booking.booking_time < overdue_before,
            # A job staff arranged late is timed from when the partner got it
            or_(
                BookingDetail.accepted_at.is_(None),
                BookingDetail.accepted_at < overdue_before
            ),
            PartnerEscalation.id.is_(None)
        )
        .all()
    )


def sweep(db: Session) -> int:
    """Escalate overdue jobs and unanswered complaints. Returns how many."""
    count = 0

    for booking, partner in _overdue_jobs(
        db, "ACCEPTED", "JOB_NOT_STARTED", JOB_START_GRACE_HOURS
    ):
        if penalize(
            db, partner, "JOB_NOT_STARTED",
            f"Accepted job not started within {JOB_START_GRACE_HOURS:g} "
            "hours of the booked time.",
            booking_id=booking.id
        ):
            count += 1

    for booking, partner in _overdue_jobs(
        db, "IN_PROGRESS", "JOB_NOT_FINISHED", JOB_FINISH_GRACE_HOURS
    ):
        if penalize(
            db, partner, "JOB_NOT_FINISHED",
            f"Job not finished within {JOB_FINISH_GRACE_HOURS:g} "
            "hours of the booked time.",
            booking_id=booking.id
        ):
            count += 1

    unanswered = (
        db.query(Complaint, Partner)
        .join(Partner, Partner.id == Complaint.partner_id)
        .filter(
            Complaint.status == "OPEN",
            Complaint.respond_by < datetime.utcnow()
        )
        .all()
    )

    for complaint, partner in unanswered:
        complaint.status = "ESCALATED"
        complaint.closed_at = datetime.utcnow()
        disputes.log(db, "CUSTOMER", complaint.id, complaint.booking_id, "SYSTEM", "STATUS",
                     "OPEN", "ESCALATED", "The partner didn't reply in time and was penalised")

        if penalize(
            db, partner, "COMPLAINT_UNANSWERED",
            "Didn't reply to a customer's complaint in time.",
            booking_id=complaint.booking_id,
            complaint_id=complaint.id
        ):
            count += 1

    db.commit()

    return count


def safe_sweep(db: Session):
    # Never let the checks break the request that triggered them
    try:
        sweep(db)
    except Exception:
        db.rollback()
        logger.exception("Escalation sweep failed")


def close_unanswered_jobs(db: Session):
    # Imported here: job_requests imports this module
    from app.job_requests import close_overdue

    try:
        close_overdue(db)
    except Exception:
        db.rollback()
        logger.exception("Closing unanswered job requests failed")


def start_sweeper():
    """Run the checks every ESCALATION_SWEEP_MINUTES in the background."""
    stop = threading.Event()

    def loop():
        while not stop.is_set():
            db = SessionLocal()
            try:
                safe_sweep(db)
                close_unanswered_jobs(db)
            finally:
                db.close()

            stop.wait(ESCALATION_SWEEP_MINUTES * 60)

    threading.Thread(target=loop, name="escalation-sweeper", daemon=True).start()

    return stop
