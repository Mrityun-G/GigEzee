"""
Admin dashboard: services, bookings (with everything linked to them),
emergencies, locations and notifications.
"""

import re
from collections import Counter
from datetime import datetime, timedelta
from typing import Literal, Optional
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import and_, case, func, or_
from sqlalchemy.orm import Session, aliased, defer

from app import audit, messaging
from app.admin_common import (
    STEP_LABELS, as_uuid, iso, money, number, page_of, paginate, paging, parse_day,
    partner_brief, pincode_of, text_search, user_brief,
)
from app.authz import require_admin, require_permission
from app.database import get_db
from app.escalations import can_take_bookings
from app.models.booking import Booking
from app.models.booking_detail import BookingDetail, BookingExtraCharge, BookingRecipient
from app.models.diagnosis import Diagnosis
from app.models.emergency import EmergencyRequest
from app.models.escalation import Complaint, PartnerEscalation
from app.models.notification import Notification
from app.models.partner import Partner
from app.models.partner_service import PartnerService
from app.models.payout import BookingPayout, PartnerWithdrawal
from app.models.photo import Photo
from app.models.review import Review
from app.models.service import Service
from app.models.user import User
from app.phone_numbers import users_without_phone
from app.presence import is_present, presence_cutoff
from app.routers.payment import calculate_split
from app.routers.service import haversine_km
from app.tax import booking_tax


router = APIRouter(prefix="/admin", tags=["Admin dashboard"])


# =========================================================
# SERVICES
# =========================================================

@router.get("/services")
def list_services(
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    services = db.query(Service).order_by(Service.sort_order, Service.title).all()
    cutoff = presence_cutoff()

    partners = {
        service_id: (count, low, high)
        for service_id, count, low, high in (
            db.query(
                PartnerService.service_id,
                func.count(PartnerService.id),
                func.min(PartnerService.price_override),
                func.max(PartnerService.price_override),
            )
            .filter(PartnerService.is_active.is_(True))
            .group_by(PartnerService.service_id)
        )
    }

    online = dict(
        db.query(PartnerService.service_id, func.count(PartnerService.id))
        .join(Partner, Partner.id == PartnerService.partner_id)
        .filter(
            PartnerService.is_active.is_(True),
            Partner.is_online.is_(True),
            Partner.last_seen_at > cutoff,
            Partner.deactivated_at.is_(None),
        )
        .group_by(PartnerService.service_id)
        .all()
    )

    bookings = {
        service_id: (count, completed, collected)
        for service_id, count, completed, collected in (
            db.query(
                Booking.service_id,
                func.count(Booking.id),
                func.sum(case((Booking.status == "COMPLETED", 1), else_=0)),
                func.coalesce(func.sum(case(
                    (BookingDetail.payment_status == "PAID", BookingDetail.amount_paid), else_=0
                )), 0),
            )
            .outerjoin(BookingDetail, BookingDetail.booking_id == Booking.id)
            .group_by(Booking.service_id)
        )
    }

    ratings = {
        service_id: (average, count)
        for service_id, average, count in (
            db.query(Booking.service_id, func.avg(Review.rating), func.count(Review.id))
            .join(Review, Review.booking_id == Booking.id)
            .group_by(Booking.service_id)
        )
    }

    items = []

    for service in services:
        partner_count, low, high = partners.get(service.id, (0, None, None))
        count, completed, collected = bookings.get(service.id, (0, 0, 0))
        average, reviews = ratings.get(service.id, (None, 0))

        items.append({
            "id": service.id,
            "title": service.title,
            "description": service.description,
            "category": service.category,
            "price": money(service.price),
            "duration_minutes": service.duration_minutes,
            "tag": service.tag,
            "icon": service.icon,
            "bg_color": service.bg_color,
            "icon_color": service.icon_color,
            "sort_order": service.sort_order,
            "is_active": bool(service.is_active),
            "requires_police_verification": bool(service.requires_police_verification),
            "partners": int(partner_count or 0),
            "partners_online": int(online.get(service.id, 0)),
            "partner_price_low": money(low) if low is not None else None,
            "partner_price_high": money(high) if high is not None else None,
            "bookings": int(count or 0),
            "completed": int(completed or 0),
            "collected": money(collected),
            "average_rating": round(number(average), 2) if average is not None else None,
            "reviews": int(reviews or 0),
        })

    return {"items": items}


# =========================================================
# BOOKINGS
# =========================================================

def booking_query(db: Session):
    Customer = aliased(User)
    PartnerUser = aliased(User)

    query = (
        db.query(Booking, BookingDetail, Service, Customer, PartnerUser)
        .outerjoin(BookingDetail, BookingDetail.booking_id == Booking.id)
        .join(Service, Service.id == Booking.service_id)
        .join(Customer, Customer.id == Booking.user_id)
        .join(Partner, Partner.id == Booking.partner_id)
        .join(PartnerUser, PartnerUser.id == Partner.user_id)
    )

    return query, Customer, PartnerUser


def booking_row(booking, detail, service, customer, partner_user) -> dict:
    return {
        "id": booking.id,
        "firebase_order_id": detail.firebase_order_id if detail else None,
        "service": service.title,
        "service_id": service.id,
        "customer": user_brief(customer),
        "partner": {
            "id": booking.partner_id,
            "user_id": partner_user.id,
            "name": partner_user.name,
            "avatar": partner_user.avatar,
            "phone": partner_user.phone,
        },
        "status": booking.status,
        "step": detail.current_step if detail else None,
        "step_label": STEP_LABELS.get(detail.current_step) if detail else None,
        "booking_time": iso(booking.booking_time),
        "created_at": iso(booking.created_at),
        "address": booking.address,
        "total_amount": money(booking.total_amount),
        "extra_amount": money(detail.extra_amount) if detail else 0.0,
        "payment_status": detail.payment_status if detail else "PENDING",
        "payment_method": (detail.payment_method if detail else None) or "ONLINE",
        "amount_paid": money(detail.amount_paid) if detail else 0.0,
        "paid_at": iso(detail.paid_at) if detail else None,
        "source": (detail.source if detail else None) or "APP",
        "lifecycle_status": detail.lifecycle_status if detail else None,
        "verification_mode": (detail.verification_mode if detail else None) or "APP",
    }


@router.get("/bookings")
def list_bookings(
    q: Optional[str] = None,
    status: Optional[str] = None,
    payment_status: Optional[str] = None,
    payment_method: Optional[Literal["ONLINE", "CASH"]] = None,
    source: Optional[Literal["APP", "PHONE"]] = None,
    service_id: Optional[UUID] = None,
    partner_id: Optional[UUID] = None,
    user_id: Optional[UUID] = None,
    lifecycle: Optional[str] = None,
    date_from: Optional[str] = Query(None, alias="from"),
    date_to: Optional[str] = Query(None, alias="to"),
    pages: tuple = Depends(paging),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    page, page_size = pages
    query, Customer, PartnerUser = booking_query(db)

    if status:
        query = query.filter(Booking.status == status)

    if lifecycle:
        query = query.filter(BookingDetail.lifecycle_status == lifecycle.upper())

    if payment_status == "PAID":
        query = query.filter(BookingDetail.payment_status == "PAID")
    elif payment_status == "UNPAID":
        query = query.filter(Booking.status == "COMPLETED", BookingDetail.payment_status != "PAID")
    elif payment_status:
        query = query.filter(BookingDetail.payment_status == payment_status)

    if payment_method == "CASH":
        query = query.filter(BookingDetail.payment_method == "CASH")
    elif payment_method == "ONLINE":
        query = query.filter(
            (BookingDetail.payment_method.is_(None)) | (BookingDetail.payment_method != "CASH")
        )

    if source == "PHONE":
        query = query.filter(BookingDetail.source == "PHONE")
    elif source == "APP":
        query = query.filter(
            (BookingDetail.source.is_(None)) | (BookingDetail.source != "PHONE")
        )

    if service_id:
        query = query.filter(Booking.service_id == service_id)

    if partner_id:
        query = query.filter(Booking.partner_id == partner_id)

    if user_id:
        query = query.filter(Booking.user_id == user_id)

    since = parse_day(date_from)
    until = parse_day(date_to, end=True)

    if since:
        query = query.filter(Booking.created_at >= since)

    if until:
        query = query.filter(Booking.created_at < until)

    search = text_search(
        q, Customer.name, Customer.email, Customer.phone, PartnerUser.name,
        Service.title, Booking.address, BookingDetail.firebase_order_id,
        BookingDetail.razorpay_payment_id,
    )

    # A pasted booking id finds that booking (BUG-18)
    booking_uuid = as_uuid((q or "").strip())

    if booking_uuid is not None:
        search = Booking.id == booking_uuid if search is None else or_(search, Booking.id == booking_uuid)

    if search is not None:
        query = query.filter(search)

    rows, total = paginate(query.order_by(Booking.created_at.desc()), page, page_size)

    statuses = dict(db.query(Booking.status, func.count(Booking.id)).group_by(Booking.status).all())
    lifecycles = {
        key: value for key, value in
        db.query(BookingDetail.lifecycle_status, func.count(BookingDetail.booking_id))
        .group_by(BookingDetail.lifecycle_status).all() if key
    }

    return page_of(
        [booking_row(*row) for row in rows],
        total, page, page_size,
        counts={"statuses": statuses, "lifecycle": lifecycles},
    )


def get_booking_or_404(db: Session, booking_id: UUID):
    booking = db.get(Booking, booking_id)

    if booking is None:
        raise HTTPException(status_code=404, detail="Booking not found")

    return booking


@router.get("/bookings/{booking_id}")
def booking_detail(
    booking_id: UUID,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    booking = get_booking_or_404(db, booking_id)
    detail = db.get(BookingDetail, booking.id)
    service = db.get(Service, booking.service_id)
    customer = db.get(User, booking.user_id)
    partner = db.get(Partner, booking.partner_id)
    partner_user = db.get(User, partner.user_id) if partner else None
    recipient = db.get(BookingRecipient, booking.id)
    payout = db.get(BookingPayout, booking.id)
    withdrawal = db.get(PartnerWithdrawal, payout.withdrawal_id) if payout and payout.withdrawal_id else None
    review = db.query(Review).filter(Review.booking_id == booking.id).first()
    complaint = db.query(Complaint).filter(Complaint.booking_id == booking.id).first()

    charges = (
        db.query(BookingExtraCharge)
        .filter(BookingExtraCharge.booking_id == booking.id)
        .order_by(BookingExtraCharge.created_at.asc())
        .all()
    )

    escalations = (
        db.query(PartnerEscalation)
        .filter(PartnerEscalation.booking_id == booking.id)
        .order_by(PartnerEscalation.created_at.asc())
        .all()
    )

    order_id = detail.firebase_order_id if detail else None

    photos = (
        db.query(Photo.id, Photo.label, Photo.content_type, Photo.size_bytes, Photo.created_at)
        .filter(Photo.firebase_order_id == order_id)
        .order_by(Photo.created_at.asc())
        .all()
    ) if order_id else []

    diagnosis = (
        db.query(Diagnosis)
        .options(defer(Diagnosis.photo))
        .filter(Diagnosis.firebase_order_id == order_id)
        .order_by(Diagnosis.created_at.desc())
        .first()
    ) if order_id else None

    extras = detail.extra_amount if detail else 0.0
    split = calculate_split(booking.total_amount or 0.0, extras or 0.0, booking_tax(detail))
    split_saved = bool(detail and detail.partner_payout is not None)

    if split_saved:
        split.update({
            "trust_fee": detail.trust_fee,
            "commission": detail.commission_amount,
            "partner_payout": detail.partner_payout,
            "gigezee_share": money(number(detail.trust_fee) + number(detail.commission_amount)),
        })

    timeline = [
        ("Booked", booking.created_at),
        ("Accepted by the partner", detail.accepted_at if detail else None),
        ("Work completed", detail.completed_at if detail else None),
        ("Paid", detail.paid_at if detail else None),
        ("Rated", review.created_at if review else None),
        ("Complaint raised", complaint.created_at if complaint else None),
        ("Complaint closed", complaint.closed_at if complaint else None),
        ("Partner's share sent", payout.sent_at if payout else None),
        ("Partner's share in their bank", payout.settled_at if payout else None),
    ]

    for charge in charges:
        timeline.append((f"Extra part requested: {charge.item} (₹{money(charge.amount):,.2f})", charge.created_at))

        if charge.responded_at:
            timeline.append((f"Customer {charge.status.lower()} {charge.item}", charge.responded_at))

    for escalation in escalations:
        timeline.append((f"{escalation.severity.title()}: {escalation.reason}", escalation.created_at))

    timeline = sorted(
        ({"label": label, "at": at} for label, at in timeline if at is not None),
        key=lambda event: event["at"],
    )

    return {
        "booking": {
            "id": booking.id,
            "status": booking.status,
            "booking_time": iso(booking.booking_time),
            "created_at": iso(booking.created_at),
            "address": booking.address,
            "latitude": booking.latitude,
            "longitude": booking.longitude,
            "total_amount": money(booking.total_amount),
            # The PIN itself stays private between the customer and partner
            "has_safety_pin": bool(booking.safety_pin),
        },
        "detail": {
            "firebase_order_id": order_id,
            "step": detail.current_step if detail else None,
            "step_label": STEP_LABELS.get(detail.current_step) if detail else None,
            "source": (detail.source if detail else None) or "APP",
            "duration_minutes": detail.duration_minutes if detail else None,
            "base_amount": money(detail.base_amount) if detail else None,
            "extra_amount": money(extras),
            "repair_photo_url": detail.repair_photo_url if detail else None,
            "accepted_at": iso(detail.accepted_at) if detail else None,
            "completed_at": iso(detail.completed_at) if detail else None,
            "updated_at": iso(detail.updated_at) if detail else None,
        } if detail else None,
        "service": {
            "id": service.id, "title": service.title, "price": money(service.price),
            "duration_minutes": service.duration_minutes,
        } if service else None,
        "customer": user_brief(customer),
        "partner": partner_brief(partner, partner_user),
        "booked_for": {
            "relation": recipient.relation, "name": recipient.name, "phone": recipient.phone,
            "age": recipient.age, "address": recipient.address, "notes": recipient.notes,
        } if recipient else None,
        "payment": {
            "status": detail.payment_status if detail else "PENDING",
            "method": (detail.payment_method if detail else None) or "ONLINE",
            "amount_paid": money(detail.amount_paid) if detail else 0.0,
            "paid_at": iso(detail.paid_at) if detail else None,
            "razorpay_order_id": detail.razorpay_order_id if detail else None,
            "razorpay_payment_id": detail.razorpay_payment_id if detail else None,
            "gst_percent": (detail.gst_percent if detail else None) or 0.0,
            "cgst": money(detail.cgst_amount) if detail else 0.0,
            "sgst": money(detail.sgst_amount) if detail else 0.0,
            "gstin": detail.gstin if detail else None,
            "split": split,
            "split_saved": split_saved,
        },
        "payout": {
            "status": payout.status,
            "razorpay_transfer_id": payout.razorpay_transfer_id,
            "utr": payout.utr,
            "error": payout.error,
            "sent_at": iso(payout.sent_at),
            "settled_at": iso(payout.settled_at),
            "withdrawal": {
                "id": withdrawal.id, "status": withdrawal.status,
                "amount": money(withdrawal.amount), "method": withdrawal.method,
                "utr": withdrawal.utr, "requested_at": iso(withdrawal.requested_at),
                "decided_at": iso(withdrawal.decided_at),
            } if withdrawal else None,
        } if payout else None,
        "extra_charges": [
            {
                "id": charge.id, "item": charge.item, "amount": money(charge.amount),
                "status": charge.status, "photo_url": charge.photo_url,
                "created_at": iso(charge.created_at), "responded_at": iso(charge.responded_at),
            }
            for charge in charges
        ],
        "review": {
            "id": review.id, "rating": review.rating, "feedback": review.feedback,
            "created_at": iso(review.created_at),
        } if review else None,
        "complaint": {
            "id": complaint.id, "reason": complaint.reason, "status": complaint.status,
            "description": complaint.description, "partner_response": complaint.partner_response,
            "admin_note": complaint.admin_note, "created_at": iso(complaint.created_at),
            "respond_by": iso(complaint.respond_by), "closed_at": iso(complaint.closed_at),
        } if complaint else None,
        "escalations": [
            {
                "id": row.id, "severity": row.severity, "source": row.source,
                "reason": row.reason, "status": row.status, "created_at": iso(row.created_at),
            }
            for row in escalations
        ],
        "photos": [
            {
                "id": photo_id, "label": label, "content_type": content_type,
                "size_bytes": size, "created_at": iso(created_at),
                "path": f"/photos/{photo_id}",
            }
            for photo_id, label, content_type, size, created_at in photos
        ],
        "diagnosis": {
            "id": diagnosis.id, "service_title": diagnosis.service_title,
            "urgency": diagnosis.urgency, "has_safety_warning": diagnosis.has_safety_warning,
            "member_note": diagnosis.member_note, "created_at": iso(diagnosis.created_at),
            "photo_path": f"/diagnosis/{diagnosis.id}/photo",
        } if diagnosis else None,
        "timeline": [{"label": event["label"], "at": iso(event["at"])} for event in timeline],
    }


# Codes that let someone start or finish a job (safetyPin, completionOtp,
# arrival / completion codes); never shown to staff
SECRET_ORDER_KEYS = re.compile(r"(pin|otp|code)$", re.IGNORECASE)

NOT_SECRET_KEYS = {"pincode", "postalcode", "zipcode", "countrycode"}


def is_secret_key(key) -> bool:
    name = str(key)
    return bool(SECRET_ORDER_KEYS.search(name)) and name.lower() not in NOT_SECRET_KEYS


def without_secrets(value):
    if isinstance(value, dict):
        return {
            key: without_secrets(item)
            for key, item in value.items()
            if not is_secret_key(key)
        }

    if isinstance(value, list):
        return [without_secrets(item) for item in value]

    return value


def firebase_reference(path: str):
    from app.firebase_rtdb import FirebaseUnavailable, rtdb

    try:
        return rtdb(path).get()
    except FirebaseUnavailable as error:
        raise HTTPException(
            status_code=503,
            detail=f"Firebase isn't connected on the server, so this can't be read ({error}).",
        )


def order_key(db: Session, booking: Booking) -> str:
    from app.firebase_rtdb import to_db_key

    detail = db.get(BookingDetail, booking.id)

    if detail is None or not detail.firebase_order_id:
        raise HTTPException(status_code=404, detail="This booking has no live order.")

    return to_db_key(detail.firebase_order_id)


@router.get("/bookings/{booking_id}/chat")
def booking_chat(
    booking_id: UUID,
    admin: User = Depends(require_permission("communications")),
    db: Session = Depends(get_db),
):
    """The chat between the customer and partner, read from Firebase."""
    booking = get_booking_or_404(db, booking_id)
    key = order_key(db, booking)

    messages = firebase_reference(f"chats/{key}/messages") or {}

    items = sorted(
        (
            {
                "id": message_id,
                "sender": message.get("sender"),
                "type": message.get("type") or "text",
                "text": message.get("text") or "",
                "video_url": message.get("videoUrl"),
                "duration_sec": message.get("durationSec"),
                "call_result": message.get("callResult"),
                "ts": message.get("ts"),
                "time": message.get("time"),
            }
            for message_id, message in messages.items()
            if isinstance(message, dict)
        ),
        key=lambda message: message.get("ts") or 0,
    )

    audit.record(
        db, admin, "chat.view", "booking", booking.id,
        f"Read the booking chat ({len(items)} messages)",
    )
    db.commit()

    return {"items": items}


@router.get("/bookings/{booking_id}/live")
def booking_live_order(
    booking_id: UUID,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """The live Firebase order behind the booking, without its codes."""
    booking = get_booking_or_404(db, booking_id)
    order = firebase_reference(f"orders/{order_key(db, booking)}")

    if order is None:
        raise HTTPException(status_code=404, detail="The live order is no longer in Firebase.")

    order = without_secrets(order)

    # Chat lives in its own tree; the transcript is behind its own permission
    if isinstance(order, dict):
        order.pop("messages", None)

    return {"order": order}


# =========================================================
# EMERGENCIES
# =========================================================

EMERGENCY_STATUSES = ("PENDING", "ASSIGNED", "IN_PROGRESS", "RESOLVED", "CANCELLED")


def emergency_row(row: EmergencyRequest, user: Optional[User], partner_user: Optional[User]) -> dict:
    return {
        "id": row.id,
        "service_type": row.service_type,
        "description": row.description,
        "address": row.address,
        "latitude": row.latitude,
        "longitude": row.longitude,
        "status": row.status,
        "priority": row.priority,
        "created_at": iso(row.created_at),
        "updated_at": iso(row.updated_at),
        "customer": user_brief(user),
        "assigned_partner": {
            "id": row.assigned_partner_id,
            "name": partner_user.name if partner_user else None,
            "phone": partner_user.phone if partner_user else None,
        } if row.assigned_partner_id else None,
        "minutes_open": int((datetime.utcnow() - row.created_at).total_seconds() // 60)
        if row.created_at and row.status not in ("RESOLVED", "CANCELLED") else None,
    }


@router.get("/emergencies")
def list_emergencies(
    status: Optional[str] = None,
    q: Optional[str] = None,
    pages: tuple = Depends(paging),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    page, page_size = pages
    Customer = aliased(User)
    PartnerUser = aliased(User)

    query = (
        db.query(EmergencyRequest, Customer, PartnerUser)
        .outerjoin(Customer, Customer.id == EmergencyRequest.user_id)
        .outerjoin(Partner, Partner.id == EmergencyRequest.assigned_partner_id)
        .outerjoin(PartnerUser, PartnerUser.id == Partner.user_id)
    )

    if status == "OPEN":
        query = query.filter(EmergencyRequest.status.notin_(("RESOLVED", "CANCELLED")))
    elif status:
        query = query.filter(EmergencyRequest.status == status)

    search = text_search(q, EmergencyRequest.service_type, EmergencyRequest.address,
                         EmergencyRequest.description, Customer.name)

    if search is not None:
        query = query.filter(search)

    # Open ones first, newest first within each group
    open_first = case((EmergencyRequest.status.in_(("RESOLVED", "CANCELLED")), 1), else_=0)
    rows, total = paginate(
        query.order_by(open_first, EmergencyRequest.created_at.desc()), page, page_size
    )

    counts = dict(
        db.query(EmergencyRequest.status, func.count(EmergencyRequest.id))
        .group_by(EmergencyRequest.status).all()
    )

    return page_of(
        [emergency_row(row, user, partner_user) for row, user, partner_user in rows],
        total, page, page_size,
        counts={"statuses": counts},
    )


@router.get("/emergencies/{emergency_id}")
def emergency_detail(
    emergency_id: UUID,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    row = db.get(EmergencyRequest, emergency_id)

    if row is None:
        raise HTTPException(status_code=404, detail="Emergency request not found")

    partner = db.get(Partner, row.assigned_partner_id) if row.assigned_partner_id else None

    return emergency_row(
        row, db.get(User, row.user_id), db.get(User, partner.user_id) if partner else None
    )


class EmergencyStatus(BaseModel):
    status: Literal["PENDING", "ASSIGNED", "IN_PROGRESS", "RESOLVED", "CANCELLED"]
    note: Optional[str] = Field(default=None, max_length=500)


@router.post("/emergencies/{emergency_id}/status")
def set_emergency_status(
    emergency_id: UUID,
    data: EmergencyStatus,
    admin: User = Depends(require_permission("emergency")),
    db: Session = Depends(get_db),
):
    row = db.get(EmergencyRequest, emergency_id)

    if row is None:
        raise HTTPException(status_code=404, detail="Emergency request not found")

    if data.status == "ASSIGNED" and not row.assigned_partner_id:
        raise HTTPException(status_code=409, detail="Assign a partner first.")

    before = row.status
    row.status = data.status

    audit.record(
        db, admin, "emergency.status", "emergency", row.id,
        f"Emergency {before.lower()} -> {data.status.lower()}"
        + (f": {data.note.strip()}" if data.note and data.note.strip() else ""),
        {"before": before, "after": data.status, "note": data.note},
    )
    db.commit()

    user = db.get(User, row.user_id)
    partner = db.get(Partner, row.assigned_partner_id) if row.assigned_partner_id else None

    return emergency_row(row, user, db.get(User, partner.user_id) if partner else None)


@router.get("/emergencies/{emergency_id}/nearby-partners")
def emergency_nearby_partners(
    emergency_id: UUID,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Partners who could be sent, nearest first, online ones on top."""
    row = db.get(EmergencyRequest, emergency_id)

    if row is None:
        raise HTTPException(status_code=404, detail="Emergency request not found")

    candidates = (
        db.query(Partner, User)
        .join(User, User.id == Partner.user_id)
        .filter(Partner.deactivated_at.is_(None))
        .all()
    )

    skills = {}

    for partner_id, title in (
        db.query(PartnerService.partner_id, Service.title)
        .join(Service, Service.id == PartnerService.service_id)
        .filter(PartnerService.is_active.is_(True))
    ):
        skills.setdefault(partner_id, []).append(title)

    wanted = (row.service_type or "").lower()
    results = []

    for partner, user in candidates:
        if not can_take_bookings(partner):
            continue

        distance = None

        if None not in (row.latitude, row.longitude, partner.latitude, partner.longitude):
            distance = haversine_km(row.latitude, row.longitude, partner.latitude, partner.longitude)

        titles = skills.get(partner.id, [])
        matches = any(wanted and (wanted in title.lower() or title.lower() in wanted) for title in titles)

        results.append({
            "id": partner.id,
            "name": user.name,
            "phone": user.phone,
            "present": is_present(partner),
            "distance_km": round(distance, 2) if distance is not None else None,
            "within_radius": distance is not None and distance <= (partner.service_radius_km or 5),
            "skills": sorted(titles),
            "matches_service": matches,
            "rating": round(number(partner.rating), 2),
        })

    results.sort(key=lambda item: (
        not item["present"],
        not item["matches_service"],
        item["distance_km"] if item["distance_km"] is not None else 1e9,
    ))

    return {"items": results[:15]}


# =========================================================
# LOCATIONS
# =========================================================

@router.get("/locations")
def locations(
    days: int = Query(90, ge=1, le=730),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    since = datetime.utcnow() - timedelta(days=days)

    skills = {}

    for partner_id, title in (
        db.query(PartnerService.partner_id, Service.title)
        .join(Service, Service.id == PartnerService.service_id)
        .filter(PartnerService.is_active.is_(True))
    ):
        skills.setdefault(partner_id, []).append(title)

    partners = (
        db.query(Partner, User)
        .join(User, User.id == Partner.user_id)
        .filter(Partner.latitude.isnot(None), Partner.longitude.isnot(None))
        .limit(3000)
        .all()
    )

    partner_points = [
        {
            "id": partner.id,
            "name": user.name,
            "lat": partner.latitude,
            "lng": partner.longitude,
            "radius_km": partner.service_radius_km or 5,
            "present": is_present(partner),
            "active": can_take_bookings(partner),
            "verified": bool(partner.is_verified),
            "skills": sorted(skills.get(partner.id, [])),
        }
        for partner, user in partners
    ]

    partners_without_location = db.query(func.count(Partner.id)).filter(
        (Partner.latitude.is_(None)) | (Partner.longitude.is_(None))
    ).scalar() or 0

    bookings = (
        db.query(Booking.id, Booking.latitude, Booking.longitude, Booking.status,
                 Booking.address, Booking.created_at, Service.title)
        .join(Service, Service.id == Booking.service_id)
        .filter(Booking.created_at >= since)
        .order_by(Booking.created_at.desc())
        .limit(3000)
        .all()
    )

    booking_points = [
        {
            "id": booking_id, "lat": lat, "lng": lng, "status": status,
            "service": title, "created_at": iso(created_at),
        }
        for booking_id, lat, lng, status, address, created_at, title in bookings
        if lat is not None and lng is not None
    ]

    # Areas by PIN code, from the addresses customers typed
    areas = Counter()
    area_services = {}

    for _, _, _, _, address, _, title in bookings:
        pincode = pincode_of(address)

        if pincode:
            areas[pincode] += 1
            area_services.setdefault(pincode, Counter())[title] += 1

    # Recent bookings no partner's radius reaches: where to recruit
    active_partners = [point for point in partner_points if point["active"]]
    sample = booking_points[:400]
    uncovered = []

    for point in sample:
        reached = any(
            haversine_km(point["lat"], point["lng"], partner["lat"], partner["lng"]) <= partner["radius_km"]
            for partner in active_partners
        )

        if not reached:
            uncovered.append(point)

    emergencies = (
        db.query(EmergencyRequest)
        .filter(
            EmergencyRequest.latitude.isnot(None),
            EmergencyRequest.longitude.isnot(None),
            EmergencyRequest.status.notin_(("RESOLVED", "CANCELLED")),
        )
        .limit(500)
        .all()
    )

    radii = [point["radius_km"] for point in partner_points]

    return {
        "days": days,
        "partners": partner_points,
        "bookings": booking_points,
        "emergencies": [
            {"id": row.id, "lat": row.latitude, "lng": row.longitude,
             "service_type": row.service_type, "status": row.status}
            for row in emergencies
        ],
        "areas": [
            {
                "pincode": pincode, "bookings": count,
                "top_services": [title for title, _ in area_services[pincode].most_common(3)],
            }
            for pincode, count in areas.most_common(50)
        ],
        "coverage": {
            "partners_with_location": len(partner_points),
            "partners_without_location": int(partners_without_location),
            "online_now": sum(1 for point in partner_points if point["present"]),
            "average_radius_km": round(sum(radii) / len(radii), 1) if radii else None,
            "bookings_with_location": len(booking_points),
            "bookings_checked": len(sample),
            "bookings_outside_every_radius": len(uncovered),
        },
        "uncovered_bookings": uncovered[:100],
    }


# =========================================================
# NOTIFICATIONS
# These are the in-app notifications in each user's bell list. GigEzee
# has no push service (FCM) yet, so nothing reaches a phone that is closed.
# =========================================================

@router.get("/notifications")
def list_notifications(
    target: Optional[Literal["member", "partner"]] = None,
    unread: Optional[bool] = None,
    q: Optional[str] = None,
    user_id: Optional[UUID] = None,
    pages: tuple = Depends(paging),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    page, page_size = pages
    query = db.query(Notification, User).join(User, User.id == Notification.user_id)

    if target:
        query = query.filter(Notification.target == target)

    if unread is not None:
        query = query.filter(Notification.unread.is_(unread))

    if user_id:
        query = query.filter(Notification.user_id == user_id)

    search = text_search(q, Notification.title, Notification.description, User.name, User.email)

    if search is not None:
        query = query.filter(search)

    rows, total = paginate(query.order_by(Notification.created_at.desc()), page, page_size)

    totals = db.query(
        func.count(Notification.id),
        func.sum(case((Notification.unread.is_(True), 1), else_=0)),
        func.sum(case((Notification.target == "member", 1), else_=0)),
        func.sum(case((Notification.target == "partner", 1), else_=0)),
    ).one()

    since = datetime.utcnow() - timedelta(days=13)
    since = since.replace(hour=0, minute=0, second=0, microsecond=0)

    per_day = [
        {"date": str(day)[:10], "sent": int(sent or 0), "read": int(read or 0)}
        for day, sent, read in (
            db.query(
                func.date(Notification.created_at),
                func.count(Notification.id),
                func.sum(case((Notification.unread.is_(False), 1), else_=0)),
            )
            .filter(Notification.created_at >= since)
            .group_by(func.date(Notification.created_at))
            .order_by(func.date(Notification.created_at))
        )
    ]

    top_titles = [
        {"title": title, "sent": int(count), "read": int(read or 0)}
        for title, count, read in (
            db.query(
                Notification.title, func.count(Notification.id),
                func.sum(case((Notification.unread.is_(False), 1), else_=0)),
            )
            .group_by(Notification.title)
            .order_by(func.count(Notification.id).desc())
            .limit(10)
        )
    ]

    total_count = int(totals[0] or 0)
    unread_count = int(totals[1] or 0)

    return page_of(
        [
            {
                "id": notification.id,
                "target": notification.target,
                "title": notification.title,
                "description": notification.description,
                "screen": notification.screen,
                "tab": notification.tab,
                "unread": notification.unread,
                "created_at": iso(notification.created_at),
                "user": user_brief(user),
            }
            for notification, user in rows
        ],
        total, page, page_size,
        summary={
            "total": total_count,
            "unread": unread_count,
            "read_rate": round(100 * (total_count - unread_count) / total_count, 1) if total_count else None,
            "member": int(totals[2] or 0),
            "partner": int(totals[3] or 0),
            "per_day": per_day,
            "top_titles": top_titles,
            "push_configured": False,
        },
    )


class NotificationSend(BaseModel):
    audience: Literal["user", "members", "partners", "everyone"]
    user_id: Optional[UUID] = None
    title: str = Field(min_length=3, max_length=200)
    description: Optional[str] = Field(default=None, max_length=500)


# A broadcast writes one row per person; this keeps one from running away
MAX_BROADCAST = 5000


@router.post("/notifications")
def send_notification(
    data: NotificationSend,
    admin: User = Depends(require_permission("notify")),
    db: Session = Depends(get_db),
):
    """
    Put a notification in people's bell list. Users who turned
    notifications off in Settings are skipped.
    """
    query = db.query(User.id, User.role).filter(
        ~User.firebase_uid.startswith("deleted:"),
        ~User.firebase_uid.startswith("phone:"),
        User.notifications_enabled.is_(True),
    )

    if data.audience == "user":
        if not data.user_id:
            raise HTTPException(status_code=422, detail="Choose who to send it to.")

        query = query.filter(User.id == data.user_id)
    elif data.audience == "members":
        query = query.filter(User.role != "PARTNER")
    elif data.audience == "partners":
        query = query.filter(User.role == "PARTNER")

    recipients = query.limit(MAX_BROADCAST + 1).all()

    if not recipients:
        raise HTTPException(
            status_code=409,
            detail="Nobody to send it to (they may have turned notifications off).",
        )

    if len(recipients) > MAX_BROADCAST:
        raise HTTPException(
            status_code=409,
            detail=f"That's more than {MAX_BROADCAST} people. Send to a smaller group.",
        )

    now = datetime.utcnow()
    title = data.title.strip()
    description = (data.description or "").strip() or None

    db.add_all([
        Notification(
            user_id=user_id,
            target="partner" if role == "PARTNER" else "member",
            title=title,
            description=description,
            created_at=now,
        )
        for user_id, role in recipients
    ])

    audit.record(
        db, admin, "notification.send", "user" if data.audience == "user" else "audience",
        data.user_id if data.audience == "user" else data.audience,
        f"Sent \"{title}\" to {len(recipients)} {'person' if len(recipients) == 1 else 'people'}",
        {"audience": data.audience, "title": title, "description": description,
         "recipients": len(recipients)},
    )
    db.commit()

    return {"sent": len(recipients)}


# ---------------------------------------------------------
# Reminding people who have no phone number
# ---------------------------------------------------------

PHONE_REMINDER_TITLE = "Please add your phone number"
PHONE_REMINDER_TEXT = (
    "A mobile number is now needed on every GigEzee account, so the other "
    "person on a booking can reach you. Add it in Edit Profile."
)


@router.get("/notifications/missing-phone")
def missing_phone_summary(
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """How many customers and partners have no usable mobile number."""
    people = users_without_phone(db)
    partners = sum(1 for person in people if person.role == "PARTNER")

    return {
        "customers": len(people) - partners,
        "partners": partners,
        "notifications_off": sum(1 for person in people if not person.notifications_enabled),
        "email_on": messaging.email_on(),
    }


def email_phone_reminders(bind, people: list) -> None:
    """Runs after the response: the mail server takes about a second each."""
    with Session(bind=bind) as db:
        for user_id, email in people:
            messaging.send_email(db, "phone_needed", email, {}, user_id=user_id)
            db.commit()


@router.post("/notifications/missing-phone")
def remind_missing_phone(
    background: BackgroundTasks,
    admin: User = Depends(require_permission("notify")),
    db: Session = Depends(get_db),
):
    """
    Ask everyone without a mobile number to add one: in their bell list, and
    by email when email is on. Users who turned notifications off are skipped.
    """
    people = [person for person in users_without_phone(db) if person.notifications_enabled]

    if not people:
        raise HTTPException(
            status_code=409,
            detail="Nobody to remind: everyone has a phone number, or has turned notifications off.",
        )

    if len(people) > MAX_BROADCAST:
        raise HTTPException(
            status_code=409,
            detail=f"That's more than {MAX_BROADCAST} people. Contact the developer to send in batches.",
        )

    now = datetime.utcnow()

    db.add_all([
        Notification(
            user_id=person.id,
            target="partner" if person.role == "PARTNER" else "member",
            title=PHONE_REMINDER_TITLE,
            description=PHONE_REMINDER_TEXT,
            screen="editProfile",
            tab="profile",
            created_at=now,
        )
        for person in people
    ])

    emailing = messaging.email_on()

    audit.record(
        db, admin, "notification.send", "audience", "missing_phone",
        f"Asked {len(people)} {'person' if len(people) == 1 else 'people'} to add a phone number",
        {"audience": "missing_phone", "title": PHONE_REMINDER_TITLE,
         "recipients": len(people), "emailed": emailing},
    )
    db.commit()

    if emailing:
        background.add_task(
            email_phone_reminders, db.get_bind(), [(person.id, person.email) for person in people]
        )

    return {"sent": len(people), "emailing": emailing}
