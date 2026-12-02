"""
Complaint history and the booking's Disputed status.

Every step of a complaint goes to dispute_history. A booking is shown as
Disputed while staff have a complaint to decide (or staff mark it so),
and goes back to its normal status when the dispute is closed.
"""

from typing import Optional

from sqlalchemy.orm import Session

from app import lifecycle
from app.models.booking import Booking
from app.models.booking_detail import BookingDetail
from app.models.dispute import DisputeHistory, REASON_CATEGORIES


def category_for_reason(reason: Optional[str]) -> str:
    return REASON_CATEGORIES.get((reason or "").upper(), "OTHER")


def log(
    db: Session,
    kind: str,
    complaint_id,
    booking_id,
    actor_type: str,
    action: str,
    from_status: Optional[str] = None,
    to_status: Optional[str] = None,
    note: Optional[str] = None,
    actor_email: Optional[str] = None,
    actor_user_id=None,
) -> DisputeHistory:
    entry = DisputeHistory(
        complaint_kind=kind,
        complaint_id=complaint_id,
        booking_id=booking_id,
        actor_type=actor_type,
        actor_email=actor_email,
        actor_user_id=actor_user_id,
        action=action,
        from_status=from_status,
        to_status=to_status,
        note=(note or "")[:2000] or None,
    )
    db.add(entry)
    return entry


def mark_disputed(db: Session, booking_id, reason: str, source: str = "COMPLAINT",
                  actor_email: Optional[str] = None, actor_user_id=None, actor_role: Optional[str] = None) -> None:
    booking = db.get(Booking, booking_id)
    detail = db.get(BookingDetail, booking_id)

    if booking is None or detail is None or detail.lifecycle_status == lifecycle.REFUNDED:
        return

    lifecycle.set_status(db, booking, detail, lifecycle.DISPUTED, source,
                         actor_user_id=actor_user_id, actor_email=actor_email,
                         actor_role=actor_role, reason=reason)


def clear_dispute(db: Session, booking_id, reason: str, source: str = "COMPLAINT",
                  actor_email: Optional[str] = None, actor_user_id=None, actor_role: Optional[str] = None) -> None:
    booking = db.get(Booking, booking_id)
    detail = db.get(BookingDetail, booking_id)

    if booking is None or detail is None or detail.lifecycle_status != lifecycle.DISPUTED:
        return

    report = lifecycle.report_for(db, booking_id, create=False)
    lifecycle.set_status(db, booking, detail, lifecycle.derived_status(booking, report), source,
                         actor_user_id=actor_user_id, actor_email=actor_email,
                         actor_role=actor_role, reason=reason)
