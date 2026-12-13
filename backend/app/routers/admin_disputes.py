"""
Admin portal: complaints and disputes from both sides, reviews and
ratings, customer accounts, the partner verification queue, notification
deliveries and platform settings.

Customer complaints keep their own decision endpoint
(/admin/complaints/{id}/decide in routers/escalations.py), which applies
penalties. Everything here adds assignment, priority, categories, notes
and the full history on top.
"""

from datetime import datetime
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, or_
from sqlalchemy.orm import Session, aliased

import app.authz as authz
from app import audit, disputes, messaging
from app.admin_common import (
    as_uuid, is_deleted, iso, money, page_of, paginate, paging, parse_day, text_search, user_brief,
)
from app.app_config import PLATFORM_SETTINGS, SETTINGS, save_value, setting
from app.authz import has_permission, require_admin, require_permission
from app.database import get_db
from app.models.booking import Booking
from app.models.booking_detail import BookingDetail
from app.models.dispute import CATEGORIES, PRIORITIES, DisputeHistory, PartnerComplaint
from app.models.escalation import Complaint
from app.models.evidence import ServiceEvidence
from app.models.notification import NotificationDelivery
from app.models.partner import Partner
from app.models.partner_document import ID_DOCUMENT_TYPES, PartnerDocument
from app.models.payout import PartnerPayoutAccount
from app.models.review import Review
from app.models.service import Service
from app.models.staff import StaffMember
from app.models.user import User

router = APIRouter(prefix="/admin", tags=["Admin portal: disputes and people"])

CUSTOMER_OPEN = ("OPEN", "RESPONDED", "NEEDS_REVIEW")
PARTNER_OPEN = ("OPEN", "INVESTIGATING")

PARTNER_STATUSES = ("OPEN", "INVESTIGATING", "RESOLVED", "DISMISSED")


def staff_email(admin: User) -> str:
    return (admin.email or "").strip().lower()


# =========================================================
# COMPLAINTS AND DISPUTES
# =========================================================

def customer_item(complaint: Complaint, booking: Booking, title: str, customer: User, partner_user: User) -> dict:
    return {
        "kind": "CUSTOMER",
        "id": complaint.id,
        "booking_id": complaint.booking_id,
        "service": title,
        "raised_by": "Customer",
        "customer": user_brief(customer),
        "partner": {"id": complaint.partner_id, "name": partner_user.name, "phone": partner_user.phone},
        "category": complaint.category or disputes.category_for_reason(complaint.reason),
        "category_label": CATEGORIES.get(complaint.category or disputes.category_for_reason(complaint.reason)),
        "reason": complaint.reason,
        "description": complaint.description,
        "status": complaint.status,
        "open": complaint.status in CUSTOMER_OPEN,
        "priority": complaint.priority or "NORMAL",
        "assigned_to": complaint.assigned_to,
        "partner_response": complaint.partner_response,
        "resolution_notes": complaint.resolution_notes or complaint.admin_note,
        "respond_by": iso(complaint.respond_by),
        "created_at": iso(complaint.created_at),
        "closed_at": iso(complaint.closed_at),
    }


def partner_item(complaint: PartnerComplaint, booking: Booking, title: str, customer: User, partner_user: User) -> dict:
    return {
        "kind": "PARTNER",
        "id": complaint.id,
        "booking_id": complaint.booking_id,
        "service": title,
        "raised_by": "Partner",
        "customer": user_brief(customer),
        "partner": {"id": complaint.partner_id, "name": partner_user.name, "phone": partner_user.phone},
        "category": complaint.category,
        "category_label": CATEGORIES.get(complaint.category),
        "reason": None,
        "description": complaint.description,
        "status": complaint.status,
        "open": complaint.status in PARTNER_OPEN,
        "priority": complaint.priority,
        "assigned_to": complaint.assigned_to,
        "partner_response": None,
        "resolution_notes": complaint.resolution_notes,
        "respond_by": None,
        "created_at": iso(complaint.created_at),
        "closed_at": iso(complaint.closed_at),
    }


def _complaint_query(db: Session, model, kind: str):
    Customer = aliased(User)
    PartnerUser = aliased(User)

    query = (
        db.query(model, Booking, Service.title, Customer, PartnerUser)
        .join(Booking, Booking.id == model.booking_id)
        .join(Service, Service.id == Booking.service_id)
        .join(Customer, Customer.id == model.customer_id)
        .join(Partner, Partner.id == model.partner_id)
        .join(PartnerUser, PartnerUser.id == Partner.user_id)
    )

    return query, Customer, PartnerUser


@router.get("/disputes")
def list_disputes(
    kind: Optional[Literal["CUSTOMER", "PARTNER"]] = None,
    state: Optional[Literal["open", "closed"]] = "open",
    status: Optional[str] = None,
    category: Optional[str] = None,
    priority: Optional[str] = None,
    assigned: Optional[str] = None,
    q: Optional[str] = None,
    date_from: Optional[str] = Query(None, alias="from"),
    date_to: Optional[str] = Query(None, alias="to"),
    pages: tuple = Depends(paging),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Customer and partner complaints in one list, most urgent first."""
    page, page_size = pages
    since, until = parse_day(date_from), parse_day(date_to, end=True)
    me = staff_email(admin)
    items = []

    for model, kind_name, open_states, build in (
        (Complaint, "CUSTOMER", CUSTOMER_OPEN, customer_item),
        (PartnerComplaint, "PARTNER", PARTNER_OPEN, partner_item),
    ):
        if kind and kind != kind_name:
            continue

        query, Customer, PartnerUser = _complaint_query(db, model, kind_name)

        if state == "open":
            query = query.filter(model.status.in_(open_states))
        elif state == "closed":
            query = query.filter(model.status.notin_(open_states))

        if status:
            query = query.filter(model.status == status)

        if category:
            query = query.filter(model.category == category)

        if priority:
            query = query.filter(model.priority == priority)

        if assigned == "me":
            query = query.filter(model.assigned_to == me)
        elif assigned == "none":
            query = query.filter(model.assigned_to.is_(None))
        elif assigned:
            query = query.filter(model.assigned_to == assigned.lower())

        if since:
            query = query.filter(model.created_at >= since)

        if until:
            query = query.filter(model.created_at < until)

        search = text_search(q, Customer.name, Customer.phone, PartnerUser.name, PartnerUser.phone,
                             model.description, Service.title)

        if search is not None:
            query = query.filter(search)

        items.extend(build(*row) for row in query.all())

    rank = {"URGENT": 0, "HIGH": 1, "NORMAL": 2, "LOW": 3}
    items.sort(key=lambda item: (not item["open"], rank.get(item["priority"], 2),
                                 item["status"] != "NEEDS_REVIEW", -(datetime.fromisoformat(item["created_at"].rstrip("Z")).timestamp() if item["created_at"] else 0)))

    total = len(items)
    start = (page - 1) * page_size

    counts = {
        "customer_open": db.query(func.count(Complaint.id)).filter(Complaint.status.in_(CUSTOMER_OPEN)).scalar(),
        "customer_needs_review": db.query(func.count(Complaint.id)).filter(Complaint.status == "NEEDS_REVIEW").scalar(),
        "partner_open": db.query(func.count(PartnerComplaint.id)).filter(PartnerComplaint.status.in_(PARTNER_OPEN)).scalar(),
        "assigned_to_me": (
            db.query(func.count(Complaint.id)).filter(Complaint.assigned_to == me, Complaint.status.in_(CUSTOMER_OPEN)).scalar()
            + db.query(func.count(PartnerComplaint.id)).filter(PartnerComplaint.assigned_to == me,
                                                               PartnerComplaint.status.in_(PARTNER_OPEN)).scalar()
        ),
    }

    return page_of(items[start:start + page_size], total, page, page_size, counts=counts,
                   categories=[{"value": key, "label": label} for key, label in CATEGORIES.items()],
                   priorities=list(PRIORITIES))


def load_complaint(db: Session, kind: str, complaint_id: str):
    model = Complaint if kind == "CUSTOMER" else PartnerComplaint if kind == "PARTNER" else None

    if model is None:
        raise HTTPException(status_code=404, detail="Unknown complaint type")

    row = db.get(model, as_uuid(complaint_id)) if as_uuid(complaint_id) else None

    if row is None:
        raise HTTPException(status_code=404, detail="Complaint not found")

    return row


@router.get("/disputes/{kind}/{complaint_id}")
def dispute_detail(kind: str, complaint_id: str, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    kind = kind.upper()
    complaint = load_complaint(db, kind, complaint_id)
    booking = db.get(Booking, complaint.booking_id)
    title = db.get(Service, booking.service_id).title
    customer = db.get(User, complaint.customer_id)
    partner = db.get(Partner, complaint.partner_id)
    partner_user = db.get(User, partner.user_id)
    build = customer_item if kind == "CUSTOMER" else partner_item

    history = (
        db.query(DisputeHistory)
        .filter(DisputeHistory.complaint_kind == kind, DisputeHistory.complaint_id == complaint.id)
        .order_by(DisputeHistory.created_at.asc()).all()
    )
    evidence = dict(
        db.query(ServiceEvidence.stage, func.count(ServiceEvidence.id))
        .filter(ServiceEvidence.booking_id == booking.id).group_by(ServiceEvidence.stage).all()
    )
    detail = db.get(BookingDetail, booking.id)

    return {
        **build(complaint, booking, title, customer, partner_user),
        "admin_note": getattr(complaint, "admin_note", None),
        "booking": {"id": booking.id, "status": booking.status,
                    "lifecycle_status": detail.lifecycle_status if detail else None,
                    "total_amount": money(booking.total_amount),
                    "payment_status": detail.payment_status if detail else None,
                    "booking_time": iso(booking.booking_time)},
        "evidence": {stage: int(count) for stage, count in evidence.items()},
        "history": [
            {"actor": row.actor_email or row.actor_type, "actor_type": row.actor_type, "action": row.action,
             "from": row.from_status, "to": row.to_status, "note": row.note, "at": iso(row.created_at)}
            for row in history
        ],
        "can_decide": has_permission(admin, "trust"),
    }


class DisputeUpdate(BaseModel):
    assigned_to: Optional[str] = Field(default=None, max_length=200)
    priority: Optional[Literal["LOW", "NORMAL", "HIGH", "URGENT"]] = None
    category: Optional[str] = None
    note: Optional[str] = Field(default=None, max_length=2000)
    # Partner complaints only; customer ones are decided with /admin/complaints/{id}/decide
    status: Optional[Literal["OPEN", "INVESTIGATING", "RESOLVED", "DISMISSED"]] = None
    resolution_notes: Optional[str] = Field(default=None, max_length=2000)


@router.post("/disputes/{kind}/{complaint_id}")
def update_dispute(
    kind: str,
    complaint_id: str,
    data: DisputeUpdate,
    admin: User = Depends(require_permission("trust")),
    db: Session = Depends(get_db),
):
    kind = kind.upper()
    complaint = load_complaint(db, kind, complaint_id)
    email = staff_email(admin)
    changes = []

    def log(action, note=None, from_status=None, to_status=None):
        disputes.log(db, kind, complaint.id, complaint.booking_id, "ADMIN", action, from_status, to_status,
                     note, actor_email=email, actor_user_id=admin.id)

    if data.assigned_to is not None:
        target = data.assigned_to.strip().lower()
        target = email if target == "me" else target

        if target and target not in authz.ADMIN_EMAILS and not (
            (row := db.get(StaffMember, target)) and row.active
        ):
            raise HTTPException(status_code=422, detail="Assign it to someone on the staff list.")

        complaint.assigned_to = target or None
        log("ASSIGNED", f"Assigned to {target}" if target else "Unassigned")
        changes.append(f"assigned to {target or 'nobody'}")

    if data.priority and data.priority != complaint.priority:
        log("PRIORITY", f"{complaint.priority} → {data.priority}")
        complaint.priority = data.priority
        changes.append(f"priority {data.priority.lower()}")

    if data.category:
        if data.category not in CATEGORIES:
            raise HTTPException(status_code=422, detail="Unknown category")
        log("CATEGORY", f"{complaint.category} → {data.category}")
        complaint.category = data.category
        changes.append(f"category {CATEGORIES[data.category].lower()}")

    if data.note and data.note.strip():
        log("NOTE", data.note.strip())
        changes.append("note added")

    if data.resolution_notes is not None:
        complaint.resolution_notes = data.resolution_notes.strip() or None

    if data.status:
        if kind == "CUSTOMER":
            raise HTTPException(status_code=409, detail="Decide customer complaints with Uphold or Dismiss.")

        if data.status in ("RESOLVED", "DISMISSED") and not (complaint.resolution_notes or "").strip():
            raise HTTPException(status_code=422, detail="Write the resolution before closing it.")

        previous = complaint.status

        if previous != data.status:
            complaint.status = data.status
            complaint.closed_at = datetime.utcnow() if data.status in ("RESOLVED", "DISMISSED") else None
            log("RESOLVED" if complaint.closed_at else "STATUS", complaint.resolution_notes, previous, data.status)
            changes.append(f"status {data.status.lower()}")

            if data.status == "INVESTIGATING":
                disputes.mark_disputed(db, complaint.booking_id, "Partner complaint under investigation",
                                       "ADMIN", email, admin.id, "ADMIN")
            elif complaint.closed_at:
                disputes.clear_dispute(db, complaint.booking_id, f"Partner complaint {data.status.lower()}",
                                       "ADMIN", email, admin.id, "ADMIN")

                partner = db.get(Partner, complaint.partner_id)
                messaging.notify(
                    db, db.get(User, partner.user_id), "partner", "Your report was answered",
                    f"GigEzee {data.status.lower()} your report: {complaint.resolution_notes}",
                    screen="partner", tab="jobs", booking_id=complaint.booking_id,
                )

    if kind == "CUSTOMER" and data.resolution_notes:
        customer = db.get(User, complaint.customer_id)
        service = db.get(Service, db.get(Booking, complaint.booking_id).service_id)
        messaging.notify(
            db, customer, "member", "Update on your complaint", data.resolution_notes.strip()[:300],
            screen="tracking", tab="requests",
            email=("complaint_update", {"service": service.title, "status": "see the app for details"}),
            booking_id=complaint.booking_id,
        )

    audit.record(db, admin, "dispute.update", "complaint", complaint.id,
                 f"Updated a {kind.lower()} complaint: {', '.join(changes) or 'notes'}",
                 data.model_dump(exclude_none=True))
    db.commit()

    return dispute_detail(kind, str(complaint.id), admin, db)


# =========================================================
# REVIEWS AND RATINGS
# =========================================================

@router.get("/reviews")
def list_reviews(
    rating: Optional[int] = Query(None, ge=1, le=5),
    max_rating: Optional[int] = Query(None, ge=1, le=5),
    partner_id: Optional[str] = None,
    service_id: Optional[str] = None,
    with_text: bool = False,
    q: Optional[str] = None,
    date_from: Optional[str] = Query(None, alias="from"),
    date_to: Optional[str] = Query(None, alias="to"),
    pages: tuple = Depends(paging),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    page, page_size = pages
    Customer = aliased(User)
    PartnerUser = aliased(User)
    query = (
        db.query(Review, Booking, Service.title, Customer, PartnerUser)
        .join(Booking, Booking.id == Review.booking_id)
        .join(Service, Service.id == Booking.service_id)
        .join(Customer, Customer.id == Booking.user_id)
        .join(Partner, Partner.id == Booking.partner_id)
        .join(PartnerUser, PartnerUser.id == Partner.user_id)
    )

    if rating:
        query = query.filter(Review.rating == rating)

    if max_rating:
        query = query.filter(Review.rating <= max_rating)

    if as_uuid(partner_id):
        query = query.filter(Booking.partner_id == as_uuid(partner_id))

    if as_uuid(service_id):
        query = query.filter(Booking.service_id == as_uuid(service_id))

    if with_text:
        query = query.filter(Review.feedback.isnot(None), Review.feedback != "")

    since, until = parse_day(date_from), parse_day(date_to, end=True)

    if since:
        query = query.filter(Review.created_at >= since)

    if until:
        query = query.filter(Review.created_at < until)

    search = text_search(q, Review.feedback, Customer.name, PartnerUser.name, Service.title)

    if search is not None:
        query = query.filter(search)

    rows, total = paginate(query.order_by(Review.created_at.desc()), page, page_size)

    distribution = dict(db.query(Review.rating, func.count(Review.id)).group_by(Review.rating).all())
    average = db.query(func.avg(Review.rating)).scalar()

    PU = aliased(User)
    top = (
        db.query(Partner.id, PU.name, func.avg(Review.rating), func.count(Review.id))
        .join(Booking, Booking.partner_id == Partner.id)
        .join(Review, Review.booking_id == Booking.id)
        .join(PU, PU.id == Partner.user_id)
        .group_by(Partner.id, PU.name)
        .having(func.count(Review.id) >= 1)
        .order_by(func.avg(Review.rating).asc())
        .limit(10)
        .all()
    )

    return page_of(
        [
            {
                "id": review.id, "booking_id": review.booking_id, "rating": review.rating,
                "feedback": review.feedback, "created_at": iso(review.created_at), "service": title,
                "customer": {"id": customer.id, "name": customer.name},
                "partner": {"id": booking.partner_id, "name": partner_user.name},
            }
            for review, booking, title, customer, partner_user in rows
        ],
        total, page, page_size,
        distribution={str(star): int(distribution.get(star, 0)) for star in range(1, 6)},
        average=round(float(average), 2) if average is not None else None,
        lowest_rated=[
            {"partner_id": pid, "name": name, "average": round(float(avg), 2), "reviews": int(count)}
            for pid, name, avg, count in top
        ],
    )


# =========================================================
# CUSTOMER ACCOUNTS
# =========================================================

class SuspendInput(BaseModel):
    reason: str = Field(min_length=5, max_length=500)


def account_view(user: User) -> dict:
    return {
        "id": user.id,
        "account_status": user.account_status,
        "suspended_at": iso(user.suspended_at),
        "suspension_reason": user.suspension_reason,
        "suspended_by": user.suspended_by,
    }


@router.post("/users/{user_id}/suspend")
def suspend_user(
    user_id: str,
    data: SuspendInput,
    admin: User = Depends(require_permission("customers")),
    db: Session = Depends(get_db),
):
    user = db.get(User, as_uuid(user_id)) if as_uuid(user_id) else None

    if user is None or is_deleted(user):
        raise HTTPException(status_code=404, detail="Account not found")

    if user.id == admin.id:
        raise HTTPException(status_code=409, detail="You can't suspend yourself.")

    if authz.staff_role(user) is not None:
        raise HTTPException(status_code=409, detail="Remove this person from staff before suspending their account.")

    if user.account_status == "SUSPENDED":
        raise HTTPException(status_code=409, detail="This account is already suspended.")

    user.account_status = "SUSPENDED"
    user.suspended_at = datetime.utcnow()
    user.suspension_reason = data.reason.strip()
    user.suspended_by = staff_email(admin)

    reason = user.suspension_reason.rstrip(".")

    # A partner reads it in the partner app, where "member" notices never show
    if user.role == "PARTNER":
        messaging.notify(db, user, "partner", "Your account is suspended",
                         f"Reason: {reason}. You can't take jobs or make changes until GigEzee "
                         "restores it. Contact GigEzee support if you think this is a mistake.",
                         screen="partner", tab="home")
    else:
        messaging.notify(db, user, "member", "Your account is suspended",
                         f"Reason: {reason}. Contact GigEzee support if you think this is a mistake.",
                         screen="profile")
    audit.record(db, admin, "user.suspend", "user", user.id,
                 f"Suspended {user.name}: {user.suspension_reason}", {"reason": user.suspension_reason})
    db.commit()

    return account_view(user)


@router.post("/users/{user_id}/restore")
def restore_user(
    user_id: str,
    data: SuspendInput,
    admin: User = Depends(require_permission("customers")),
    db: Session = Depends(get_db),
):
    user = db.get(User, as_uuid(user_id)) if as_uuid(user_id) else None

    if user is None:
        raise HTTPException(status_code=404, detail="Account not found")

    if user.account_status != "SUSPENDED":
        raise HTTPException(status_code=409, detail="This account isn't suspended.")

    previous_reason = user.suspension_reason
    user.account_status = "ACTIVE"
    user.suspended_at = None
    user.suspension_reason = None
    user.suspended_by = None

    if user.role == "PARTNER":
        messaging.notify(db, user, "partner", "Your account is restored",
                         "You can take jobs and use GigEzee as usual again.", screen="partner", tab="home")
    else:
        messaging.notify(db, user, "member", "Your account is restored",
                         "You can book and use GigEzee as usual again.", screen="home")
    audit.record(db, admin, "user.restore", "user", user.id,
                 f"Restored {user.name}: {data.reason.strip()}",
                 {"reason": data.reason.strip(), "was_suspended_for": previous_reason})
    db.commit()

    return account_view(user)


# =========================================================
# PARTNER VERIFICATION QUEUE
# Registered -> Documents submitted -> Under review -> Verified / Rejected
# =========================================================

def stage_of(id_check_status: Optional[str], review_started_at) -> str:
    if id_check_status in ("VERIFIED", "REJECTED"):
        return id_check_status

    if id_check_status == "UNDER_REVIEW":
        return "UNDER_REVIEW" if review_started_at else "DOCUMENTS_SUBMITTED"

    return "REGISTERED"


def verification_stage(partner: Partner) -> str:
    return stage_of(partner.id_check_status, partner.review_started_at)


STAGE_LABELS = {
    "REGISTERED": "Registered",
    "DOCUMENTS_SUBMITTED": "Documents submitted",
    "UNDER_REVIEW": "Under review",
    "VERIFIED": "Verified",
    "REJECTED": "Rejected",
}


@router.get("/partner-verification")
def verification_queue(
    stage: Optional[str] = "DOCUMENTS_SUBMITTED",
    police: Optional[Literal["UNDER_REVIEW", "VERIFIED", "REJECTED", "NOT_SUBMITTED"]] = None,
    q: Optional[str] = None,
    pages: tuple = Depends(paging),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    page, page_size = pages
    query = db.query(Partner, User).join(User, User.id == Partner.user_id).filter(~User.firebase_uid.startswith("deleted:"))

    if stage == "REGISTERED":
        query = query.filter(Partner.id_check_status == "NOT_SUBMITTED")
    elif stage == "DOCUMENTS_SUBMITTED":
        query = query.filter(Partner.id_check_status == "UNDER_REVIEW", Partner.review_started_at.is_(None))
    elif stage == "UNDER_REVIEW":
        query = query.filter(Partner.id_check_status == "UNDER_REVIEW", Partner.review_started_at.isnot(None))
    elif stage in ("VERIFIED", "REJECTED"):
        query = query.filter(Partner.id_check_status == stage)
    elif stage == "WAITING":
        query = query.filter(or_(Partner.id_check_status == "UNDER_REVIEW",
                                 Partner.police_verification_status == "UNDER_REVIEW"))

    if police:
        query = query.filter(Partner.police_verification_status == police)

    search = text_search(q, User.name, User.email, User.phone)

    if search is not None:
        query = query.filter(search)

    rows, total = paginate(query.order_by(User.created_at.asc()), page, page_size)
    ids = [partner.id for partner, _ in rows]
    documents = {}

    if ids:
        for partner_id, document_type, uploaded_at in db.query(
            PartnerDocument.partner_id, PartnerDocument.document_type, PartnerDocument.uploaded_at
        ).filter(PartnerDocument.partner_id.in_(ids)):
            documents.setdefault(partner_id, {})[document_type] = iso(uploaded_at)

    accounts = {row.partner_id: row for row in db.query(PartnerPayoutAccount).filter(PartnerPayoutAccount.partner_id.in_(ids))} if ids else {}

    all_partners = db.query(Partner.id_check_status, Partner.review_started_at).all()
    counts = {key: 0 for key in STAGE_LABELS}

    for status, started in all_partners:
        counts[stage_of(status, started)] += 1

    return page_of(
        [
            {
                "id": partner.id,
                "user_id": user.id,
                "name": user.name,
                "email": user.email,
                "phone": user.phone,
                "registered_at": iso(user.created_at),
                "stage": verification_stage(partner),
                "stage_label": STAGE_LABELS[verification_stage(partner)],
                "id_check_status": partner.id_check_status,
                "id_rejection_reason": partner.id_rejection_reason,
                "review_started_at": iso(partner.review_started_at),
                "review_started_by": partner.review_started_by,
                "police_verification_status": partner.police_verification_status,
                "police_rejection_reason": partner.police_rejection_reason,
                "documents": {
                    kind: documents.get(partner.id, {}).get(document_type)
                    for kind, document_type in {**ID_DOCUMENT_TYPES, "police": "POLICE_CERTIFICATE"}.items()
                },
                "bank_status": accounts[partner.id].status if partner.id in accounts else "NOT_SET",
                "bank_last4": accounts[partner.id].bank_last4 if partner.id in accounts and has_permission(admin, "finance") else None,
                "deactivated": partner.deactivated_at is not None,
            }
            for partner, user in rows
        ],
        total, page, page_size,
        counts=counts,
        police_waiting=db.query(func.count(Partner.id)).filter(Partner.police_verification_status == "UNDER_REVIEW").scalar(),
        can_decide=has_permission(admin, "partners"),
        can_open_documents=has_permission(admin, "documents"),
    )


@router.post("/partners/{partner_id}/review/start")
def start_review(partner_id: str, admin: User = Depends(require_permission("partners")), db: Session = Depends(get_db)):
    partner = db.get(Partner, as_uuid(partner_id)) if as_uuid(partner_id) else None

    if partner is None:
        raise HTTPException(status_code=404, detail="Partner not found")

    if partner.id_check_status != "UNDER_REVIEW":
        raise HTTPException(status_code=409, detail="This partner hasn't submitted all their documents.")

    partner.review_started_at = datetime.utcnow()
    partner.review_started_by = staff_email(admin)
    audit.record(db, admin, "partner.review_start", "partner", partner.id, "Started reviewing ID documents")
    db.commit()

    return {"id": partner.id, "stage": verification_stage(partner), "review_started_by": partner.review_started_by}


# =========================================================
# NOTIFICATION DELIVERIES (SMS and email)
# =========================================================

@router.get("/notification-deliveries")
def deliveries(
    channel: Optional[Literal["SMS", "EMAIL"]] = None,
    status: Optional[Literal["SENT", "FAILED", "SKIPPED"]] = None,
    template: Optional[str] = None,
    pages: tuple = Depends(paging),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    page, page_size = pages
    query = db.query(NotificationDelivery, User).outerjoin(User, User.id == NotificationDelivery.user_id)

    if channel:
        query = query.filter(NotificationDelivery.channel == channel)

    if status:
        query = query.filter(NotificationDelivery.status == status)

    if template:
        query = query.filter(NotificationDelivery.template == template)

    rows, total = paginate(query.order_by(NotificationDelivery.created_at.desc()), page, page_size)

    summary = {
        f"{channel}:{status}": int(count)
        for channel, status, count in db.query(
            NotificationDelivery.channel, NotificationDelivery.status, func.count(NotificationDelivery.id)
        ).group_by(NotificationDelivery.channel, NotificationDelivery.status)
    }

    return page_of(
        [
            {
                "id": row.id, "channel": row.channel, "template": row.template, "destination": row.destination,
                "status": row.status, "provider": row.provider, "provider_ref": row.provider_ref,
                "error": row.error, "booking_id": row.booking_id, "created_at": iso(row.created_at),
                "user": {"id": user.id, "name": user.name} if user else None,
            }
            for row, user in rows
        ],
        total, page, page_size,
        summary=summary,
        sms_configured=messaging.sms_configured(),
        email_configured=messaging.email_configured(),
        templates=sorted(messaging.SMS_TEMPLATES),
    )


# =========================================================
# PLATFORM SETTINGS
# =========================================================

def platform_settings_view(admin: User) -> dict:
    groups = {}

    for key, meta in PLATFORM_SETTINGS.items():
        spec = SETTINGS[key]
        groups.setdefault(meta["group"], []).append({
            "key": key,
            "label": meta["label"],
            "hint": meta["hint"],
            "value": setting(key),
            "default": spec["default"],
            "min": spec["min"],
            "max": spec["max"],
            "step": meta.get("step", 1),
            "boolean": bool(meta.get("boolean")),
            "editable": has_permission(admin, meta["permission"]),
        })

    return {
        "groups": [{"title": title, "settings": items} for title, items in groups.items()],
        "integrations": {
            "sms": messaging.sms_configured(),
            "email": messaging.email_configured(),
        },
    }


@router.get("/platform-settings")
def get_platform_settings(admin: User = Depends(require_admin)):
    return platform_settings_view(admin)


class PlatformSettingsInput(BaseModel):
    values: dict[str, float]


@router.put("/platform-settings")
def put_platform_settings(
    data: PlatformSettingsInput,
    admin: User = Depends(require_permission("settings")),
    db: Session = Depends(get_db),
):
    """Check every value first, so a bad one saves nothing."""
    changes = {}

    for key, value in data.values.items():
        meta = PLATFORM_SETTINGS.get(key)

        if meta is None:
            raise HTTPException(status_code=400, detail=f"Unknown setting {key}")

        if not has_permission(admin, meta["permission"]):
            raise HTTPException(status_code=403, detail=f"Your role can't change “{meta['label']}”.")

        spec = SETTINGS[key]

        if not spec["min"] <= value <= spec["max"]:
            raise HTTPException(status_code=400, detail=f"{meta['label']} must be between {spec['min']} and {spec['max']}.")

        value = round(value) if meta.get("boolean") or meta.get("step", 1) >= 1 else round(value, 2)

        if setting(key) != value:
            changes[key] = (setting(key), value)

    if changes:
        audit.record(
            db, admin, "settings.platform", "settings", None,
            "Changed " + ", ".join(f"{PLATFORM_SETTINGS[key]['label'].lower()} {old:g} → {new:g}"
                                   for key, (old, new) in changes.items()),
            {"before": {key: old for key, (old, _) in changes.items()},
             "after": {key: new for key, (_, new) in changes.items()}},
        )

        for key, (_, new) in changes.items():
            save_value(db, key, new, staff_email(admin))

    db.commit()

    return platform_settings_view(admin)
