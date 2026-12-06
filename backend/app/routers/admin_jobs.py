"""
Admin portal: a booking's full timeline, its verification record, the
OTP verification logs, staff interventions and investigations.

Staff never see a code. They see when codes were issued, how each
attempt went, and they can complete a stuck stage with a written reason,
which is recorded as an override.
"""

from datetime import datetime, timedelta
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session, aliased

from app import audit, disputes, lifecycle, otp
from app.admin_common import as_uuid, iso, money, page_of, paginate, paging, parse_day, text_search
from app.authz import client_ip, has_permission, require_admin, require_permission
from app.database import get_db
from app.models.booking import Booking
from app.models.booking_detail import BookingDetail
from app.models.dispute import DisputeHistory
from app.models.evidence import ServiceEvidence
from app.models.finance import PaymentTransaction, Refund
from app.models.partner import Partner
from app.models.payout import BookingPayout
from app.models.service import Service
from app.models.user import User
from app.models.verification import (
    ARRIVAL, COMPLETION, STAGES, BookingServiceReport, BookingStatusHistory, BookingVerification,
    VerificationAttempt,
)
from app.routers.jobs import Job, complete_booking, write_completed

router = APIRouter(prefix="/admin", tags=["Admin portal: bookings"])


def staff_email(admin: User) -> str:
    return (admin.email or "").strip().lower()


def booking_or_404(db: Session, booking_id: str) -> tuple:
    key = as_uuid(booking_id)
    booking = db.get(Booking, key) if key else None

    if booking is None:
        detail = db.query(BookingDetail).filter(BookingDetail.firebase_order_id == booking_id).first()
        booking = db.get(Booking, detail.booking_id) if detail else None

    if booking is None:
        raise HTTPException(status_code=404, detail="Booking not found")

    return booking, db.get(BookingDetail, booking.id)


def staff_job(db: Session, booking: Booking, detail: BookingDetail, admin: User) -> Job:
    partner = db.get(Partner, booking.partner_id)
    return Job(
        booking, detail, lifecycle.report_for(db, booking.id), partner,
        db.get(User, partner.user_id) if partner else None,
        db.get(User, booking.user_id), db.get(Service, booking.service_id), "ADMIN", admin,
    )


# =========================================================
# VERIFICATION RECORD
# =========================================================

def code_row(row: BookingVerification) -> dict:
    return {
        "id": row.id,
        "stage": row.stage,
        "status": row.status,
        "issued_by_role": row.issued_by_role,
        "delivery": row.delivery or [],
        "attempts": row.attempts,
        "max_attempts": row.max_attempts,
        "expires_at": iso(row.expires_at),
        "verified_at": iso(row.verified_at),
        "override_by": row.override_by,
        "override_reason": row.override_reason,
        "created_at": iso(row.created_at),
    }


def attempt_row(row: VerificationAttempt, actor: Optional[User] = None) -> dict:
    return {
        "id": row.id,
        "booking_id": row.booking_id,
        "stage": row.stage,
        "action": row.action,
        "outcome": row.outcome,
        "actor_role": row.actor_role,
        "actor": {"id": actor.id, "name": actor.name} if actor else None,
        "actor_email": row.actor_email,
        "ip_address": row.ip_address,
        "detail": row.detail,
        "created_at": iso(row.created_at),
    }


def report_view(report) -> dict:
    if report is None:
        return {}

    return {
        "problem_description": report.problem_description,
        "inspection_notes": report.inspection_notes,
        "completion_notes": report.completion_notes,
        "arrival_requested_at": iso(report.arrival_requested_at),
        "arrival_verified_at": iso(report.arrival_verified_at),
        "started_at": iso(report.started_at),
        "completion_requested_at": iso(report.completion_requested_at),
        "completion_verified_at": iso(report.completion_verified_at),
        "customer_confirmed_at": iso(report.customer_confirmed_at),
        "evidence_status": report.evidence_status,
        "evidence_review_note": report.evidence_review_note,
        "evidence_reviewed_by": report.evidence_reviewed_by,
        "evidence_reviewed_at": iso(report.evidence_reviewed_at),
        "under_investigation": bool(report.under_investigation),
        "investigation_reason": report.investigation_reason,
        "investigation_opened_by": report.investigation_opened_by,
        "investigation_opened_at": iso(report.investigation_opened_at),
        "investigation_closed_by": report.investigation_closed_by,
        "investigation_closed_at": iso(report.investigation_closed_at),
        "investigation_outcome": report.investigation_outcome,
    }


@router.get("/bookings/{booking_id}/verification")
def booking_verification(booking_id: str, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    booking, detail = booking_or_404(db, booking_id)
    report = lifecycle.report_for(db, booking.id, create=False)
    codes = (
        db.query(BookingVerification).filter(BookingVerification.booking_id == booking.id)
        .order_by(BookingVerification.created_at.asc()).all()
    )
    attempts = (
        db.query(VerificationAttempt).filter(VerificationAttempt.booking_id == booking.id)
        .order_by(VerificationAttempt.created_at.asc()).all()
    )
    actors = {u.id: u for u in db.query(User).filter(User.id.in_({a.actor_user_id for a in attempts if a.actor_user_id}))}

    def stage_state(stage: str) -> str:
        if any(code.stage == stage and code.status == "OVERRIDDEN" for code in codes):
            return "OVERRIDDEN"
        if any(code.stage == stage and code.status == "VERIFIED" for code in codes):
            return "VERIFIED"
        if any(code.stage == stage and code.status == "LOCKED" for code in codes):
            return "LOCKED"
        if any(code.stage == stage and code.status == "ACTIVE" and code.expires_at > datetime.utcnow() for code in codes):
            return "CODE_SENT"
        return "NOT_STARTED"

    return {
        "booking_id": booking.id,
        "mode": (detail.verification_mode if detail else None) or "APP",
        "lifecycle_status": detail.lifecycle_status if detail else None,
        "arrival": stage_state(ARRIVAL),
        "completion": stage_state(COMPLETION),
        "report": report_view(report),
        "codes": [code_row(code) for code in codes],
        "attempts": [attempt_row(row, actors.get(row.actor_user_id)) for row in attempts],
        "can_override": has_permission(admin, "verification_override"),
    }


class OverrideInput(BaseModel):
    reason: str = Field(min_length=10, max_length=1000)


@router.post("/bookings/{booking_id}/verification/{stage}/override")
def override_stage(
    booking_id: str,
    stage: str,
    data: OverrideInput,
    request: Request,
    admin: User = Depends(require_permission("verification_override")),
    db: Session = Depends(get_db),
):
    """
    Complete arrival or completion without the code (a dispute, a customer
    whose phone is lost). Recorded as an override with the reason, never
    as a code match, and visible on the booking's timeline.
    """
    stage = stage.upper()

    if stage not in STAGES:
        raise HTTPException(status_code=404, detail="Unknown stage")

    booking, detail = booking_or_404(db, booking_id)

    if not lifecycle.is_server_mode(detail):
        raise HTTPException(status_code=409, detail="This booking uses the app's own codes; there is nothing to override here.")

    job = staff_job(db, booking, detail, admin)
    report = job.report
    actor = otp.Actor(user_id=admin.id, role="ADMIN", email=staff_email(admin), ip=client_ip(request))
    reason = data.reason.strip()
    now = datetime.utcnow()

    if stage == ARRIVAL:
        if booking.status != "ACCEPTED" or report.arrival_verified_at is not None:
            raise HTTPException(status_code=409, detail="Arrival can only be overridden on an accepted job that hasn't verified it.")
    elif report.started_at is None or report.completion_verified_at is not None or booking.status != "IN_PROGRESS":
        raise HTTPException(status_code=409, detail="Completion can only be overridden on a job in progress.")

    try:
        otp.override(db, booking.id, stage, actor, reason)
    except otp.OtpError as error:
        raise HTTPException(status_code=error.status_code, detail=error.message)

    if stage == ARRIVAL:
        report.arrival_verified_at = now
        report.arrival_verified_by = job.partner.id if job.partner else None
        lifecycle.refresh(db, booking, detail, "ADMIN", actor_user_id=admin.id, actor_email=staff_email(admin),
                          actor_role="ADMIN", reason=f"Arrival verified by staff override: {reason}")
        live_fields = {"verified/arrivalAt": lifecycle.stamp(now), "arrivedAt": lifecycle.stamp(now),
                       "serviceStatus": "arrived", "etaMinutes": 0}
    else:
        report.completion_requested_at = report.completion_requested_at or now
        complete_booking(db, job, now, admin.id, "ADMIN", f"Completion verified by staff override: {reason}",
                         actor_email=staff_email(admin))
        live_fields = None

    audit.record(db, admin, "verification.override", "booking", booking.id,
                 f"Overrode the {stage.lower()} code: {reason}", {"stage": stage})
    db.commit()

    live = (
        lifecycle.write_live_order(detail.firebase_order_id, live_fields)
        if live_fields else write_completed(detail.firebase_order_id, job, now)
    )

    return {**booking_verification(str(booking.id), admin, db), "live_updated": live}


# =========================================================
# OTP VERIFICATION LOGS
# =========================================================

@router.get("/verification/attempts")
def verification_attempts(
    outcome: Optional[str] = None,
    stage: Optional[str] = None,
    action: Optional[str] = None,
    actor_role: Optional[str] = None,
    booking_id: Optional[str] = None,
    q: Optional[str] = None,
    date_from: Optional[str] = Query(None, alias="from"),
    date_to: Optional[str] = Query(None, alias="to"),
    pages: tuple = Depends(paging),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    page, page_size = pages
    Actor = aliased(User)
    query = (
        db.query(VerificationAttempt, Actor, Service.title)
        .outerjoin(Actor, Actor.id == VerificationAttempt.actor_user_id)
        .join(Booking, Booking.id == VerificationAttempt.booking_id)
        .join(Service, Service.id == Booking.service_id)
    )

    for column, value in ((VerificationAttempt.outcome, outcome), (VerificationAttempt.stage, stage),
                          (VerificationAttempt.action, action), (VerificationAttempt.actor_role, actor_role)):
        if value:
            query = query.filter(column == value.upper())

    if booking_id:
        booking, _ = booking_or_404(db, booking_id)
        query = query.filter(VerificationAttempt.booking_id == booking.id)

    since, until = parse_day(date_from), parse_day(date_to, end=True)

    if since:
        query = query.filter(VerificationAttempt.created_at >= since)

    if until:
        query = query.filter(VerificationAttempt.created_at < until)

    search = text_search(q, Actor.name, Actor.phone, Actor.email, VerificationAttempt.ip_address, Service.title)

    if search is not None:
        query = query.filter(search)

    rows, total = paginate(query.order_by(VerificationAttempt.created_at.desc()), page, page_size)

    since_30 = datetime.utcnow() - timedelta(days=30)
    outcomes = {
        outcome: int(count)
        for outcome, count in db.query(VerificationAttempt.outcome, func.count(VerificationAttempt.id))
        .filter(VerificationAttempt.created_at >= since_30)
        .group_by(VerificationAttempt.outcome)
    }

    return page_of(
        [{**attempt_row(attempt, actor), "service": title} for attempt, actor, title in rows],
        total, page, page_size,
        last_30_days=outcomes,
        locked_codes=db.query(func.count(BookingVerification.id)).filter(BookingVerification.status == "LOCKED").scalar(),
        overrides=db.query(func.count(BookingVerification.id)).filter(BookingVerification.status == "OVERRIDDEN").scalar(),
    )


# =========================================================
# TIMELINE
# =========================================================

@router.get("/bookings/{booking_id}/timeline")
def booking_timeline(booking_id: str, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    """Everything that happened to the booking, oldest first."""
    booking, detail = booking_or_404(db, booking_id)
    events = []

    def add(at, kind, title, text=None, actor=None):
        if at is not None:
            events.append({"at": at, "kind": kind, "title": title, "text": text, "actor": actor})

    add(booking.created_at, "booking", "Booked",
        f"For {booking.booking_time:%d %b %Y, %H:%M} UTC" if booking.booking_time else None)

    for row in db.query(BookingStatusHistory).filter(BookingStatusHistory.booking_id == booking.id):
        add(row.created_at, "status", lifecycle.LABELS.get(row.to_status, row.to_status),
            f"{lifecycle.LABELS.get(row.from_status, row.from_status or 'new')} → {lifecycle.LABELS.get(row.to_status, row.to_status)}"
            + (f" · {row.reason}" if row.reason else "") + f" ({row.source.lower()})",
            row.actor_email or row.actor_role)

    for row in db.query(VerificationAttempt).filter(VerificationAttempt.booking_id == booking.id):
        add(row.created_at, "verification", f"{row.stage.title()} code: {row.action.lower()} · {row.outcome.lower().replace('_', ' ')}",
            row.detail, row.actor_email or row.actor_role)

    for row in db.query(ServiceEvidence).filter(ServiceEvidence.booking_id == booking.id):
        add(row.created_at, "evidence", f"{row.stage.title()} {row.file_type.lower()} added",
            f"{row.category.replace('_', ' ').lower()}" + (f" · {row.notes}" if row.notes else ""), row.uploader_role)
        if row.edited_at:
            add(row.edited_at, "evidence", f"{row.stage.title()} {row.file_type.lower()}: label or note changed by the uploader",
                f"{row.category.replace('_', ' ').lower()}", row.uploader_role)
        if row.withdrawn_at:
            add(row.withdrawn_at, "evidence", f"{row.stage.title()} {row.file_type.lower()} removed by the uploader",
                "Kept for staff; no longer counts towards the job's photos", row.uploader_role)
        if row.reviewed_at:
            add(row.reviewed_at, "evidence", f"Evidence {row.status.lower().replace('_', ' ')}", row.review_note, row.reviewed_by)

    for row in db.query(PaymentTransaction).filter(PaymentTransaction.booking_id == booking.id):
        add(row.created_at, "payment", f"Payment {row.transaction_ref} started", f"₹{money(row.total_amount):,.2f}")
        add(row.captured_at, "payment", f"Payment {row.transaction_ref} captured",
            f"₹{money(row.total_amount):,.2f} by {row.payment_method or row.channel.lower()}"
            + (f" · {row.failure_reason}" if row.failure_reason else ""))
        add(row.failed_at, "payment", f"Payment {row.transaction_ref} failed", row.failure_reason)

    for row in db.query(Refund).filter(Refund.booking_id == booking.id):
        add(row.created_at, "refund", f"Refund {row.refund_ref} raised", f"₹{money(row.amount):,.2f}: {row.reason}", row.requested_by)
        add(row.decided_at, "refund", f"Refund {row.status.lower()}", row.decision_note, row.decided_by)
        add(row.processed_at, "refund", "Refund paid out", row.razorpay_refund_id or row.manual_reference)

    payout = db.get(BookingPayout, booking.id)

    if payout is not None:
        add(payout.sent_at, "payout", f"Partner share transfer {payout.status.lower()}", payout.razorpay_transfer_id)
        add(payout.settled_at, "payout", "Partner share settled to bank", payout.utr)

    for row in db.query(DisputeHistory).filter(DisputeHistory.booking_id == booking.id):
        add(row.created_at, "complaint",
            f"{'Customer' if row.complaint_kind == 'CUSTOMER' else 'Partner'} complaint: {row.action.lower()}",
            (f"{row.from_status or ''} → {row.to_status} · " if row.to_status else "") + (row.note or ""),
            row.actor_email or row.actor_type)

    if detail is not None:
        add(detail.accepted_at, "booking", "Partner accepted")
        add(detail.paid_at, "payment", "Marked paid", f"₹{money(detail.amount_paid):,.2f}")

    events.sort(key=lambda event: event["at"])

    return {
        "booking_id": booking.id,
        "lifecycle_status": detail.lifecycle_status if detail else None,
        "lifecycle_label": lifecycle.LABELS.get(detail.lifecycle_status) if detail else None,
        "events": [{**event, "at": iso(event["at"])} for event in events],
    }


# =========================================================
# STAFF CHANGES TO A BOOKING
# =========================================================

class StatusInput(BaseModel):
    status: Literal["CANCELLED", "DISPUTED", "CLEAR_DISPUTE", "COMPLETED"]
    reason: str = Field(min_length=10, max_length=1000)


@router.post("/bookings/{booking_id}/status")
def change_status(
    booking_id: str,
    data: StatusInput,
    request: Request,
    admin: User = Depends(require_permission("bookings")),
    db: Session = Depends(get_db),
):
    """Every manual change carries who, when and why."""
    booking, detail = booking_or_404(db, booking_id)
    reason = data.reason.strip()
    email = staff_email(admin)
    now = datetime.utcnow()
    live_fields = None
    job = None

    if data.status == "CANCELLED":
        if booking.status == "COMPLETED" or (detail and detail.payment_status == "PAID"):
            raise HTTPException(status_code=409, detail="A completed or paid booking can't be cancelled. Refund it instead.")

        booking.status = "CANCELLED"
        lifecycle.set_status(db, booking, detail, lifecycle.CANCELLED, "ADMIN", admin.id, email, "ADMIN", reason)
        live_fields = {"bookingStatus": "CANCELLED", "status": "CANCELLED", "serviceStatus": "cancelled",
                       "cancelledBy": "GigEzee", "cancelReason": reason[:300], "cancelledAt": lifecycle.stamp(now)}

    elif data.status == "DISPUTED":
        if detail and detail.lifecycle_status == lifecycle.DISPUTED:
            raise HTTPException(status_code=409, detail="This booking is already marked disputed.")
        disputes.mark_disputed(db, booking.id, reason, "ADMIN", email, admin.id, "ADMIN")

    elif data.status == "CLEAR_DISPUTE":
        if not detail or detail.lifecycle_status != lifecycle.DISPUTED:
            raise HTTPException(status_code=409, detail="This booking isn't marked disputed.")
        disputes.clear_dispute(db, booking.id, reason, "ADMIN", email, admin.id, "ADMIN")

    else:
        # Completing by hand skips the customer's code, so it's an override
        if not has_permission(admin, "verification_override"):
            raise HTTPException(status_code=403, detail="Completing a job by hand needs the verification override permission.")

        if booking.status not in ("ACCEPTED", "IN_PROGRESS"):
            raise HTTPException(status_code=409, detail="Only an accepted or in-progress job can be completed.")

        job = staff_job(db, booking, detail, admin)

        if lifecycle.is_server_mode(detail):
            actor = otp.Actor(user_id=admin.id, role="ADMIN", email=email, ip=client_ip(request))
            for stage, done in ((ARRIVAL, job.report.arrival_verified_at), (COMPLETION, job.report.completion_verified_at)):
                if done is None:
                    otp.override(db, booking.id, stage, actor, reason)
            job.report.arrival_verified_at = job.report.arrival_verified_at or now
            job.report.started_at = job.report.started_at or now
            job.report.completion_requested_at = job.report.completion_requested_at or now

        complete_booking(db, job, now, admin.id, "ADMIN", f"Completed by staff: {reason}", actor_email=email)

    audit.record(db, admin, "booking.status", "booking", booking.id,
                 f"Set booking to {data.status.replace('_', ' ').lower()}: {reason}",
                 {"status": data.status, "lifecycle": detail.lifecycle_status if detail else None})
    db.commit()

    live = None

    if detail is not None:
        if live_fields:
            live = lifecycle.write_live_order(detail.firebase_order_id, live_fields)
        elif job is not None:
            live = write_completed(detail.firebase_order_id, job, now)

    return {"booking_id": booking.id, "status": booking.status,
            "lifecycle_status": detail.lifecycle_status if detail else None, "live_updated": live}


class InvestigationInput(BaseModel):
    open: bool
    note: str = Field(min_length=5, max_length=1000)


@router.post("/bookings/{booking_id}/investigation")
def investigation(
    booking_id: str,
    data: InvestigationInput,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """
    Put a booking under investigation (its payout is held) or close one.
    Needs the bookings, trust or evidence permission.
    """
    if not any(has_permission(admin, p) for p in ("bookings", "trust", "evidence")):
        raise HTTPException(status_code=403, detail="Your role can't open investigations.")

    booking, detail = booking_or_404(db, booking_id)
    report = lifecycle.report_for(db, booking.id)
    email = staff_email(admin)
    now = datetime.utcnow()

    if data.open:
        if report.under_investigation:
            raise HTTPException(status_code=409, detail="This booking is already under investigation.")
        report.under_investigation = True
        report.investigation_reason = data.note.strip()
        report.investigation_opened_by = email
        report.investigation_opened_at = now
        report.investigation_closed_at = None
        report.investigation_closed_by = None
        report.investigation_outcome = None
        summary = f"Opened an investigation: {data.note.strip()}"
    else:
        if not report.under_investigation:
            raise HTTPException(status_code=409, detail="This booking isn't under investigation.")
        report.under_investigation = False
        report.investigation_closed_by = email
        report.investigation_closed_at = now
        report.investigation_outcome = data.note.strip()
        summary = f"Closed the investigation: {data.note.strip()}"

    db.add(BookingStatusHistory(
        booking_id=booking.id, from_status=detail.lifecycle_status if detail else None,
        to_status=detail.lifecycle_status if detail else "UNKNOWN", source="ADMIN",
        actor_user_id=admin.id, actor_email=email, actor_role="ADMIN", reason=summary,
    ))
    audit.record(db, admin, "booking.investigation", "booking", booking.id, summary, {"open": data.open})
    db.commit()

    return report_view(report)


# =========================================================
# LIFECYCLE COUNTS (Bookings page chips)
# =========================================================

@router.get("/lifecycle")
def lifecycle_counts(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    counts = dict(
        db.query(BookingDetail.lifecycle_status, func.count(BookingDetail.booking_id))
        .group_by(BookingDetail.lifecycle_status).all()
    )

    return {
        "statuses": [
            {"status": status, "label": label, "count": int(counts.get(status, 0))}
            for status, label in lifecycle.LABELS.items()
        ],
        "unknown": int(counts.get(None, 0)),
        "under_investigation": db.query(func.count(BookingServiceReport.booking_id))
        .filter(BookingServiceReport.under_investigation.is_(True)).scalar(),
    }


@router.get("/bookings-by-lifecycle")
def bookings_by_lifecycle(
    status: str,
    pages: tuple = Depends(paging),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    page, page_size = pages
    Customer = aliased(User)
    PartnerUser = aliased(User)
    query = (
        db.query(Booking, BookingDetail, Service.title, Customer, PartnerUser)
        .join(BookingDetail, BookingDetail.booking_id == Booking.id)
        .join(Service, Service.id == Booking.service_id)
        .join(Customer, Customer.id == Booking.user_id)
        .join(Partner, Partner.id == Booking.partner_id)
        .join(PartnerUser, PartnerUser.id == Partner.user_id)
        .filter(BookingDetail.lifecycle_status == status.upper())
    )
    rows, total = paginate(query.order_by(Booking.created_at.desc()), page, page_size)

    return page_of(
        [
            {
                "id": booking.id, "service": title, "status": booking.status,
                "lifecycle_status": detail.lifecycle_status,
                "lifecycle_label": lifecycle.LABELS.get(detail.lifecycle_status),
                "customer": {"id": customer.id, "name": customer.name, "phone": customer.phone},
                "partner": {"id": booking.partner_id, "name": partner_user.name, "phone": partner_user.phone},
                "booking_time": iso(booking.booking_time), "total_amount": money(booking.total_amount),
                "payment_status": detail.payment_status, "created_at": iso(booking.created_at),
            }
            for booking, detail, title, customer, partner_user in rows
        ],
        total, page, page_size,
    )
