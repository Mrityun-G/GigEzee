from datetime import datetime, timedelta
from typing import Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import or_
from sqlalchemy.orm import Session, aliased

from app import audit, disputes, messaging
from app.auth import current_firebase_uid
from app.authz import (  # noqa: F401  (re-exported for older imports)
    PERMISSIONS,
    effective_permissions,
    ROLE_LABELS,
    ROLE_PERMISSIONS,
    is_admin,
    require_admin,
    require_permission,
    require_user,
    signed_in_user,
    staff_role,
)
from app.config import (
    COMPLAINT_RESPONSE_HOURS,
    STRIKES_TO_SUSPEND,
    STRIKE_WINDOW_DAYS,
    SUSPENSION_DAYS,
)
from app.app_config import content
from app.database import get_db
from app.escalations import (
    is_deactivated,
    is_suspended,
    penalize,
    refresh_suspension,
    safe_sweep,
)
from app.models.booking import Booking
from app.models.booking_detail import BookingDetail
from app.models.escalation import Complaint, PartnerEscalation
from app.models.partner import Partner
from app.models.partner_document import ID_DOCUMENT_TYPES, PartnerDocument
from app.models.service import Service
from app.models.user import User


# =========================================================
# COMPLAINTS AND ESCALATIONS
# Customers raise complaints, partners reply, and GigEzee staff
# (GIGEZEE_ADMIN_EMAILS) review escalations and can overturn them.
# =========================================================

router = APIRouter(tags=["Escalations"])

def reason_labels() -> dict:
    """Complaint reasons staff manage in the app content (value: label)."""
    return {item["value"]: item["label"] for item in content("complaint_reasons")}


def reason_label(reason: str) -> str:
    return reason_labels().get(reason, reason)

SOURCE_LABELS = {
    "COMPLAINT_UNANSWERED": "Didn't reply to a complaint in time",
    "COMPLAINT_UPHELD": "Customer complaint upheld by GigEzee",
    "JOB_NOT_STARTED": "Accepted job not started on time",
    "JOB_NOT_FINISHED": "Started job not finished on time",
    "ADMIN": "Escalated by GigEzee",
}

# Bookings a customer can complain about: a partner had taken the job
COMPLAINABLE_STATUSES = ("ACCEPTED", "IN_PROGRESS", "COMPLETED", "CANCELLED")


def to_iso_utc(value: Optional[datetime]) -> Optional[str]:
    return f"{value.isoformat()}Z" if value else None


def complaint_response(complaint: Complaint) -> dict:
    return {
        "id": complaint.id,
        "booking_id": complaint.booking_id,
        "reason": complaint.reason,
        "reason_label": reason_label(complaint.reason),
        "description": complaint.description,
        "status": complaint.status,
        "partner_response": complaint.partner_response,
        "admin_note": complaint.admin_note,
        "category": complaint.category,
        "resolution_notes": complaint.resolution_notes,
        "created_at": to_iso_utc(complaint.created_at),
        "respond_by": to_iso_utc(complaint.respond_by),
        "responded_at": to_iso_utc(complaint.responded_at),
        "closed_at": to_iso_utc(complaint.closed_at),
    }


def escalation_response(escalation: PartnerEscalation) -> dict:
    return {
        "id": escalation.id,
        "booking_id": escalation.booking_id,
        "complaint_id": escalation.complaint_id,
        "source": escalation.source,
        "source_label": SOURCE_LABELS.get(escalation.source, escalation.source),
        "severity": escalation.severity,
        "reason": escalation.reason,
        "status": escalation.status,
        "created_at": to_iso_utc(escalation.created_at),
        "overturned_at": to_iso_utc(escalation.overturned_at),
        "overturn_note": escalation.overturn_note,
    }


def complaints_by_booking(db: Session, booking_ids: list) -> dict:
    """Each booking's complaint, for showing on bills."""
    if not booking_ids:
        return {}

    return {
        complaint.booking_id: complaint_response(complaint)
        for complaint in db.query(Complaint).filter(
            Complaint.booking_id.in_(booking_ids)
        )
    }


def get_complaint(db: Session, complaint_id: UUID) -> Complaint:
    complaint = db.get(Complaint, complaint_id)

    if not complaint:
        raise HTTPException(status_code=404, detail="Complaint not found")

    return complaint


# ---------------------------------------------------------
# Customers
# ---------------------------------------------------------

class ComplaintCreate(BaseModel):
    booking_id: UUID
    reason: str = Field(min_length=1, max_length=30)
    description: str = Field(default="", max_length=1000)


@router.post("/complaints")
def create_complaint(
    data: ComplaintCreate,
    firebase_uid: str = Depends(current_firebase_uid),
    db: Session = Depends(get_db)
):
    customer = signed_in_user(db, firebase_uid)
    booking = db.get(Booking, data.booking_id)

    if data.reason not in reason_labels():
        raise HTTPException(status_code=400, detail="Please choose a reason")

    if not booking:
        raise HTTPException(status_code=404, detail="Booking not found")

    # Usually another tab signed this browser in as someone else (e.g. the
    # partner): Firebase keeps one sign-in per browser
    if booking.user_id != customer.id:
        raise HTTPException(
            status_code=403,
            detail=(
                f"You're signed in as {customer.name}, but this job belongs to "
                "another account. Sign in again with the customer's account."
            )
        )

    if booking.status not in COMPLAINABLE_STATUSES:
        raise HTTPException(
            status_code=409,
            detail="You can report a problem once a partner has taken the job."
        )

    if db.query(Complaint).filter(Complaint.booking_id == booking.id).first():
        raise HTTPException(
            status_code=409,
            detail="You've already reported a problem with this job."
        )

    now = datetime.utcnow()

    complaint = Complaint(
        booking_id=booking.id,
        partner_id=booking.partner_id,
        customer_id=customer.id,
        reason=data.reason,
        category=disputes.category_for_reason(data.reason),
        description=data.description.strip() or None,
        created_at=now,
        respond_by=now + timedelta(hours=COMPLAINT_RESPONSE_HOURS)
    )

    db.add(complaint)
    db.flush()
    disputes.log(db, "CUSTOMER", complaint.id, booking.id, "CUSTOMER", "CREATED",
                 to_status="OPEN", note=f"{reason_label(data.reason)}: {complaint.description or ''}",
                 actor_user_id=customer.id)
    db.commit()

    return complaint_response(complaint)


def own_customer_complaint(db: Session, complaint_id: UUID, firebase_uid: str):
    complaint = get_complaint(db, complaint_id)

    if complaint.customer_id != signed_in_user(db, firebase_uid).id:
        raise HTTPException(status_code=404, detail="Complaint not found")

    return complaint


@router.post("/complaints/{complaint_id}/resolve")
def resolve_complaint(
    complaint_id: UUID,
    firebase_uid: str = Depends(current_firebase_uid),
    db: Session = Depends(get_db)
):
    """The customer is happy; the complaint closes with no penalty."""
    complaint = own_customer_complaint(db, complaint_id, firebase_uid)

    if complaint.status not in ("OPEN", "RESPONDED"):
        raise HTTPException(status_code=409, detail="This complaint is already closed.")

    previous = complaint.status
    complaint.status = "RESOLVED"
    complaint.closed_at = datetime.utcnow()
    disputes.log(db, "CUSTOMER", complaint.id, complaint.booking_id, "CUSTOMER", "RESOLVED",
                 previous, "RESOLVED", "The customer is satisfied", actor_user_id=complaint.customer_id)
    disputes.clear_dispute(db, complaint.booking_id, "Complaint resolved by the customer")
    db.commit()

    return complaint_response(complaint)


@router.post("/complaints/{complaint_id}/escalate")
def escalate_complaint(
    complaint_id: UUID,
    firebase_uid: str = Depends(current_firebase_uid),
    db: Session = Depends(get_db)
):
    """The customer isn't satisfied with the reply; GigEzee staff decide."""
    complaint = own_customer_complaint(db, complaint_id, firebase_uid)

    if complaint.status != "RESPONDED":
        raise HTTPException(
            status_code=409,
            detail="You can escalate once the partner has replied."
        )

    complaint.status = "NEEDS_REVIEW"
    disputes.log(db, "CUSTOMER", complaint.id, complaint.booking_id, "CUSTOMER", "STATUS",
                 "RESPONDED", "NEEDS_REVIEW", "The customer asked GigEzee to decide",
                 actor_user_id=complaint.customer_id)
    disputes.mark_disputed(db, complaint.booking_id, "Customer escalated a complaint to GigEzee",
                           actor_user_id=complaint.customer_id, actor_role="CUSTOMER")
    db.commit()

    return complaint_response(complaint)


# ---------------------------------------------------------
# Partners
# ---------------------------------------------------------

def own_partner(db: Session, identifier: UUID, firebase_uid: str) -> Partner:
    row = (
        db.query(Partner, User)
        .join(User, User.id == Partner.user_id)
        .filter(or_(Partner.id == identifier, Partner.user_id == identifier))
        .first()
    )

    if not row:
        raise HTTPException(status_code=404, detail="Partner not found")

    partner, user = row

    if user.firebase_uid != firebase_uid:
        raise HTTPException(
            status_code=403,
            detail="You can only see your own record."
        )

    return partner


class ComplaintReply(BaseModel):
    response: str = Field(min_length=3, max_length=1000)


@router.post("/complaints/{complaint_id}/respond")
def respond_to_complaint(
    complaint_id: UUID,
    data: ComplaintReply,
    firebase_uid: str = Depends(current_firebase_uid),
    db: Session = Depends(get_db)
):
    complaint = get_complaint(db, complaint_id)
    own_partner(db, complaint.partner_id, firebase_uid)

    if complaint.status != "OPEN":
        raise HTTPException(
            status_code=409,
            detail="This complaint can't be answered any more."
        )

    if complaint.respond_by < datetime.utcnow():
        raise HTTPException(
            status_code=409,
            detail="The time to reply has passed; this complaint was escalated."
        )

    complaint.partner_response = data.response.strip()
    complaint.responded_at = datetime.utcnow()

    # A phone customer has no app to read the reply and accept or
    # escalate it, so GigEzee decides straight away
    detail = db.get(BookingDetail, complaint.booking_id)
    complaint.status = (
        "NEEDS_REVIEW"
        if detail and detail.source == "PHONE"
        else "RESPONDED"
    )
    disputes.log(db, "CUSTOMER", complaint.id, complaint.booking_id, "PARTNER", "REPLIED",
                 "OPEN", complaint.status, complaint.partner_response)

    if complaint.status == "NEEDS_REVIEW":
        disputes.mark_disputed(db, complaint.booking_id, "Phone complaint waiting for a GigEzee decision")

    db.commit()

    return complaint_response(complaint)


@router.get("/partners/{identifier}/reliability")
def get_partner_reliability(
    identifier: UUID,
    firebase_uid: str = Depends(current_firebase_uid),
    db: Session = Depends(get_db)
):
    """The partner's own record: score, suspension, complaints, history."""
    partner = own_partner(db, identifier, firebase_uid)

    # Make sure anything overdue is on the record before showing it
    safe_sweep(db)
    db.refresh(partner)

    since = datetime.utcnow() - timedelta(days=STRIKE_WINDOW_DAYS)

    escalations = (
        db.query(PartnerEscalation)
        .filter(PartnerEscalation.partner_id == partner.id)
        .order_by(PartnerEscalation.created_at.desc())
        .limit(50)
        .all()
    )

    complaints = (
        db.query(Complaint, Service.title)
        .join(Booking, Booking.id == Complaint.booking_id)
        .join(Service, Service.id == Booking.service_id)
        .filter(Complaint.partner_id == partner.id)
        .order_by(Complaint.created_at.desc())
        .limit(50)
        .all()
    )

    recent_strikes = sum(
        1 for escalation in escalations
        if escalation.status == "ACTIVE"
        and escalation.severity == "STRIKE"
        and escalation.created_at > since
    )

    return {
        "reliability_score": partner.reliability_score,
        "suspended": is_suspended(partner),
        "suspended_until": to_iso_utc(partner.suspended_until),
        "deactivated": is_deactivated(partner),
        "deactivation_reason": partner.deactivation_reason,
        "recent_strikes": recent_strikes,
        "strikes_to_suspend": STRIKES_TO_SUSPEND,
        "strike_window_days": STRIKE_WINDOW_DAYS,
        "suspension_days": SUSPENSION_DAYS,
        "complaints": [
            {**complaint_response(complaint), "service_title": title}
            for complaint, title in complaints
        ],
        "escalations": [escalation_response(e) for e in escalations],
    }


# ---------------------------------------------------------
# GigEzee staff
# ---------------------------------------------------------

@router.get("/admin/me")
def admin_me(
    firebase_uid: str = Depends(current_firebase_uid),
    db: Session = Depends(get_db)
):
    role = staff_role(signed_in_user(db, firebase_uid))

    return {
        "is_admin": role is not None,
        "role": role,
        "role_label": ROLE_LABELS.get(role),
        "permissions": sorted(effective_permissions(role)),
    }


@router.get("/admin/escalations")
def admin_overview(
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db)
):
    safe_sweep(db)

    CustomerUser = aliased(User)
    PartnerUser = aliased(User)

    complaints = (
        db.query(Complaint, Service.title, CustomerUser.name, PartnerUser.name)
        .join(Booking, Booking.id == Complaint.booking_id)
        .join(Service, Service.id == Booking.service_id)
        .join(CustomerUser, CustomerUser.id == Complaint.customer_id)
        .join(Partner, Partner.id == Complaint.partner_id)
        .join(PartnerUser, PartnerUser.id == Partner.user_id)
        .filter(Complaint.status.in_(("NEEDS_REVIEW", "OPEN", "RESPONDED")))
        .order_by(Complaint.created_at.asc())
        .all()
    )

    escalations = (
        db.query(PartnerEscalation, PartnerUser.name)
        .join(Partner, Partner.id == PartnerEscalation.partner_id)
        .join(PartnerUser, PartnerUser.id == Partner.user_id)
        .order_by(PartnerEscalation.created_at.desc())
        .limit(100)
        .all()
    )

    partners = (
        db.query(Partner, PartnerUser.name)
        .join(PartnerUser, PartnerUser.id == Partner.user_id)
        .order_by(PartnerUser.name.asc())
        .all()
    )

    police_documents = (
        db.query(Partner, PartnerUser.name, PartnerDocument)
        .join(PartnerUser, PartnerUser.id == Partner.user_id)
        .outerjoin(
            PartnerDocument,
            (PartnerDocument.partner_id == Partner.id)
            & (PartnerDocument.document_type == "POLICE_CERTIFICATE")
        )
        .filter(Partner.police_verification_status == "UNDER_REVIEW")
        .order_by(PartnerDocument.uploaded_at.asc())
        .all()
    )

    id_checks = (
        db.query(Partner, PartnerUser.name)
        .join(PartnerUser, PartnerUser.id == Partner.user_id)
        .filter(Partner.id_check_status == "UNDER_REVIEW")
        .order_by(PartnerUser.name.asc())
        .all()
    )

    # Names and dates of their documents, without loading the files
    id_documents = {}

    if id_checks:
        for row in db.query(
            PartnerDocument.partner_id,
            PartnerDocument.document_type,
            PartnerDocument.file_name,
            PartnerDocument.uploaded_at
        ).filter(
            PartnerDocument.partner_id.in_([partner.id for partner, _ in id_checks]),
            PartnerDocument.document_type.in_(ID_DOCUMENT_TYPES.values())
        ):
            id_documents.setdefault(row.partner_id, {})[row.document_type] = row

    return {
        "complaints": [
            {
                **complaint_response(complaint),
                "service_title": title,
                "customer_name": customer_name,
                "partner_id": complaint.partner_id,
                "partner_name": partner_name,
            }
            for complaint, title, customer_name, partner_name in complaints
        ],
        "escalations": [
            {
                **escalation_response(escalation),
                "partner_id": escalation.partner_id,
                "partner_name": name,
            }
            for escalation, name in escalations
        ],
        "partners": [
            {
                "id": partner.id,
                "name": name,
                "reliability_score": partner.reliability_score,
                "suspended": is_suspended(partner),
                "suspended_until": to_iso_utc(partner.suspended_until),
                "deactivated": is_deactivated(partner),
                "deactivated_at": to_iso_utc(partner.deactivated_at),
                "deactivation_reason": partner.deactivation_reason,
            }
            for partner, name in partners
        ],
        "police_verifications": [
            {
                "id": partner.id,
                "name": name,
                "status": partner.police_verification_status,
                "rejection_reason": partner.police_rejection_reason,
                "file_name": document.file_name if document else None,
                "uploaded_at": document.uploaded_at if document else None,
                "has_certificate": document is not None,
            }
            for partner, name, document in police_documents
        ],
        "id_verifications": [
            {
                "id": partner.id,
                "name": name,
                "status": partner.id_check_status,
                "documents": {
                    kind: (
                        {
                            "file_name": row.file_name,
                            "uploaded_at": row.uploaded_at,
                        }
                        if (row := id_documents.get(partner.id, {}).get(document_type))
                        else None
                    )
                    for kind, document_type in ID_DOCUMENT_TYPES.items()
                },
            }
            for partner, name in id_checks
        ],
    }


# What the partner is told about a decision: (title, text, email template)
CHECK_NOTICES = {
    ("id", "VERIFIED"): (
        "Your ID documents are approved",
        "Customers now see the Verified Partner tick on your profile.",
        "id_check_approved",
    ),
    ("id", "REJECTED"): (
        "Your ID documents weren't approved",
        "Reason: {reason}. Please upload them again here in Profile.",
        "id_check_rejected",
    ),
    ("police", "VERIFIED"): (
        "Your police certificate is approved",
        "You can now offer services that need police verification, such as Child Care.",
        "police_check_approved",
    ),
    ("police", "REJECTED"): (
        "Your police certificate wasn't approved",
        "Reason: {reason}. Please upload a new one here in Profile.",
        "police_check_rejected",
    ),
}


def tell_partner_about_check(db: Session, partner: Partner, kind: str, status: str, reason: str) -> None:
    """In the partner app's notifications (opening Profile), and by email
    when email is set up, so they needn't keep checking."""
    title, text, template = CHECK_NOTICES[(kind, status)]
    reason = reason.strip().rstrip(".")

    messaging.notify(
        db, db.get(User, partner.user_id), "partner", title, text.format(reason=reason),
        screen="partner", tab="profile", email=(template, {"reason": reason}),
    )


class PoliceVerificationDecision(BaseModel):
    status: Literal["VERIFIED", "REJECTED"]
    reason: Optional[str] = Field(default=None, max_length=1000)


@router.post("/admin/partners/{partner_id}/police-verification")
def decide_police_verification(
    partner_id: UUID,
    data: PoliceVerificationDecision,
    admin: User = Depends(require_permission("partners")),
    db: Session = Depends(get_db)
):
    partner = db.get(Partner, partner_id)

    if not partner:
        raise HTTPException(status_code=404, detail="Partner not found")

    document = db.query(PartnerDocument).filter(
        PartnerDocument.partner_id == partner.id,
        PartnerDocument.document_type == "POLICE_CERTIFICATE"
    ).first()

    if not document:
        raise HTTPException(status_code=409, detail="This partner has not uploaded a police certificate.")

    rejection_reason = data.reason.strip() if data.reason else ""

    if data.status == "REJECTED" and not rejection_reason:
        raise HTTPException(status_code=422, detail="A rejection reason is required.")

    partner.police_verification_status = data.status
    partner.police_rejection_reason = (
        rejection_reason if data.status == "REJECTED" else None
    )
    audit.record(
        db, admin, "partner.police_verification", "partner", partner.id,
        f"Police verification {data.status.lower()}"
        + (f": {rejection_reason}" if rejection_reason else ""),
        {"status": data.status, "reason": rejection_reason or None}
    )
    tell_partner_about_check(db, partner, "police", data.status, rejection_reason)
    db.commit()

    return {
        "id": partner.id,
        "status": partner.police_verification_status,
        "rejection_reason": partner.police_rejection_reason,
    }


@router.post("/admin/partners/{partner_id}/id-verification")
def decide_id_verification(
    partner_id: UUID,
    data: PoliceVerificationDecision,
    admin: User = Depends(require_permission("partners")),
    db: Session = Depends(get_db)
):
    """Approve the partner's Aadhaar, PAN and Voter ID (customers then see
    the Verified Partner tick), or reject them with a reason."""
    partner = db.get(Partner, partner_id)

    if not partner:
        raise HTTPException(status_code=404, detail="Partner not found")

    uploaded = db.query(PartnerDocument.id).filter(
        PartnerDocument.partner_id == partner.id,
        PartnerDocument.document_type.in_(ID_DOCUMENT_TYPES.values())
    ).count()

    if uploaded < len(ID_DOCUMENT_TYPES):
        raise HTTPException(
            status_code=409,
            detail="This partner hasn't uploaded all three ID documents yet."
        )

    rejection_reason = data.reason.strip() if data.reason else ""

    if data.status == "REJECTED" and not rejection_reason:
        raise HTTPException(status_code=422, detail="A rejection reason is required.")

    partner.id_check_status = data.status
    partner.id_rejection_reason = (
        rejection_reason if data.status == "REJECTED" else None
    )
    partner.is_verified = data.status == "VERIFIED"
    audit.record(
        db, admin, "partner.id_verification", "partner", partner.id,
        f"ID documents {data.status.lower()}"
        + (f": {rejection_reason}" if rejection_reason else ""),
        {"status": data.status, "reason": rejection_reason or None}
    )
    tell_partner_about_check(db, partner, "id", data.status, rejection_reason)
    db.commit()

    return {
        "id": partner.id,
        "status": partner.id_check_status,
        "rejection_reason": partner.id_rejection_reason,
        "is_verified": partner.is_verified,
    }


class ComplaintDecision(BaseModel):
    decision: Literal["UPHOLD", "DISMISS"]
    # Leave empty to apply the usual rule (first one is a warning)
    severity: Optional[Literal["WARNING", "STRIKE"]] = None
    note: str = Field(default="", max_length=1000)


@router.post("/admin/complaints/{complaint_id}/decide")
def decide_complaint(
    complaint_id: UUID,
    data: ComplaintDecision,
    admin: User = Depends(require_permission("trust")),
    db: Session = Depends(get_db)
):
    complaint = get_complaint(db, complaint_id)

    if complaint.status in ("RESOLVED", "UPHELD", "DISMISSED", "ESCALATED"):
        raise HTTPException(status_code=409, detail="This complaint is already closed.")

    complaint.admin_note = data.note.strip() or None
    complaint.closed_at = datetime.utcnow()

    if data.decision == "DISMISS":
        complaint.status = "DISMISSED"
    else:
        complaint.status = "UPHELD"
        penalize(
            db,
            db.get(Partner, complaint.partner_id),
            "COMPLAINT_UPHELD",
            f"Complaint upheld: {reason_label(complaint.reason)}."
            + (f" {complaint.admin_note}" if complaint.admin_note else ""),
            booking_id=complaint.booking_id,
            complaint_id=complaint.id,
            severity=data.severity
        )

    disputes.log(db, "CUSTOMER", complaint.id, complaint.booking_id, "ADMIN", "RESOLVED",
                 None, complaint.status, complaint.admin_note, actor_email=(admin.email or "").lower(),
                 actor_user_id=admin.id)
    disputes.clear_dispute(db, complaint.booking_id, f"Complaint {complaint.status.lower()} by GigEzee",
                           source="ADMIN", actor_email=(admin.email or "").lower(), actor_user_id=admin.id,
                           actor_role="ADMIN")

    audit.record(
        db, admin, "complaint.decide", "complaint", complaint.id,
        f"Complaint {complaint.status.lower()} ({reason_label(complaint.reason)})"
        + (f": {complaint.admin_note}" if complaint.admin_note else ""),
        {"decision": data.decision, "severity": data.severity,
         "booking_id": complaint.booking_id, "partner_id": complaint.partner_id}
    )
    db.commit()

    return complaint_response(complaint)


class ManualEscalation(BaseModel):
    partner_id: UUID
    booking_id: Optional[UUID] = None
    reason: str = Field(min_length=3, max_length=1000)
    severity: Optional[Literal["WARNING", "STRIKE"]] = None


@router.post("/admin/escalations")
def create_manual_escalation(
    data: ManualEscalation,
    admin: User = Depends(require_permission("trust")),
    db: Session = Depends(get_db)
):
    partner = db.get(Partner, data.partner_id)

    if not partner:
        raise HTTPException(status_code=404, detail="Partner not found")

    if data.booking_id:
        booking = db.get(Booking, data.booking_id)

        if not booking or booking.partner_id != partner.id:
            raise HTTPException(
                status_code=404,
                detail="That booking isn't one of this partner's jobs."
            )

    escalation = penalize(
        db, partner, "ADMIN", data.reason.strip(),
        booking_id=data.booking_id,
        severity=data.severity
    )

    if not escalation:
        raise HTTPException(
            status_code=409,
            detail="This job has already been escalated by GigEzee."
        )

    audit.record(
        db, admin, "partner.escalate", "partner", partner.id,
        f"{escalation.severity.title()} added: {escalation.reason}",
        {"severity": escalation.severity, "booking_id": data.booking_id}
    )
    db.commit()

    return escalation_response(escalation)


class Overturn(BaseModel):
    note: str = Field(min_length=3, max_length=1000)


@router.post("/admin/escalations/{escalation_id}/overturn")
def overturn_escalation(
    escalation_id: UUID,
    data: Overturn,
    admin: User = Depends(require_permission("trust")),
    db: Session = Depends(get_db)
):
    escalation = db.get(PartnerEscalation, escalation_id)

    if not escalation:
        raise HTTPException(status_code=404, detail="Escalation not found")

    if escalation.status != "ACTIVE":
        raise HTTPException(status_code=409, detail="Already overturned.")

    escalation.status = "OVERTURNED"
    escalation.overturned_at = datetime.utcnow()
    escalation.overturn_note = data.note.strip()

    db.flush()
    refresh_suspension(db, db.get(Partner, escalation.partner_id), new_strike=False)
    audit.record(
        db, admin, "escalation.overturn", "partner", escalation.partner_id,
        f"{escalation.severity.title()} overturned: {escalation.overturn_note}",
        {"escalation_id": escalation.id}
    )
    db.commit()

    return escalation_response(escalation)


# ---------------------------------------------------------
# Removing a partner. Unlike a suspension this has no end date and
# leaves no strike on their record; it lasts until GigEzee reactivates
# them. Jobs they already accepted can still be finished.
# ---------------------------------------------------------

class Deactivation(BaseModel):
    reason: str = Field(min_length=3, max_length=1000)


def admin_partner_response(partner: Partner) -> dict:
    return {
        "id": partner.id,
        "deactivated": is_deactivated(partner),
        "deactivated_at": to_iso_utc(partner.deactivated_at),
        "deactivation_reason": partner.deactivation_reason,
    }


@router.post("/admin/partners/{partner_id}/deactivate")
def deactivate_partner(
    partner_id: UUID,
    data: Deactivation,
    admin: User = Depends(require_permission("partners")),
    db: Session = Depends(get_db)
):
    partner = db.get(Partner, partner_id)

    if not partner:
        raise HTTPException(status_code=404, detail="Partner not found")

    if is_deactivated(partner):
        raise HTTPException(status_code=409, detail="This partner is already deactivated.")

    partner.deactivated_at = datetime.utcnow()
    partner.deactivation_reason = data.reason.strip()
    # Stop new requests reaching them straight away
    partner.is_online = False

    audit.record(
        db, admin, "partner.deactivate", "partner", partner.id,
        f"Deactivated: {partner.deactivation_reason}",
        {"reason": partner.deactivation_reason}
    )
    reason = partner.deactivation_reason.rstrip(".")
    messaging.notify(
        db, db.get(User, partner.user_id), "partner", "Your partner account is deactivated",
        f"Reason: {reason}. Customers can't book you until GigEzee reactivates your "
        "account; jobs you already accepted can still be finished.",
        screen="partner", tab="home", email=("partner_deactivated", {"reason": reason}),
    )
    db.commit()

    return admin_partner_response(partner)


@router.post("/admin/partners/{partner_id}/reactivate")
def reactivate_partner(
    partner_id: UUID,
    admin: User = Depends(require_permission("partners")),
    db: Session = Depends(get_db)
):
    partner = db.get(Partner, partner_id)

    if not partner:
        raise HTTPException(status_code=404, detail="Partner not found")

    if not is_deactivated(partner):
        raise HTTPException(status_code=409, detail="This partner is already active.")

    partner.deactivated_at = None
    partner.deactivation_reason = None

    audit.record(db, admin, "partner.reactivate", "partner", partner.id, "Reactivated")
    messaging.notify(
        db, db.get(User, partner.user_id), "partner", "Your partner account is active again",
        "Customers can book you again. Go online to get new jobs.",
        screen="partner", tab="home", email=("partner_reactivated", {}),
    )
    db.commit()

    return admin_partner_response(partner)
