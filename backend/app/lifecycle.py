"""
Where a booking is in its life, in the words staff use, and the history
of how it got there.

bookings.status is what the apps report (PENDING, ACCEPTED, IN_PROGRESS,
COMPLETED, CANCELLED, DECLINED, EXPIRED). booking_details.lifecycle_status
adds what the backend knows on top: the partner's arrival was verified,
completion was requested, the booking is disputed or was refunded. Every
change is written to booking_status_history with who made it and why.

DISPUTED and REFUNDED are set by staff and by refunds. The apps' sync
never moves a booking out of them; only staff can.
"""

import logging
from datetime import datetime
from typing import Optional

from sqlalchemy.orm import Session

from app.firebase_rtdb import FirebaseUnavailable, rtdb, to_db_key
from app.models.booking import Booking
from app.models.booking_detail import BookingDetail
from app.models.verification import BookingServiceReport, BookingStatusHistory

logger = logging.getLogger(__name__)

PENDING = "PENDING"
PARTNER_ACCEPTED = "PARTNER_ACCEPTED"
PARTNER_REJECTED = "PARTNER_REJECTED"
EXPIRED = "EXPIRED"
PARTNER_ARRIVED = "PARTNER_ARRIVED"
IN_PROGRESS = "IN_PROGRESS"
COMPLETION_REQUESTED = "COMPLETION_REQUESTED"
COMPLETED = "COMPLETED"
CANCELLED = "CANCELLED"
DISPUTED = "DISPUTED"
REFUNDED = "REFUNDED"

LABELS = {
    PENDING: "Pending · partner assigned",
    PARTNER_ACCEPTED: "Confirmed · partner accepted",
    PARTNER_REJECTED: "Partner rejected",
    EXPIRED: "Expired",
    PARTNER_ARRIVED: "Partner arrived",
    IN_PROGRESS: "Service in progress",
    COMPLETION_REQUESTED: "Completion requested",
    COMPLETED: "Completed",
    CANCELLED: "Cancelled",
    DISPUTED: "Disputed",
    REFUNDED: "Refunded",
}

# Only staff (or a refund) move a booking into or out of these
STICKY = (DISPUTED, REFUNDED)

# What staff may set by hand, with a reason
MANUAL_TARGETS = (CANCELLED, DISPUTED, COMPLETED)

# Values the server verification flow uses on the bookings table
SERVER_MODE = "SERVER"


def report_for(db: Session, booking_id, create: bool = True) -> Optional[BookingServiceReport]:
    report = db.get(BookingServiceReport, booking_id)

    if report is None and create:
        report = BookingServiceReport(booking_id=booking_id)
        db.add(report)
        db.flush()

    return report


def derived_status(booking: Booking, report: Optional[BookingServiceReport]) -> str:
    """The lifecycle status that the booking's own state implies."""
    status = (booking.status or PENDING).upper()

    if status == "PENDING":
        return PENDING

    if status == "DECLINED":
        return PARTNER_REJECTED

    if status == "EXPIRED":
        return EXPIRED

    if status in ("CANCELLED", "WITHDRAWN"):
        return CANCELLED

    if status == "ACCEPTED":
        if report is not None and report.arrival_verified_at:
            return PARTNER_ARRIVED
        return PARTNER_ACCEPTED

    if status == "IN_PROGRESS":
        if report is not None and report.completion_requested_at:
            return COMPLETION_REQUESTED
        return IN_PROGRESS

    if status == "COMPLETED":
        return COMPLETED

    return status


def set_status(
    db: Session,
    booking: Booking,
    detail: Optional[BookingDetail],
    new_status: str,
    source: str,
    actor_user_id=None,
    actor_email: Optional[str] = None,
    actor_role: Optional[str] = None,
    reason: Optional[str] = None,
) -> bool:
    """Move the booking to new_status and record it. False if unchanged."""
    if detail is None:
        detail = db.get(BookingDetail, booking.id)

    current = detail.lifecycle_status if detail is not None else None

    if current == new_status:
        return False

    if detail is not None:
        detail.lifecycle_status = new_status

    db.add(BookingStatusHistory(
        booking_id=booking.id,
        from_status=current,
        to_status=new_status,
        source=source,
        actor_user_id=actor_user_id,
        actor_email=actor_email,
        actor_role=actor_role,
        reason=(reason or "")[:2000] or None,
        created_at=datetime.utcnow(),
    ))

    return True


def refresh(
    db: Session,
    booking: Booking,
    detail: Optional[BookingDetail],
    source: str,
    actor_user_id=None,
    actor_email: Optional[str] = None,
    actor_role: Optional[str] = None,
    reason: Optional[str] = None,
) -> str:
    """
    Recompute the lifecycle status from the booking's state. A booking
    staff marked DISPUTED or REFUNDED stays that way.
    """
    if detail is None:
        detail = db.get(BookingDetail, booking.id)

    if detail is not None and detail.lifecycle_status in STICKY:
        return detail.lifecycle_status

    report = report_for(db, booking.id, create=False)
    status = derived_status(booking, report)
    set_status(db, booking, detail, status, source, actor_user_id, actor_email, actor_role, reason)

    return status


def is_server_mode(detail: Optional[BookingDetail]) -> bool:
    return detail is not None and detail.verification_mode == SERVER_MODE


# ---------------------------------------------------------
# The live order in Firebase
# ---------------------------------------------------------

def write_live_order(firebase_order_id: str, fields: dict) -> bool:
    """
    Update the live order with the server's service account. The apps
    follow the order, so this is how a verified step reaches both phones.
    Returns False when Firebase isn't available on this server.
    Replaced in tests.
    """
    key = to_db_key(firebase_order_id)

    # Verified steps also go to orderVerifications/, which only this server
    # can write. The database rules check it before a device may move a
    # server-code order to work started or completed (firebase/database.rules.json).
    verified = {
        name.split("/", 1)[1]: value
        for name, value in fields.items()
        if name.startswith("verified/")
    }

    try:
        if verified:
            rtdb(f"orderVerifications/{key}").update(verified)

        rtdb(f"orders/{key}").update(fields)
        return True
    except FirebaseUnavailable:
        return False
    except Exception:
        logger.exception("Couldn't update live order %s", firebase_order_id)
        return False


def live_orders_available() -> bool:
    """Whether this server can write the live orders (it needs a service account)."""
    from app import firebase_rtdb

    try:
        firebase_rtdb._firebase_app()
        return True
    except FirebaseUnavailable:
        return False
    except Exception:
        return False


def stamp(value: Optional[datetime]) -> Optional[str]:
    return f"{value.isoformat()}Z" if value else None
