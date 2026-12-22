"""
Admin portal: Service Evidence Verification.

Search bookings by their evidence, open one to see everything about the
job in one place, and review its photos and videos. Reviewing evidence
never changes a booking's status, payment or verification: approving
photos can't complete a job or release money.

Opening a booking's evidence is recorded in the audit trail, as is every
file link staff open.
"""

import logging
import uuid
from datetime import datetime, timedelta
from typing import Literal, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, Query, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import func, or_
from sqlalchemy.orm import Session, aliased

from app import audit, evidence_store, lifecycle, messaging
from app.admin_common import as_uuid, iso, money, page_of, paginate, paging, parse_day, text_search

logger = logging.getLogger(__name__)
from app.authz import has_permission, require_admin, require_permission
from app.database import get_db
from app.models.booking import Booking
from app.models.booking_detail import BookingDetail
from app.models.dispute import CATEGORIES, DisputeHistory, PartnerComplaint
from app.models.escalation import Complaint
from app.models.evidence import (
    ADMIN_REVIEW, AFTER, APPROVED, BEFORE, COMPLAINT, DURING, FLAGGED, MORE_REQUESTED,
    PENDING_REVIEW, REJECTED, ServiceEvidence,
)
from app.models.finance import PaymentTransaction, Refund
from app.models.partner import Partner
from app.models.payout import BookingPayout
from app.models.review import Review
from app.models.service import Service
from app.models.user import User
from app.routers.admin_jobs import booking_or_404, booking_verification, report_view
from app.routers.jobs import UploadLinkInput, evidence_bytes, store_evidence, upload_link
from app.routers.payouts import partner_share

router = APIRouter(prefix="/admin", tags=["Admin portal: evidence"])

STAGE_ORDER = (BEFORE, DURING, AFTER, COMPLAINT, ADMIN_REVIEW)


def staff_email(admin: User) -> str:
    return (admin.email or "").strip().lower()


def evidence_view(row: ServiceEvidence, with_link: bool) -> dict:
    return {
        "id": row.id,
        "stage": row.stage,
        "category": row.category,
        "file_type": row.file_type,
        "content_type": row.content_type,
        "size_bytes": row.size_bytes,
        "sha256": row.sha256,
        "notes": row.notes,
        "uploader_role": row.uploader_role,
        "latitude": row.latitude,
        "longitude": row.longitude,
        "location_accuracy_m": row.location_accuracy_m,
        "captured_at": iso(row.captured_at),
        "created_at": iso(row.created_at),
        "status": row.status,
        "review_note": row.review_note,
        "reviewed_by": row.reviewed_by,
        "reviewed_at": iso(row.reviewed_at),
        "retain_until": iso(row.retain_until),
        "purged_at": iso(row.purged_at),
        # The uploader relabelled it, or took it back while the stage was open
        "edited_at": iso(row.edited_at),
        "withdrawn_at": iso(row.withdrawn_at),
        "storage": row.storage_backend,
        "url": evidence_store.signed_url(row) if with_link and row.purged_at is None else None,
    }


# =========================================================
# SEARCH
# =========================================================

@router.get("/evidence/bookings")
def search_evidence(
    q: Optional[str] = None,
    booking_id: Optional[str] = None,
    phone: Optional[str] = None,
    category: Optional[str] = None,
    service_id: Optional[str] = None,
    evidence_status: Optional[str] = None,
    has_evidence: Optional[bool] = None,
    under_investigation: Optional[bool] = None,
    date_from: Optional[str] = Query(None, alias="from"),
    date_to: Optional[str] = Query(None, alias="to"),
    pages: tuple = Depends(paging),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """
    Bookings with their evidence counts and review status. Search by
    booking or order id, customer or partner name, phone, service
    category, booking date and evidence status.
    """
    from app.models.verification import BookingServiceReport

    page, page_size = pages
    Customer = aliased(User)
    PartnerUser = aliased(User)

    counts = (
        db.query(
            ServiceEvidence.booking_id.label("booking_id"),
            func.count(ServiceEvidence.id).label("total"),
        )
        .group_by(ServiceEvidence.booking_id)
        .subquery()
    )

    query = (
        db.query(Booking, BookingDetail, Service, Customer, PartnerUser, BookingServiceReport, counts.c.total)
        .join(BookingDetail, BookingDetail.booking_id == Booking.id)
        .join(Service, Service.id == Booking.service_id)
        .join(Customer, Customer.id == Booking.user_id)
        .join(Partner, Partner.id == Booking.partner_id)
        .join(PartnerUser, PartnerUser.id == Partner.user_id)
        .outerjoin(BookingServiceReport, BookingServiceReport.booking_id == Booking.id)
        .outerjoin(counts, counts.c.booking_id == Booking.id)
    )

    if booking_id:
        key = as_uuid(booking_id)
        query = query.filter(
            (Booking.id == key) if key else (BookingDetail.firebase_order_id == booking_id.strip())
        )

    search = text_search(q, Customer.name, PartnerUser.name, Customer.email, PartnerUser.email,
                         BookingDetail.firebase_order_id)

    if search is not None:
        query = query.filter(search)

    if phone:
        digits = "".join(ch for ch in phone if ch.isdigit())[-10:]
        if digits:
            query = query.filter(or_(Customer.phone.contains(digits), PartnerUser.phone.contains(digits)))

    if category:
        query = query.filter(Service.category == category)

    if as_uuid(service_id):
        query = query.filter(Service.id == as_uuid(service_id))

    if evidence_status:
        if evidence_status == "NONE":
            query = query.filter(or_(BookingServiceReport.booking_id.is_(None),
                                     BookingServiceReport.evidence_status == "NONE"))
        else:
            query = query.filter(BookingServiceReport.evidence_status == evidence_status)

    if has_evidence is True:
        query = query.filter(counts.c.total > 0)
    elif has_evidence is False:
        query = query.filter(counts.c.total.is_(None))

    if under_investigation is not None:
        query = query.filter(BookingServiceReport.under_investigation.is_(under_investigation))

    since, until = parse_day(date_from), parse_day(date_to, end=True)

    if since:
        query = query.filter(Booking.booking_time >= since)

    if until:
        query = query.filter(Booking.booking_time < until)

    rows, total = paginate(query.order_by(Booking.booking_time.desc()), page, page_size)
    ids = [row[0].id for row in rows]
    by_stage = {}

    if ids:
        for booking_id_, stage, count in (
            db.query(ServiceEvidence.booking_id, ServiceEvidence.stage, func.count(ServiceEvidence.id))
            .filter(ServiceEvidence.booking_id.in_(ids))
            .group_by(ServiceEvidence.booking_id, ServiceEvidence.stage)
        ):
            by_stage.setdefault(booking_id_, {})[stage] = int(count)

    statuses = dict(
        db.query(BookingServiceReport.evidence_status, func.count(BookingServiceReport.booking_id))
        .group_by(BookingServiceReport.evidence_status).all()
    )

    return page_of(
        [
            {
                "id": booking.id,
                "order_id": detail.firebase_order_id,
                "service": service.title,
                "category": service.category,
                "status": booking.status,
                "lifecycle_status": detail.lifecycle_status,
                "lifecycle_label": lifecycle.LABELS.get(detail.lifecycle_status),
                "booking_time": iso(booking.booking_time),
                "customer": {"id": customer.id, "name": customer.name, "phone": customer.phone},
                "partner": {"id": booking.partner_id, "name": partner_user.name, "phone": partner_user.phone},
                "evidence_status": report.evidence_status if report else "NONE",
                "under_investigation": bool(report and report.under_investigation),
                "evidence": {stage: by_stage.get(booking.id, {}).get(stage, 0) for stage in STAGE_ORDER},
                "evidence_total": int(total_files or 0),
                "mode": detail.verification_mode or "APP",
            }
            for booking, detail, service, customer, partner_user, report, total_files in rows
        ],
        total, page, page_size,
        status_counts={key or "NONE": int(value) for key, value in statuses.items()},
        categories=[value for (value,) in db.query(Service.category).distinct().order_by(Service.category)],
    )


# =========================================================
# ONE BOOKING
# =========================================================

@router.get("/evidence/bookings/{booking_id}")
def booking_evidence(booking_id: str, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    """Everything about the job for whoever is reviewing it."""
    booking, detail = booking_or_404(db, booking_id)
    service = db.get(Service, booking.service_id)
    customer = db.get(User, booking.user_id)
    partner = db.get(Partner, booking.partner_id)
    partner_user = db.get(User, partner.user_id) if partner else None
    report = lifecycle.report_for(db, booking.id, create=False)
    can_open = has_permission(admin, "evidence")

    files = (
        db.query(ServiceEvidence).filter(ServiceEvidence.booking_id == booking.id)
        .order_by(ServiceEvidence.created_at.asc()).all()
    )

    transactions = (
        db.query(PaymentTransaction).filter(PaymentTransaction.booking_id == booking.id)
        .order_by(PaymentTransaction.created_at.asc()).all()
    )
    refunds = db.query(Refund).filter(Refund.booking_id == booking.id).order_by(Refund.created_at.asc()).all()
    payout = db.get(BookingPayout, booking.id)
    review = db.query(Review).filter(Review.booking_id == booking.id).first()
    customer_complaint = db.query(Complaint).filter(Complaint.booking_id == booking.id).first()
    partner_complaint = db.query(PartnerComplaint).filter(PartnerComplaint.booking_id == booking.id).first()
    history = (
        db.query(DisputeHistory).filter(DisputeHistory.booking_id == booking.id)
        .order_by(DisputeHistory.created_at.asc()).all()
    )

    audit.record(db, admin, "evidence.view", "booking", booking.id,
                 f"Opened the evidence for booking {str(booking.id)[:8]} ({len(files)} files)",
                 {"files": len(files), "links": can_open})
    db.commit()

    return {
        "booking": {
            "id": booking.id,
            "order_id": detail.firebase_order_id if detail else None,
            "service": service.title if service else None,
            "category": service.category if service else None,
            "status": booking.status,
            "lifecycle_status": detail.lifecycle_status if detail else None,
            "lifecycle_label": lifecycle.LABELS.get(detail.lifecycle_status) if detail else None,
            "booking_time": iso(booking.booking_time),
            "created_at": iso(booking.created_at),
            "address": booking.address,
            "total_amount": money(booking.total_amount),
            "mode": (detail.verification_mode if detail else None) or "APP",
            "source": (detail.source if detail else None) or "APP",
        },
        "customer": {"id": customer.id, "name": customer.name, "phone": customer.phone, "email": customer.email,
                     "account_status": customer.account_status} if customer else None,
        "partner": {"id": partner.id, "name": partner_user.name if partner_user else None,
                    "phone": partner_user.phone if partner_user else None,
                    "verified": bool(partner.is_verified), "id_check_status": partner.id_check_status} if partner else None,
        "report": report_view(report),
        "evidence": {stage: [evidence_view(row, can_open) for row in files if row.stage == stage] for stage in STAGE_ORDER},
        "can_review": can_open,
        "verification": booking_verification(str(booking.id), admin, db),
        "payment": {
            "status": detail.payment_status if detail else None,
            "method": (detail.payment_method if detail else None) or "ONLINE",
            "amount_paid": money(detail.amount_paid) if detail else 0,
            "paid_at": iso(detail.paid_at) if detail else None,
            "razorpay_payment_id": detail.razorpay_payment_id if detail else None,
            "trust_fee": money(detail.trust_fee) if detail else 0,
            "commission": money(detail.commission_amount) if detail else 0,
            "gst": money((detail.cgst_amount or 0) + (detail.sgst_amount or 0)) if detail else 0,
            "transactions": [
                {"ref": txn.transaction_ref, "status": txn.status, "method": txn.payment_method,
                 "amount": money(txn.total_amount), "refunded": money(txn.amount_refunded),
                 "failure_reason": txn.failure_reason, "at": iso(txn.captured_at or txn.failed_at or txn.created_at)}
                for txn in transactions
            ],
            "refunds": [
                {"ref": refund.refund_ref, "status": refund.status, "amount": money(refund.amount),
                 "reason": refund.reason, "at": iso(refund.processed_at or refund.created_at)}
                for refund in refunds
            ],
        },
        "payout": {
            "partner_share": money(partner_share(detail)) if detail and detail.payment_status == "PAID" else None,
            "status": payout.status if payout else ("NOT_PAID_YET" if not detail or detail.payment_status != "PAID" else "IN_BALANCE"),
            "transfer_id": payout.razorpay_transfer_id if payout else None,
            "withdrawal_id": payout.withdrawal_id if payout else None,
            "held": bool(report and report.under_investigation),
        },
        "feedback": {"rating": review.rating, "feedback": review.feedback, "at": iso(review.created_at)} if review else None,
        "complaints": {
            "customer": {
                "id": customer_complaint.id, "reason": customer_complaint.reason,
                "category": customer_complaint.category, "status": customer_complaint.status,
                "description": customer_complaint.description,
                "partner_response": customer_complaint.partner_response,
                "admin_note": customer_complaint.admin_note,
                "created_at": iso(customer_complaint.created_at),
            } if customer_complaint else None,
            "partner": {
                "id": partner_complaint.id, "category": partner_complaint.category,
                "category_label": CATEGORIES.get(partner_complaint.category),
                "status": partner_complaint.status, "description": partner_complaint.description,
                "resolution_notes": partner_complaint.resolution_notes,
                "created_at": iso(partner_complaint.created_at),
            } if partner_complaint else None,
            "history": [
                {"kind": row.complaint_kind, "actor": row.actor_email or row.actor_type, "action": row.action,
                 "from": row.from_status, "to": row.to_status, "note": row.note, "at": iso(row.created_at)}
                for row in history
            ],
        },
    }


@router.get("/evidence/{evidence_id}/url")
def evidence_url(evidence_id: str, admin: User = Depends(require_permission("evidence")), db: Session = Depends(get_db)):
    row = db.get(ServiceEvidence, as_uuid(evidence_id)) if as_uuid(evidence_id) else None

    if row is None:
        raise HTTPException(status_code=404, detail="Evidence not found")

    if row.purged_at is not None:
        raise HTTPException(status_code=410, detail="This file was removed under the retention policy.")

    url = evidence_store.signed_url(row)

    if url is None:
        raise HTTPException(status_code=503, detail="File storage didn't answer. Please try again.")

    audit.record(db, admin, "evidence.open", "evidence", row.id,
                 f"Opened a {row.stage.lower()} {row.file_type.lower()} of booking {str(row.booking_id)[:8]}",
                 {"booking_id": row.booking_id})
    db.commit()

    return {"url": url, "expires_in": evidence_store.SIGNED_SECONDS}


# =========================================================
# REVIEW
# =========================================================

ITEM_ACTIONS = {
    "APPROVE": APPROVED,
    "REJECT": REJECTED,
    "REQUEST_MORE": MORE_REQUESTED,
    "FLAG": FLAGGED,
}


def booking_evidence_status(db: Session, booking_id) -> str:
    # A file its uploader took back stays visible to staff, but doesn't
    # hold the booking in review
    statuses = {status for (status,) in db.query(ServiceEvidence.status).filter(
        ServiceEvidence.booking_id == booking_id, ServiceEvidence.purged_at.is_(None),
        ServiceEvidence.withdrawn_at.is_(None))}

    for status in (FLAGGED, REJECTED, MORE_REQUESTED, PENDING_REVIEW):
        if status in statuses:
            return status

    return APPROVED if statuses else "NONE"


class ReviewInput(BaseModel):
    action: Literal["APPROVE", "REJECT", "REQUEST_MORE", "FLAG"]
    note: Optional[str] = Field(default=None, max_length=1000)


def tell_partner(db: Session, booking: Booking, title: str, text: str) -> None:
    partner = db.get(Partner, booking.partner_id)
    user = db.get(User, partner.user_id) if partner else None
    messaging.notify(db, user, "partner", title, text, screen="partner", tab="jobs", booking_id=booking.id)


@router.post("/evidence/{evidence_id}/review")
def review_item(
    evidence_id: str,
    data: ReviewInput,
    admin: User = Depends(require_permission("evidence")),
    db: Session = Depends(get_db),
):
    row = db.get(ServiceEvidence, as_uuid(evidence_id)) if as_uuid(evidence_id) else None

    if row is None:
        raise HTTPException(status_code=404, detail="Evidence not found")

    note = (data.note or "").strip()

    if data.action != "APPROVE" and not note:
        raise HTTPException(status_code=422, detail="Say why, so the partner knows what to fix.")

    previous = row.status
    row.status = ITEM_ACTIONS[data.action]
    row.review_note = note or None
    row.reviewed_by = staff_email(admin)
    row.reviewed_at = datetime.utcnow()

    report = lifecycle.report_for(db, row.booking_id)
    db.flush()
    report.evidence_status = booking_evidence_status(db, row.booking_id)
    report.evidence_reviewed_by = staff_email(admin)
    report.evidence_reviewed_at = row.reviewed_at

    booking = db.get(Booking, row.booking_id)

    if data.action in ("REJECT", "REQUEST_MORE"):
        tell_partner(db, booking, "Evidence needs another look",
                     f"GigEzee reviewed a {row.stage.lower()}-service {row.file_type.lower()}: {note}")

    audit.record(db, admin, f"evidence.{data.action.lower()}", "evidence", row.id,
                 f"{data.action.replace('_', ' ').title()} a {row.stage.lower()} {row.file_type.lower()} of booking {str(row.booking_id)[:8]}"
                 + (f": {note}" if note else ""),
                 {"booking_id": row.booking_id, "from": previous, "to": row.status})
    db.commit()

    return {"evidence": evidence_view(row, False), "booking_evidence_status": report.evidence_status}


class BookingReviewInput(BaseModel):
    action: Literal["APPROVE_ALL", "REQUEST_MORE", "FLAG"]
    note: Optional[str] = Field(default=None, max_length=1000)


@router.post("/evidence/bookings/{booking_id}/review")
def review_booking(
    booking_id: str,
    data: BookingReviewInput,
    admin: User = Depends(require_permission("evidence")),
    db: Session = Depends(get_db),
):
    """
    Review a booking's evidence as a whole. Approving all of it leaves
    alone anything already rejected or flagged. None of this changes the
    booking's status, payment or payout.
    """
    booking, detail = booking_or_404(db, booking_id)
    note = (data.note or "").strip()

    if data.action != "APPROVE_ALL" and not note:
        raise HTTPException(status_code=422, detail="Say what's needed or what's wrong.")

    report = lifecycle.report_for(db, booking.id)
    now = datetime.utcnow()
    email = staff_email(admin)

    if data.action == "APPROVE_ALL":
        # Files the uploader took back are left as they are: staff can still
        # review one on its own, but "approve all" means what is in use
        for row in db.query(ServiceEvidence).filter(ServiceEvidence.booking_id == booking.id,
                                                     ServiceEvidence.status == PENDING_REVIEW,
                                                     ServiceEvidence.withdrawn_at.is_(None)):
            row.status = APPROVED
            row.reviewed_by = email
            row.reviewed_at = now
        db.flush()
        report.evidence_status = booking_evidence_status(db, booking.id)
    else:
        report.evidence_status = MORE_REQUESTED if data.action == "REQUEST_MORE" else FLAGGED

    report.evidence_review_note = note or None
    report.evidence_reviewed_by = email
    report.evidence_reviewed_at = now

    if data.action == "REQUEST_MORE":
        tell_partner(db, booking, "GigEzee needs more photos", note)

    audit.record(db, admin, f"evidence.booking_{data.action.lower()}", "booking", booking.id,
                 f"{data.action.replace('_', ' ').title()} for booking {str(booking.id)[:8]}" + (f": {note}" if note else ""),
                 {"evidence_status": report.evidence_status})
    db.commit()

    return {"evidence_status": report.evidence_status}


@router.post("/evidence/bookings/{booking_id}/upload-link")
def admin_upload_link(
    booking_id: str,
    data: UploadLinkInput,
    admin: User = Depends(require_permission("evidence")),
    db: Session = Depends(get_db),
):
    """Where to send a video too big for the API (see the jobs router)."""
    booking, _ = booking_or_404(db, booking_id)
    return upload_link(booking, admin, data)


@router.post("/evidence/bookings/{booking_id}/upload")
async def admin_upload(
    booking_id: str,
    background: BackgroundTasks,
    file: Optional[UploadFile] = File(default=None),
    upload_id: Optional[uuid.UUID] = Form(default=None),
    notes: str = Form(..., min_length=3, max_length=2000),
    admin: User = Depends(require_permission("evidence")),
    db: Session = Depends(get_db),
):
    """Staff add a file to the case (e.g. a photo the customer emailed)."""
    booking, _ = booking_or_404(db, booking_id)
    declared_type, data = await evidence_bytes(booking, admin, file, upload_id)
    row = store_evidence(db, booking, admin, "ADMIN", ADMIN_REVIEW, "ADMIN_REVIEW", declared_type, data, notes=notes)
    row.status = APPROVED
    row.reviewed_by = staff_email(admin)
    row.reviewed_at = datetime.utcnow()

    audit.record(db, admin, "evidence.upload", "booking", booking.id,
                 f"Added a {row.file_type.lower()} to booking {str(booking.id)[:8]}: {notes.strip()}",
                 {"evidence_id": row.id, "sha256": row.sha256})
    db.commit()

    if upload_id is not None:
        background.add_task(evidence_store.discard_upload, booking.id, admin.id, upload_id)

    return evidence_view(row, True)


# =========================================================
# RETENTION
# =========================================================

class PurgeInput(BaseModel):
    dry_run: bool = True
    stage: Optional[str] = None  # Specific stage to purge (BEFORE, DURING, AFTER, COMPLAINT, ADMIN_REVIEW)
    older_than_days: Optional[int] = None  # Override default retention for this run


class RetentionPolicyInput(BaseModel):
    # Per-stage retention periods in days
    before: int = Field(ge=30, le=3650)
    during: int = Field(ge=30, le=3650)
    after: int = Field(ge=30, le=3650)
    complaint: int = Field(ge=30, le=3650)
    admin_review: int = Field(ge=30, le=3650)


def _get_retention_days(db: Session) -> dict:
    """Get configured retention days from app_config, with fallback defaults."""
    from app.app_config import setting
    base = setting("evidence_retention_days") or 365
    return {
        BEFORE: base,
        DURING: base,
        AFTER: base,
        COMPLAINT: base * 2,  # Keep complaint evidence longer
        ADMIN_REVIEW: base * 2,
    }


def _calculate_retain_until(stage: str, retention_days: dict) -> datetime:
    """Calculate the retain_until date for a given stage."""
    return datetime.utcnow() + timedelta(days=retention_days.get(stage, retention_days[BEFORE]))


@router.get("/evidence/retention/policy")
def get_retention_policy(
    admin: User = Depends(require_permission("staff")),
    db: Session = Depends(get_db),
):
    """Get current evidence retention policy configuration."""
    from app.app_config import setting
    base = setting("evidence_retention_days") or 365
    return {
        "base_retention_days": base,
        "per_stage": {
            BEFORE: base,
            DURING: base,
            AFTER: base,
            COMPLAINT: base * 2,
            ADMIN_REVIEW: base * 2,
        },
        "min_days": 30,
        "max_days": 3650,
    }


@router.post("/evidence/retention/policy")
def update_retention_policy(
    data: RetentionPolicyInput,
    admin: User = Depends(require_permission("settings")),
    db: Session = Depends(get_db),
):
    """Update evidence retention policy. Only OWNER can change this."""
    from app.authz import staff_role, OWNER
    if staff_role(admin) != OWNER:
        raise HTTPException(status_code=403, detail="Only Super Admins can change retention policy.")

    from app.app_config import save_value
    # Update base retention (used for BEFORE/DURING/AFTER)
    # Complaint and admin_review use 2x base
    save_value(db, "evidence_retention_days", data.before, staff_email(admin))

    audit.record(db, admin, "evidence.retention_policy.update", "evidence", None,
                 f"Updated retention policy: base={data.before} days",
                 {"before": data.before, "during": data.during, "after": data.after,
                  "complaint": data.complaint, "admin_review": data.admin_review})
    db.commit()

    return get_retention_policy(admin, db)


@router.post("/evidence/purge")
def purge_expired(
    data: PurgeInput,
    admin: User = Depends(require_permission("staff")),
    db: Session = Depends(get_db),
):
    """
    Remove files past their retention date. Skips any booking under
    investigation, disputed, refunded, or with an open complaint. The
    metadata row stays, so the record of what existed is kept.

    Supports dry-run mode, stage-specific purge, and custom age thresholds.
    """
    from app.models.verification import BookingServiceReport
    from app.app_config import setting

    now = datetime.utcnow()
    open_customer = {b for (b,) in db.query(Complaint.booking_id).filter(
        Complaint.status.in_(("OPEN", "RESPONDED", "NEEDS_REVIEW")))}
    open_partner = {b for (b,) in db.query(PartnerComplaint.booking_id).filter(
        PartnerComplaint.status.in_(("OPEN", "INVESTIGATING")))}
    held = {b for (b,) in db.query(BookingServiceReport.booking_id).filter(
        BookingServiceReport.under_investigation.is_(True))}
    disputed = {b for (b,) in db.query(BookingDetail.booking_id).filter(
        BookingDetail.lifecycle_status.in_((lifecycle.DISPUTED, lifecycle.REFUNDED)))}
    keep = open_customer | open_partner | held | disputed

    # Get retention policy
    retention_days = _get_retention_days(db)

    # Build query for expired evidence
    query = db.query(ServiceEvidence).filter(
        ServiceEvidence.retain_until < now,
        ServiceEvidence.purged_at.is_(None)
    )

    # Filter by stage if specified
    if data.stage:
        if data.stage not in STAGES:
            raise HTTPException(status_code=400, detail=f"Invalid stage: {data.stage}")
        query = query.filter(ServiceEvidence.stage == data.stage)

    # Filter by custom age if specified
    if data.older_than_days:
        cutoff = now - timedelta(days=data.older_than_days)
        query = query.filter(ServiceEvidence.retain_until < cutoff)

    due = query.all()
    to_purge = [row for row in due if row.booking_id not in keep]
    kept = len(due) - len(to_purge)

    if data.dry_run:
        return {"dry_run": True, "would_purge": len(to_purge), "kept_for_open_cases": kept,
                "bytes": sum(row.size_bytes for row in to_purge),
                "by_stage": _count_by_stage(to_purge)}

    purged = 0
    failed = 0

    for row in to_purge:
        try:
            evidence_store.purge_file(db, row)
            row.purged_at = now
            purged += 1
        except evidence_store.StorageError as e:
            logger.warning(f"Failed to purge evidence {row.id}: {e}")
            failed += 1
            continue

    audit.record(db, admin, "evidence.purge", "evidence", None,
                 f"Retention purge removed {purged} files ({kept} kept for open cases, {failed} failed)",
                 {"purged": purged, "kept": kept, "failed": failed, "dry_run": False,
                  "stage_filter": data.stage, "age_filter_days": data.older_than_days,
                  "by_stage": _count_by_stage(to_purge)})
    db.commit()

    return {"dry_run": False, "purged": purged, "kept_for_open_cases": kept, "failed": failed,
            "by_stage": _count_by_stage(to_purge)}


def _count_by_stage(rows: list) -> dict:
    counts = {stage: 0 for stage in STAGES}
    for row in rows:
        if row.stage in counts:
            counts[row.stage] += 1
    return counts


@router.post("/evidence/purge/schedule")
def schedule_purge(
    data: PurgeInput,
    admin: User = Depends(require_permission("settings")),
    db: Session = Depends(get_db),
):
    """
    Schedule an automated purge job. This creates a background task that runs
    the purge periodically. In production, this should be run via a cron job
    or scheduler. This endpoint just records the schedule preference.
    """
    from app.app_config import save_value

    # Store schedule config
    schedule_config = {
        "enabled": True,
        "interval_hours": 24,
        "dry_run_default": data.dry_run,
        "stage": data.stage,
        "older_than_days": data.older_than_days,
    }
    save_value(db, "evidence_purge_schedule", schedule_config, staff_email(admin))

    audit.record(db, admin, "evidence.purge.schedule", "evidence", None,
                 f"Scheduled automated evidence purge",
                 schedule_config)
    db.commit()

    return {"scheduled": True, "config": schedule_config}


@router.get("/evidence/purge/schedule")
def get_purge_schedule(
    admin: User = Depends(require_permission("staff")),
    db: Session = Depends(get_db),
):
    """Get the configured purge schedule."""
    from app.app_config import stored_value
    config = stored_value("evidence_purge_schedule", {})
    return {"schedule": config}
