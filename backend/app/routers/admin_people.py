"""
Admin dashboard: customers, partners and how they sign in.
"""

import re
from datetime import datetime
from typing import List, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, EmailStr, Field, field_validator
from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, aliased, defer

from app import audit, authz, sign_ins
from app.admin_common import (
    STEP_LABELS, is_deleted, iso, money, number, page_of, paginate, paging,
    text_search, user_brief,
)
from app.authz import ROLE_LABELS, require_admin, require_permission, staff_role
from app.database import get_db
from app.escalations import is_deactivated, is_suspended
from app.firebase_rtdb import link_partner_owner
from app.models.booking import Booking
from app.models.booking_detail import BookingDetail, BookingRecipient
from app.models.client_error import ClientError
from app.models.diagnosis import Diagnosis
from app.models.emergency import EmergencyRequest
from app.models.escalation import Complaint, PartnerEscalation
from app.models.notification import Notification
from app.models.partner import Partner
from app.models.partner_document import ID_DOCUMENT_TYPES, PartnerDocument
from app.models.partner_service import PartnerService
from app.models.payout import BookingPayout, PartnerPayoutAccount, PartnerWithdrawal
from app.models.review import Review
from app.models.service import Service
from app.models.staff import StaffMember, UserSignIn
from app.models.user import User
from app.phone_numbers import users_without_phone
from app.presence import is_present, presence_cutoff
from app.routers.partner import ALLOWED_SERVICE_RADII_KM
from app.sign_ins import (
    account_kind, firebase_accounts, main_provider, provider_label,
)
from app.working_hours import working_hours_fields


router = APIRouter(prefix="/admin", tags=["Admin dashboard"])

DOCUMENT_LABELS = {
    "AADHAAR": "Aadhaar",
    "PAN": "PAN card",
    "VOTER_ID": "Voter ID",
    "POLICE_CERTIFICATE": "Police clearance certificate",
}

DOCUMENT_KINDS = {value: key for key, value in ID_DOCUMENT_TYPES.items()}


def sign_in_fields(user: User) -> dict:
    kind = account_kind(user)
    provider = "ivr" if kind == "ivr" else user.sign_in_provider

    return {
        "email_verified": bool(user.email_verified),
        "sign_in_provider": provider,
        "sign_in_label": provider_label(provider),
        "last_sign_in_at": iso(user.last_sign_in_at),
        "kind": kind,
        # Shown wherever an account is, so staff see a suspension at once
        "account_status": getattr(user, "account_status", None) or "ACTIVE",
        "suspended_at": iso(getattr(user, "suspended_at", None)),
        "suspension_reason": getattr(user, "suspension_reason", None),
        "suspended_by": getattr(user, "suspended_by", None),
    }


def sign_in_response(row: UserSignIn) -> dict:
    return {
        "id": row.id,
        "created_at": iso(row.created_at),
        "provider": row.provider,
        "provider_label": provider_label(row.provider),
        "portal": row.portal,
        "email_verified": row.email_verified,
        "auth_time": iso(row.auth_time),
        "user_agent": row.user_agent,
    }


# =========================================================
# USERS
# =========================================================

@router.get("/users")
def list_users(
    q: Optional[str] = None,
    role: Optional[Literal["MEMBER", "PARTNER"]] = None,
    provider: Optional[str] = None,
    verified: Optional[bool] = None,
    missing_phone: bool = False,
    include_deleted: bool = False,
    sort: Literal["newest", "oldest", "name", "last_sign_in"] = "newest",
    pages: tuple = Depends(paging),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    page, page_size = pages
    query = db.query(User)

    if not include_deleted:
        query = query.filter(~User.firebase_uid.startswith("deleted:"))

    if role:
        query = query.filter(User.role == role)

    if provider == "ivr":
        query = query.filter(User.firebase_uid.startswith("phone:"))
    elif provider == "unknown":
        query = query.filter(
            User.sign_in_provider.is_(None), ~User.firebase_uid.startswith("phone:")
        )
    elif provider:
        query = query.filter(User.sign_in_provider == provider)

    if verified is not None:
        query = query.filter(User.email_verified.is_(verified))

    if missing_phone:
        query = query.filter(User.id.in_([person.id for person in users_without_phone(db)]))

    search = text_search(q, User.name, User.email, User.phone, User.firebase_uid)

    if search is not None:
        query = query.filter(search)

    order = {
        "newest": User.created_at.desc(),
        "oldest": User.created_at.asc(),
        "name": User.name.asc(),
        "last_sign_in": User.last_sign_in_at.desc().nullslast(),
    }[sort]

    rows, total = paginate(query.order_by(order), page, page_size)
    ids = [user.id for user in rows]

    stats = {}

    if ids:
        for user_id, count, spent, last in (
            db.query(
                Booking.user_id,
                func.count(Booking.id),
                func.coalesce(func.sum(case(
                    (BookingDetail.payment_status == "PAID", BookingDetail.amount_paid), else_=0
                )), 0),
                func.max(Booking.created_at),
            )
            .outerjoin(BookingDetail, BookingDetail.booking_id == Booking.id)
            .filter(Booking.user_id.in_(ids))
            .group_by(Booking.user_id)
        ):
            stats[user_id] = (count, spent, last)

    partner_ids = dict(
        db.query(Partner.user_id, Partner.id).filter(Partner.user_id.in_(ids)).all()
    ) if ids else {}

    real = ~User.firebase_uid.startswith("deleted:")

    provider_counts = dict(
        db.query(func.coalesce(User.sign_in_provider, "unknown"), func.count(User.id))
        .filter(real, ~User.firebase_uid.startswith("phone:"))
        .group_by(func.coalesce(User.sign_in_provider, "unknown"))
        .all()
    )
    provider_counts["ivr"] = db.query(func.count(User.id)).filter(
        User.firebase_uid.startswith("phone:")
    ).scalar() or 0

    role_counts = dict(
        db.query(User.role, func.count(User.id)).filter(real).group_by(User.role).all()
    )

    items = []

    for user in rows:
        count, spent, last = stats.get(user.id, (0, 0, None))
        role_name = staff_role(user)

        items.append({
            **user_brief(user),
            "firebase_uid": user.firebase_uid,
            "created_at": iso(user.created_at),
            "language": user.language,
            "notifications_enabled": user.notifications_enabled,
            **sign_in_fields(user),
            "bookings": int(count or 0),
            "spent": money(spent),
            "last_booking_at": iso(last),
            "partner_id": partner_ids.get(user.id),
            "staff_role": role_name,
            "staff_role_label": ROLE_LABELS.get(role_name),
        })

    return page_of(
        items, total, page, page_size,
        counts={
            "providers": {
                key: {"users": value, "label": provider_label(None if key == "unknown" else key)}
                for key, value in provider_counts.items()
            },
            "roles": role_counts,
        },
    )


@router.get("/users/{user_id}")
def user_detail(
    user_id: UUID,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    user = db.get(User, user_id)

    if user is None:
        raise HTTPException(status_code=404, detail="User not found")

    partner = db.query(Partner).filter(Partner.user_id == user.id).first()
    PartnerUser = aliased(User)

    sign_ins = (
        db.query(UserSignIn)
        .filter(UserSignIn.user_id == user.id)
        .order_by(UserSignIn.created_at.desc())
        .limit(25)
        .all()
    )

    firebase = firebase_accounts([user.firebase_uid])

    bookings = (
        db.query(Booking, BookingDetail, Service, PartnerUser)
        .outerjoin(BookingDetail, BookingDetail.booking_id == Booking.id)
        .join(Service, Service.id == Booking.service_id)
        .join(Partner, Partner.id == Booking.partner_id)
        .join(PartnerUser, PartnerUser.id == Partner.user_id)
        .filter(Booking.user_id == user.id)
        .order_by(Booking.created_at.desc())
        .limit(50)
        .all()
    )

    totals = db.query(
        func.count(Booking.id),
        func.sum(case((Booking.status == "COMPLETED", 1), else_=0)),
        func.sum(case((Booking.status.in_(("CANCELLED", "DECLINED", "EXPIRED")), 1), else_=0)),
        func.coalesce(func.sum(case(
            (BookingDetail.payment_status == "PAID", BookingDetail.amount_paid), else_=0
        )), 0),
        func.sum(case((and_(
            Booking.status == "COMPLETED", BookingDetail.payment_status != "PAID"
        ), 1), else_=0)),
    ).outerjoin(BookingDetail, BookingDetail.booking_id == Booking.id).filter(
        Booking.user_id == user.id
    ).one()

    reviews = (
        db.query(Review, Booking.id, Service.title, PartnerUser.name)
        .join(Booking, Booking.id == Review.booking_id)
        .join(Service, Service.id == Booking.service_id)
        .join(Partner, Partner.id == Booking.partner_id)
        .join(PartnerUser, PartnerUser.id == Partner.user_id)
        .filter(Booking.user_id == user.id)
        .order_by(Review.created_at.desc())
        .limit(20)
        .all()
    )

    complaints = (
        db.query(Complaint, Service.title)
        .join(Booking, Booking.id == Complaint.booking_id)
        .join(Service, Service.id == Booking.service_id)
        .filter(Complaint.customer_id == user.id)
        .order_by(Complaint.created_at.desc())
        .limit(20)
        .all()
    )

    notifications = (
        db.query(Notification)
        .filter(Notification.user_id == user.id)
        .order_by(Notification.created_at.desc())
        .limit(20)
        .all()
    )

    notification_counts = db.query(
        func.count(Notification.id),
        func.sum(case((Notification.unread.is_(True), 1), else_=0)),
    ).filter(Notification.user_id == user.id).one()

    emergencies = (
        db.query(EmergencyRequest)
        .filter(EmergencyRequest.user_id == user.id)
        .order_by(EmergencyRequest.created_at.desc())
        .limit(20)
        .all()
    )

    diagnoses = (
        db.query(Diagnosis)
        .options(defer(Diagnosis.photo), defer(Diagnosis.result))
        .filter(Diagnosis.created_by == user.firebase_uid)
        .order_by(Diagnosis.created_at.desc())
        .limit(10)
        .all()
    )

    # People they booked for: family, guests, children
    recipients = (
        db.query(
            BookingRecipient.relation, BookingRecipient.name,
            func.count(BookingRecipient.booking_id), func.max(BookingRecipient.created_at),
        )
        .join(Booking, Booking.id == BookingRecipient.booking_id)
        .filter(Booking.user_id == user.id)
        .group_by(BookingRecipient.relation, BookingRecipient.name)
        .order_by(func.max(BookingRecipient.created_at).desc())
        .limit(20)
        .all()
    )

    errors = (
        db.query(ClientError)
        .filter(ClientError.user_id == user.id)
        .order_by(ClientError.last_seen.desc())
        .limit(10)
        .all()
    )

    role_name = staff_role(user)

    return {
        "user": {
            **user_brief(user),
            "firebase_uid": user.firebase_uid,
            "language": user.language,
            "notifications_enabled": user.notifications_enabled,
            "created_at": iso(user.created_at),
            "updated_at": iso(user.updated_at),
            **sign_in_fields(user),
        },
        "staff_role": role_name,
        "staff_role_label": ROLE_LABELS.get(role_name),
        "partner_id": partner.id if partner else None,
        "sign_ins": [sign_in_response(row) for row in sign_ins],
        "firebase": {
            "available": firebase["available"],
            "reason": firebase["reason"],
            "account": firebase["accounts"].get(user.firebase_uid),
        },
        "totals": {
            "bookings": int(totals[0] or 0),
            "completed": int(totals[1] or 0),
            "cancelled": int(totals[2] or 0),
            "spent": money(totals[3]),
            "unpaid_bills": int(totals[4] or 0),
        },
        "bookings": [
            {
                "id": booking.id,
                "service": service.title,
                "partner_name": partner_user.name,
                "status": booking.status,
                "step": detail.current_step if detail else None,
                "step_label": STEP_LABELS.get(detail.current_step) if detail else None,
                "booking_time": iso(booking.booking_time),
                "created_at": iso(booking.created_at),
                "total_amount": money(booking.total_amount),
                "payment_status": detail.payment_status if detail else "PENDING",
                "payment_method": (detail.payment_method if detail else None) or "ONLINE",
                "amount_paid": money(detail.amount_paid if detail else 0),
                "source": (detail.source if detail else None) or "APP",
            }
            for booking, detail, service, partner_user in bookings
        ],
        "reviews": [
            {
                "id": review.id, "booking_id": booking_id, "service": title,
                "partner_name": partner_name, "rating": review.rating,
                "feedback": review.feedback, "created_at": iso(review.created_at),
            }
            for review, booking_id, title, partner_name in reviews
        ],
        "complaints": [
            {
                "id": complaint.id, "booking_id": complaint.booking_id, "service": title,
                "reason": complaint.reason, "status": complaint.status,
                "description": complaint.description, "created_at": iso(complaint.created_at),
            }
            for complaint, title in complaints
        ],
        "notifications": {
            "total": int(notification_counts[0] or 0),
            "unread": int(notification_counts[1] or 0),
            "latest": [
                {
                    "id": row.id, "target": row.target, "title": row.title,
                    "description": row.description, "unread": row.unread,
                    "created_at": iso(row.created_at),
                }
                for row in notifications
            ],
        },
        "emergencies": [
            {
                "id": row.id, "service_type": row.service_type, "status": row.status,
                "priority": row.priority, "created_at": iso(row.created_at),
            }
            for row in emergencies
        ],
        "diagnoses": [
            {
                "id": row.id, "service_title": row.service_title, "urgency": row.urgency,
                "has_safety_warning": row.has_safety_warning,
                "booked": bool(row.firebase_order_id),
                "created_at": iso(row.created_at),
                "photo_path": f"/diagnosis/{row.id}/photo",
            }
            for row in diagnoses
        ],
        "booked_for": [
            {"relation": relation, "name": name, "bookings": count, "last_at": iso(last)}
            for relation, name, count, last in recipients
        ],
        "client_errors": [
            {
                "id": row.id, "message": row.message, "screen": row.screen,
                "times_seen": row.times_seen, "last_seen": iso(row.last_seen),
            }
            for row in errors
        ],
    }


@router.get("/sign-ins")
def list_sign_ins(
    provider: Optional[str] = None,
    portal: Optional[Literal["member", "partner", "admin"]] = None,
    q: Optional[str] = None,
    pages: tuple = Depends(paging),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Every recorded sign-in, newest first: who, how, on which app."""
    page, page_size = pages
    query = db.query(UserSignIn, User).join(User, User.id == UserSignIn.user_id)

    if provider:
        query = query.filter(UserSignIn.provider == provider)

    if portal:
        query = query.filter(UserSignIn.portal == portal)

    search = text_search(q, User.name, User.email)

    if search is not None:
        query = query.filter(search)

    rows, total = paginate(query.order_by(UserSignIn.created_at.desc()), page, page_size)

    by_provider = dict(
        db.query(func.coalesce(UserSignIn.provider, "unknown"), func.count(UserSignIn.id))
        .group_by(func.coalesce(UserSignIn.provider, "unknown")).all()
    )
    by_portal = dict(
        db.query(func.coalesce(UserSignIn.portal, "unknown"), func.count(UserSignIn.id))
        .group_by(func.coalesce(UserSignIn.portal, "unknown")).all()
    )

    return page_of(
        [{**sign_in_response(row), "user": user_brief(user)} for row, user in rows],
        total, page, page_size,
        counts={
            "providers": {
                key: {"sign_ins": value, "label": provider_label(None if key == "unknown" else key)}
                for key, value in by_provider.items()
            },
            "portals": by_portal,
        },
    )


@router.post("/users/sign-in-methods/refresh")
def refresh_sign_in_methods(
    admin: User = Depends(require_permission("accounts")),
    db: Session = Depends(get_db),
):
    """
    Fill in how older accounts sign in, from Firebase's own records.
    Accounts made before GigEzee recorded sign-ins have no method yet.
    """
    users = (
        db.query(User)
        .filter(
            ~User.firebase_uid.startswith("deleted:"),
            ~User.firebase_uid.startswith("phone:"),
        )
        .order_by(User.created_at.desc())
        .limit(2000)
        .all()
    )

    checked = updated = 0

    for start in range(0, len(users), 100):
        chunk = users[start:start + 100]
        result = firebase_accounts([user.firebase_uid for user in chunk])

        if not result["available"]:
            raise HTTPException(status_code=503, detail=result["reason"])

        for user in chunk:
            record = result["accounts"].get(user.firebase_uid)

            if record is None:
                continue

            checked += 1
            before = (user.sign_in_provider, user.email_verified, user.last_sign_in_at)

            user.sign_in_provider = main_provider(record["providers"]) or user.sign_in_provider
            user.email_verified = bool(record["email_verified"])

            last = record.get("last_sign_in_at")

            if last:
                last_at = datetime.fromisoformat(last.rstrip("Z"))

                if user.last_sign_in_at is None or last_at > user.last_sign_in_at:
                    user.last_sign_in_at = last_at

            if (user.sign_in_provider, user.email_verified, user.last_sign_in_at) != before:
                updated += 1

    audit.record(
        db, admin, "accounts.refresh_sign_in_methods", "users", None,
        f"Refreshed sign-in methods from Firebase: {checked} checked, {updated} updated",
        {"checked": checked, "updated": updated, "accounts": len(users)},
    )
    db.commit()

    return {"accounts": len(users), "checked": checked, "updated": updated,
            "not_in_firebase": len(users) - checked}


# =========================================================
# PARTNERS
# =========================================================

def partner_status(partner: Partner) -> str:
    if is_deactivated(partner):
        return "DEACTIVATED"

    if is_suspended(partner):
        return "SUSPENDED"

    return "ACTIVE"


@router.get("/partners")
def list_partners(
    q: Optional[str] = None,
    verification: Optional[str] = None,
    police: Optional[str] = None,
    status: Optional[Literal["active", "suspended", "deactivated", "online"]] = None,
    service_id: Optional[UUID] = None,
    sort: Literal["newest", "name", "rating", "reliability"] = "newest",
    pages: tuple = Depends(paging),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    page, page_size = pages
    now = datetime.utcnow()
    query = db.query(Partner, User).join(User, User.id == Partner.user_id)

    if verification:
        query = query.filter(Partner.id_check_status == verification)

    if police:
        query = query.filter(Partner.police_verification_status == police)

    if status == "deactivated":
        query = query.filter(Partner.deactivated_at.isnot(None))
    elif status == "suspended":
        query = query.filter(Partner.deactivated_at.is_(None), Partner.suspended_until > now)
    elif status == "active":
        query = query.filter(
            Partner.deactivated_at.is_(None),
            or_(Partner.suspended_until.is_(None), Partner.suspended_until <= now),
        )
    elif status == "online":
        query = query.filter(Partner.is_online.is_(True), Partner.last_seen_at > presence_cutoff())

    if service_id:
        query = query.filter(Partner.id.in_(
            select(PartnerService.partner_id).where(
                PartnerService.service_id == service_id, PartnerService.is_active.is_(True)
            )
        ))

    search = text_search(q, User.name, User.email, User.phone, Partner.vehicle_number)

    if search is not None:
        query = query.filter(search)

    order = {
        "newest": User.created_at.desc(),
        "name": User.name.asc(),
        "rating": Partner.rating.desc(),
        "reliability": Partner.reliability_score.asc(),
    }[sort]

    rows, total = paginate(query.order_by(order), page, page_size)
    ids = [partner.id for partner, _ in rows]

    jobs = {}
    skills = {}
    accounts = {}

    if ids:
        for partner_id, count, completed, earned in (
            db.query(
                Booking.partner_id,
                func.count(Booking.id),
                func.sum(case((Booking.status == "COMPLETED", 1), else_=0)),
                func.coalesce(func.sum(case(
                    (BookingDetail.payment_status == "PAID", BookingDetail.partner_payout), else_=0
                )), 0),
            )
            .outerjoin(BookingDetail, BookingDetail.booking_id == Booking.id)
            .filter(Booking.partner_id.in_(ids))
            .group_by(Booking.partner_id)
        ):
            jobs[partner_id] = (count, completed, earned)

        for partner_id, title in (
            db.query(PartnerService.partner_id, Service.title)
            .join(Service, Service.id == PartnerService.service_id)
            .filter(PartnerService.partner_id.in_(ids), PartnerService.is_active.is_(True))
        ):
            skills.setdefault(partner_id, []).append(title)

        accounts = dict(
            db.query(PartnerPayoutAccount.partner_id, PartnerPayoutAccount.status)
            .filter(PartnerPayoutAccount.partner_id.in_(ids)).all()
        )

    cutoff = presence_cutoff()
    counts_row = db.query(
        func.count(Partner.id),
        func.sum(case((Partner.id_check_status == "UNDER_REVIEW", 1), else_=0)),
        func.sum(case((Partner.police_verification_status == "UNDER_REVIEW", 1), else_=0)),
        func.sum(case((and_(Partner.is_online.is_(True), Partner.last_seen_at > cutoff), 1), else_=0)),
        func.sum(case((Partner.deactivated_at.isnot(None), 1), else_=0)),
        func.sum(case((and_(Partner.deactivated_at.is_(None), Partner.suspended_until > now), 1), else_=0)),
        func.sum(case((Partner.is_verified.is_(True), 1), else_=0)),
    ).one()

    items = []

    for partner, user in rows:
        count, completed, earned = jobs.get(partner.id, (0, 0, 0))

        items.append({
            "id": partner.id,
            "user_id": user.id,
            "name": user.name,
            "email": user.email,
            "phone": user.phone,
            "avatar": user.avatar,
            "joined_at": iso(user.created_at),
            **sign_in_fields(user),
            "rating": round(number(partner.rating), 2),
            "reviews_count": int(partner.reviews_count or 0),
            "completion_rate": number(partner.completion_rate),
            "reliability_score": number(partner.reliability_score),
            "is_online": bool(partner.is_online),
            "present": is_present(partner),
            "last_seen_at": iso(partner.last_seen_at),
            "is_verified": bool(partner.is_verified),
            "id_check_status": partner.id_check_status,
            "police_verification_status": partner.police_verification_status,
            "status": partner_status(partner),
            "suspended_until": iso(partner.suspended_until),
            "deactivation_reason": partner.deactivation_reason,
            "service_radius_km": partner.service_radius_km,
            "has_location": partner.latitude is not None and partner.longitude is not None,
            "experience_years": partner.experience_years,
            "jobs": int(count or 0),
            "completed_jobs": int(completed or 0),
            "earnings": money(earned),
            "skills": sorted(skills.get(partner.id, [])),
            "payout_account_status": accounts.get(partner.id, "NOT_SET"),
        })

    return page_of(
        items, total, page, page_size,
        counts={
            "total": int(counts_row[0] or 0),
            "id_checks_waiting": int(counts_row[1] or 0),
            "police_checks_waiting": int(counts_row[2] or 0),
            "online": int(counts_row[3] or 0),
            "deactivated": int(counts_row[4] or 0),
            "suspended": int(counts_row[5] or 0),
            "verified": int(counts_row[6] or 0),
        },
    )


class NewPartnerService(BaseModel):
    service_id: UUID
    # Their own price; none means the catalog price
    price_override: Optional[float] = Field(default=None, gt=0, le=100000)


class NewPartner(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    email: EmailStr
    phone: str = Field(max_length=20)
    experience_years: int = Field(default=0, ge=0, le=60)
    service_radius_km: int = 5
    services: List[NewPartnerService] = Field(default_factory=list, max_length=50)

    @field_validator("name")
    @classmethod
    def check_name(cls, value):
        value = " ".join(value.split())
        if len(value) < 2:
            raise ValueError("Enter the partner's full name")
        return value

    @field_validator("phone")
    @classmethod
    def check_phone(cls, value):
        digits = re.sub(r"\D", "", value)[-10:]
        if not re.fullmatch(r"[6-9]\d{9}", digits):
            raise ValueError("Enter a valid 10-digit mobile number")
        return digits

    @field_validator("service_radius_km")
    @classmethod
    def check_radius(cls, value):
        if value not in ALLOWED_SERVICE_RADII_KM:
            raise ValueError(
                "Travel distance must be one of "
                + ", ".join(f"{km} km" for km in ALLOWED_SERVICE_RADII_KM)
            )
        return value

    @field_validator("services")
    @classmethod
    def check_services(cls, value):
        ids = [item.service_id for item in value]
        if len(ids) != len(set(ids)):
            raise ValueError("Each service can only be added once")
        return value


@router.post("/partners", status_code=201)
def add_partner(
    data: NewPartner,
    staff: User = Depends(require_permission("partners")),
    db: Session = Depends(get_db),
):
    """
    Signs up a partner for them, e.g. someone recruited in person. Makes
    their Firebase login here rather than waiting for them to sign up: an
    account that only existed by email would go to whoever first signed up
    with that (unverified) address. They choose a password from the reset
    email the portal sends, then log in to the partner app as usual.
    Documents are uploaded next, through the partner's own upload routes.
    """
    email = data.email.strip().lower()

    if db.query(User.id).filter(func.lower(User.email) == email).first():
        raise HTTPException(
            status_code=409,
            detail="An account already uses this email. Find it under Customers or Partners instead.",
        )

    if email in authz.ADMIN_EMAILS or getattr(db.get(StaffMember, email), "active", False):
        raise HTTPException(
            status_code=409,
            detail="This email belongs to a GigEzee staff member. A partner needs their own email.",
        )

    wanted = [item.service_id for item in data.services]
    services = (
        {service.id: service for service in db.query(Service).filter(Service.id.in_(wanted))}
        if wanted else {}
    )

    for service_id in wanted:
        service = services.get(service_id)

        if service is None:
            raise HTTPException(
                status_code=404,
                detail="One of the chosen services no longer exists. Reload the page and try again.",
            )

        if not service.is_active:
            raise HTTPException(
                status_code=409,
                detail=f"{service.title} is switched off in the catalog.",
            )

        # Same rule as the partner adding it themselves: a new partner
        # has no approved police certificate yet
        if service.requires_police_verification:
            raise HTTPException(
                status_code=409,
                detail=(
                    f"{service.title} is only for police-verified partners. Add it "
                    "once their police certificate is approved."
                ),
            )

    try:
        uid = sign_ins.create_password_login(email, data.name)
    except sign_ins.LoginNotCreated as error:
        raise HTTPException(status_code=error.status_code, detail=str(error))

    try:
        user = User(
            firebase_uid=uid,
            name=data.name,
            email=email,
            phone=data.phone,
            role="PARTNER",
            email_verified=False,
            sign_in_provider="password",
        )
        db.add(user)
        db.flush()

        partner = Partner(
            user_id=user.id,
            experience_years=data.experience_years,
            hourly_rate=0.0,
            is_online=False,
            is_verified=False,
            service_radius_km=data.service_radius_km,
        )
        db.add(partner)
        db.flush()

        for item in data.services:
            db.add(PartnerService(
                partner_id=partner.id,
                service_id=item.service_id,
                experience_years=data.experience_years,
                price_override=item.price_override,
                is_active=True,
            ))

        titles = [services[item.service_id].title for item in data.services]

        audit.record(
            db, staff, "partner.create", "partner", partner.id,
            f"Added partner {data.name} ({email})",
            {
                "email": email,
                "phone": data.phone,
                "experience_years": data.experience_years,
                "service_radius_km": data.service_radius_km,
                "services": titles,
            },
        )
        db.commit()
    except Exception as error:
        db.rollback()
        # Don't leave a login behind that no account uses
        sign_ins.delete_login(uid)

        if isinstance(error, IntegrityError):
            raise HTTPException(status_code=409, detail="An account already uses this email.")

        raise

    # Lets the database rules know this login owns the partner id
    link_partner_owner(partner.id, uid)

    return {
        "id": partner.id,
        "user_id": user.id,
        "name": user.name,
        "email": user.email,
        "phone": user.phone,
        "services": titles,
    }


@router.get("/partners/{partner_id}")
def partner_detail(
    partner_id: UUID,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    partner = db.query(Partner).filter(
        or_(Partner.id == partner_id, Partner.user_id == partner_id)
    ).first()

    if partner is None:
        raise HTTPException(status_code=404, detail="Partner not found")

    user = db.get(User, partner.user_id)
    Customer = aliased(User)

    documents = (
        db.query(
            PartnerDocument.document_type, PartnerDocument.file_name,
            PartnerDocument.content_type, PartnerDocument.uploaded_at,
            func.length(PartnerDocument.data),
        )
        .filter(PartnerDocument.partner_id == partner.id)
        .all()
    )

    skills = (
        db.query(PartnerService, Service)
        .join(Service, Service.id == PartnerService.service_id)
        .filter(PartnerService.partner_id == partner.id)
        .order_by(Service.sort_order, Service.title)
        .all()
    )

    account = db.get(PartnerPayoutAccount, partner.id)

    earnings = db.query(
        func.count(BookingDetail.booking_id),
        func.coalesce(func.sum(BookingDetail.amount_paid), 0),
        func.coalesce(func.sum(BookingDetail.partner_payout), 0),
        func.coalesce(func.sum(BookingDetail.commission_amount), 0),
        func.sum(case((BookingDetail.payment_method == "CASH", 1), else_=0)),
    ).join(Booking, Booking.id == BookingDetail.booking_id).filter(
        Booking.partner_id == partner.id, BookingDetail.payment_status == "PAID"
    ).one()

    payout_states = dict(
        db.query(BookingPayout.status, func.coalesce(func.sum(BookingDetail.partner_payout), 0))
        .join(Booking, Booking.id == BookingPayout.booking_id)
        .join(BookingDetail, BookingDetail.booking_id == BookingPayout.booking_id)
        .filter(Booking.partner_id == partner.id)
        .group_by(BookingPayout.status)
        .all()
    )

    withdrawals = (
        db.query(PartnerWithdrawal)
        .filter(PartnerWithdrawal.partner_id == partner.id)
        .order_by(PartnerWithdrawal.requested_at.desc())
        .limit(20)
        .all()
    )

    jobs = (
        db.query(Booking, BookingDetail, Service, Customer, BookingPayout)
        .outerjoin(BookingDetail, BookingDetail.booking_id == Booking.id)
        .join(Service, Service.id == Booking.service_id)
        .join(Customer, Customer.id == Booking.user_id)
        .outerjoin(BookingPayout, BookingPayout.booking_id == Booking.id)
        .filter(Booking.partner_id == partner.id)
        .order_by(Booking.created_at.desc())
        .limit(50)
        .all()
    )

    job_counts = dict(
        db.query(Booking.status, func.count(Booking.id))
        .filter(Booking.partner_id == partner.id).group_by(Booking.status).all()
    )

    reviews = (
        db.query(Review, Service.title, Customer.name)
        .join(Booking, Booking.id == Review.booking_id)
        .join(Service, Service.id == Booking.service_id)
        .join(Customer, Customer.id == Booking.user_id)
        .filter(Booking.partner_id == partner.id)
        .order_by(Review.created_at.desc())
        .limit(20)
        .all()
    )

    complaints = (
        db.query(Complaint, Service.title, Customer.name)
        .join(Booking, Booking.id == Complaint.booking_id)
        .join(Service, Service.id == Booking.service_id)
        .join(Customer, Customer.id == Complaint.customer_id)
        .filter(Complaint.partner_id == partner.id)
        .order_by(Complaint.created_at.desc())
        .limit(20)
        .all()
    )

    escalations = (
        db.query(PartnerEscalation)
        .filter(PartnerEscalation.partner_id == partner.id)
        .order_by(PartnerEscalation.created_at.desc())
        .limit(20)
        .all()
    )

    sign_ins = (
        db.query(UserSignIn)
        .filter(UserSignIn.user_id == user.id)
        .order_by(UserSignIn.created_at.desc())
        .limit(10)
        .all()
    ) if user else []

    uploaded = {row[0] for row in documents}

    return {
        "partner": {
            "id": partner.id,
            "user_id": partner.user_id,
            "status": partner_status(partner),
            "is_online": bool(partner.is_online),
            "present": is_present(partner),
            "last_seen_at": iso(partner.last_seen_at),
            "is_verified": bool(partner.is_verified),
            "id_check_status": partner.id_check_status,
            "id_rejection_reason": partner.id_rejection_reason,
            "police_verification_status": partner.police_verification_status,
            "police_rejection_reason": partner.police_rejection_reason,
            "suspended_until": iso(partner.suspended_until),
            "deactivated_at": iso(partner.deactivated_at),
            "deactivation_reason": partner.deactivation_reason,
            "experience_years": partner.experience_years,
            "hourly_rate": money(partner.hourly_rate),
            "vehicle": partner.vehicle,
            "vehicle_number": partner.vehicle_number,
            "service_radius_km": partner.service_radius_km,
            "latitude": partner.latitude,
            "longitude": partner.longitude,
            "rating": round(number(partner.rating), 2),
            "reviews_count": int(partner.reviews_count or 0),
            "completion_rate": number(partner.completion_rate),
            "reliability_score": number(partner.reliability_score),
            **working_hours_fields(partner),
        },
        "user": {
            **(user_brief(user) or {}),
            "firebase_uid": user.firebase_uid if user else None,
            "created_at": iso(user.created_at) if user else None,
            "language": user.language if user else None,
            **(sign_in_fields(user) if user else {}),
        },
        "sign_ins": [sign_in_response(row) for row in sign_ins],
        "documents": [
            {
                "document_type": document_type,
                "label": DOCUMENT_LABELS.get(document_type, document_type),
                "kind": DOCUMENT_KINDS.get(document_type),
                "file_name": file_name,
                "content_type": content_type,
                "uploaded_at": iso(uploaded_at),
                "size_bytes": int(size or 0),
                "path": (
                    f"/partners/{partner.id}/police-certificate"
                    if document_type == "POLICE_CERTIFICATE"
                    else f"/partners/{partner.id}/id-documents/{DOCUMENT_KINDS.get(document_type)}/file"
                ),
            }
            for document_type, file_name, content_type, uploaded_at, size in documents
        ],
        "missing_documents": [
            DOCUMENT_LABELS[document_type]
            for document_type in ID_DOCUMENT_TYPES.values()
            if document_type not in uploaded
        ],
        "skills": [
            {
                "id": link.id,
                "service_id": service.id,
                "service": service.title,
                "base_price": money(service.price),
                "price": money(link.price_override if link.price_override is not None else service.price),
                "price_override": link.price_override,
                "experience_years": link.experience_years,
                "active": bool(link.is_active),
                "requires_police_verification": bool(service.requires_police_verification),
            }
            for link, service in skills
        ],
        "payout_account": {
            "status": account.status if account else "NOT_SET",
            "note": account.note if account else None,
            "bank_last4": account.bank_last4 if account else None,
            "ifsc": account.ifsc if account else None,
            "beneficiary_name": account.beneficiary_name if account else None,
            "razorpay_account_id": account.razorpay_account_id if account else None,
        },
        "earnings": {
            "paid_jobs": int(earnings[0] or 0),
            "customers_paid": money(earnings[1]),
            "partner_share": money(earnings[2]),
            "commission": money(earnings[3]),
            "cash_jobs": int(earnings[4] or 0),
            "by_payout_status": {status: money(amount) for status, amount in payout_states.items()},
        },
        "withdrawals": [
            {
                "id": row.id, "amount": money(row.amount), "method": row.method,
                "status": row.status, "upi_id": row.upi_id,
                "account_last4": row.account_last4, "ifsc": row.ifsc, "utr": row.utr,
                "rejection_reason": row.rejection_reason,
                "requested_at": iso(row.requested_at), "decided_at": iso(row.decided_at),
            }
            for row in withdrawals
        ],
        "job_counts": job_counts,
        "jobs": [
            {
                "id": booking.id,
                "service": service.title,
                "customer_name": customer.name,
                "customer_id": customer.id,
                "status": booking.status,
                "booking_time": iso(booking.booking_time),
                "total_amount": money(booking.total_amount),
                "payment_status": detail.payment_status if detail else "PENDING",
                "partner_share": money(detail.partner_payout) if detail and detail.partner_payout is not None else None,
                "payout_status": payout.status if payout else None,
            }
            for booking, detail, service, customer, payout in jobs
        ],
        "reviews": [
            {
                "id": review.id, "booking_id": review.booking_id, "service": title,
                "customer_name": customer_name, "rating": review.rating,
                "feedback": review.feedback, "created_at": iso(review.created_at),
            }
            for review, title, customer_name in reviews
        ],
        "complaints": [
            {
                "id": complaint.id, "booking_id": complaint.booking_id, "service": title,
                "customer_name": customer_name, "reason": complaint.reason,
                "status": complaint.status, "description": complaint.description,
                "partner_response": complaint.partner_response,
                "created_at": iso(complaint.created_at), "respond_by": iso(complaint.respond_by),
            }
            for complaint, title, customer_name in complaints
        ],
        "escalations": [
            {
                "id": row.id, "booking_id": row.booking_id, "source": row.source,
                "severity": row.severity, "reason": row.reason, "status": row.status,
                "created_at": iso(row.created_at), "overturn_note": row.overturn_note,
            }
            for row in escalations
        ],
    }
