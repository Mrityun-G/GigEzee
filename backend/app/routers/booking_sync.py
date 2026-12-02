from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, aliased
from typing import Optional, Union
from uuid import UUID
from datetime import datetime

from app import lifecycle
from app.app_config import setting
from app.authz import has_permission, is_admin, owns_partner, require_user
from app.database import get_db
from app.models.booking import Booking
from app.models.booking_detail import (
    BookingDetail, BookingExtraCharge, BookingRecipient
)
from app.models.partner import Partner
from app.models.review import Review
from app.models.service import Service
from app.models.user import User
from app.routers.partner_service import resolve_partner
from app.routers.payment import calculate_split
from app.routers.escalations import complaints_by_booking
from app.tax import booking_tax, gst_in_force, tax_problem


# =========================================================
# BOOKING SYNC
# The live booking flow runs in Firebase. Each device calls this
# endpoint whenever the order changes, so Supabase keeps a permanent
# record of the booking, its extra parts costs, payment and rating.
# Safe to call repeatedly: it creates the booking once, then updates it.
# =========================================================

router = APIRouter(
    prefix="/bookings",
    tags=["Booking Sync"]
)


Timestamp = Optional[Union[int, float, str]]


class ExtraChargeSync(BaseModel):
    firebase_charge_id: str
    item: str
    amount: float
    status: str = "PENDING"
    photo_url: Optional[str] = None
    created_at: Timestamp = None
    responded_at: Timestamp = None


RECIPIENT_RELATIONS = ("GUEST", "FRIEND", "RELATIVE", "CHILD")


class RecipientSync(BaseModel):
    """Who the service is for, when the customer booked for someone else."""
    relation: str
    name: str = Field(min_length=1, max_length=100)
    phone: Optional[str] = Field(default=None, max_length=20)
    age: Optional[int] = Field(default=None, ge=0, le=120)
    address: Optional[str] = Field(default=None, max_length=300)
    notes: Optional[str] = Field(default=None, max_length=1000)


class BookingSync(BaseModel):
    firebase_order_id: str

    customer_id: Optional[str] = None
    partner_id: Optional[str] = None
    service_id: Optional[str] = None

    booking_status: Optional[str] = None
    current_step: Optional[int] = None

    address: Optional[str] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None

    total_amount: Optional[float] = None
    safety_pin: Optional[str] = None

    # GST included in total_amount, on top of everything else (app/tax.py)
    gst_percent: Optional[float] = None
    cgst: Optional[float] = None
    sgst: Optional[float] = None

    payment_status: Optional[str] = None
    amount_paid: Optional[float] = None
    razorpay_payment_id: Optional[str] = None

    # The date and time slot the customer chose for the visit
    scheduled_at: Timestamp = None

    # How long the partner is booked for (care is booked by the hour)
    duration_minutes: Optional[int] = Field(default=None, ge=15, le=24 * 60)

    # Set when the customer booked for a guest, friend, relative or child
    booked_for: Optional[RecipientSync] = None

    created_at: Timestamp = None
    accepted_at: Timestamp = None
    completed_at: Timestamp = None
    paid_at: Timestamp = None

    extra_charges: list[ExtraChargeSync] = []

    repair_photo_url: Optional[str] = None

    rating: Optional[int] = None
    feedback: Optional[str] = None

    # "SERVER" when the app uses backend-issued arrival and completion
    # codes for this booking (app/otp.py); older apps don't send it
    verification_mode: Optional[str] = None


def parse_timestamp(value: Timestamp) -> Optional[datetime]:
    # Firebase orders use both epoch milliseconds and ISO strings
    if value is None or value == "":
        return None

    try:
        if isinstance(value, (int, float)):
            return datetime.utcfromtimestamp(value / 1000)

        parsed = datetime.fromisoformat(
            str(value).replace("Z", "+00:00")
        )
        return parsed.replace(tzinfo=None)
    except (ValueError, OverflowError, OSError):
        return None


def photo_link(value: Optional[str]) -> Optional[str]:
    # Only hosted photos are kept; anything else isn't a link we can show
    if value and value.startswith(("https://", "http://")) and len(value) <= 2048:
        return value

    return None


def parse_uuid(value: Optional[str]) -> Optional[UUID]:
    try:
        return UUID(str(value)) if value else None
    except ValueError:
        return None


def resolve_customer(db: Session, identifier: Optional[str]) -> Optional[User]:
    # The order stores either the Supabase user ID or the Firebase UID
    if not identifier:
        return None

    user_uuid = parse_uuid(identifier)

    if user_uuid:
        user = db.query(User).filter(User.id == user_uuid).first()
        if user:
            return user

    return db.query(User).filter(
        User.firebase_uid == identifier
    ).first()


def booking_status_for(data: BookingSync) -> str:
    status = (data.booking_status or "PENDING").upper()

    if status == "ACCEPTED" and (data.current_step or 0) >= 4:
        return "IN_PROGRESS"

    return status


def create_booking_record(db: Session, data: BookingSync):
    user = resolve_customer(db, data.customer_id)

    if not user:
        raise HTTPException(
            status_code=404,
            detail="Customer not found"
        )

    partner = db.query(Partner).filter(
        Partner.id == parse_uuid(data.partner_id)
    ).first()

    if not partner:
        raise HTTPException(
            status_code=404,
            detail="Partner not found"
        )

    service = db.query(Service).filter(
        Service.id == parse_uuid(data.service_id)
    ).first()

    if not service:
        raise HTTPException(
            status_code=404,
            detail="Service not found"
        )

    booking = Booking(
        user_id=user.id,
        partner_id=partner.id,
        service_id=service.id,
        booking_time=(
            parse_timestamp(data.scheduled_at)
            or parse_timestamp(data.created_at)
            or datetime.utcnow()
        ),
        status=booking_status_for(data),
        address=data.address,
        latitude=data.latitude,
        longitude=data.longitude,
        total_amount=data.total_amount or 0.0,
        safety_pin=data.safety_pin
    )

    db.add(booking)
    db.flush()

    detail = BookingDetail(
        booking_id=booking.id,
        firebase_order_id=data.firebase_order_id,
        base_amount=data.total_amount or 0.0,
        verification_mode=(
            lifecycle.SERVER_MODE
            if (data.verification_mode or "").upper() == lifecycle.SERVER_MODE
            or setting("require_server_otp") >= 1
            else None
        )
    )

    db.add(detail)

    return booking, detail


def sync_extra_charges(db: Session, booking: Booking, data: BookingSync) -> float:
    for charge in data.extra_charges:
        record = db.query(BookingExtraCharge).filter(
            BookingExtraCharge.booking_id == booking.id,
            BookingExtraCharge.firebase_charge_id == charge.firebase_charge_id
        ).first()

        if not record:
            record = BookingExtraCharge(
                booking_id=booking.id,
                firebase_charge_id=charge.firebase_charge_id
            )
            db.add(record)

        record.item = charge.item
        record.amount = charge.amount
        record.status = charge.status
        record.photo_url = photo_link(charge.photo_url) or record.photo_url
        record.created_at = parse_timestamp(charge.created_at)
        record.responded_at = parse_timestamp(charge.responded_at)

    # Total from every stored charge, not just the ones in this request
    db.flush()

    approved = db.query(BookingExtraCharge).filter(
        BookingExtraCharge.booking_id == booking.id,
        BookingExtraCharge.status == "APPROVED"
    ).all()

    return sum(charge.amount for charge in approved)


def sync_gst(detail: BookingDetail, data: BookingSync) -> None:
    """
    The GST the app added to the bill. Its rate is fixed when the booking
    is first recorded, and may only be above 0 while GigEzee has a GSTIN;
    every later update must use that rate, and the amounts must add up.
    """
    percent = data.gst_percent or 0.0
    cgst = data.cgst or 0.0
    sgst = data.sgst or 0.0

    if detail.gst_percent is None:
        gstin = gst_in_force()[1]

        if percent and not gstin:
            raise HTTPException(
                status_code=409,
                detail="GST isn't being charged right now. Please book again."
            )

        detail.gst_percent = percent
        detail.gstin = gstin if percent else None
    elif abs(percent - detail.gst_percent) > 0.001:
        raise HTTPException(
            status_code=409,
            detail="The GST rate of a booking can't change."
        )

    problem = tax_problem(data.total_amount or 0.0, percent, cgst, sgst)

    if problem:
        raise HTTPException(status_code=422, detail=problem)

    detail.cgst_amount = cgst
    detail.sgst_amount = sgst


def sync_review(db: Session, booking: Booking, data: BookingSync):
    # Same rules as POST /reviews: completed bookings only, one review each
    if not data.rating or not 1 <= data.rating <= 5:
        return

    if booking.status != "COMPLETED":
        return

    existing_review = db.query(Review).filter(
        Review.booking_id == booking.id
    ).first()

    if existing_review:
        return

    # The partner's rating is worked out from the reviews table
    db.add(Review(
        booking_id=booking.id,
        rating=data.rating,
        feedback=data.feedback or None
    ))


def sync_recipient(db: Session, booking: Booking, data: BookingSync):
    person = data.booked_for

    if not person or person.relation.upper() not in RECIPIENT_RELATIONS:
        return

    record = db.get(BookingRecipient, booking.id)

    if not record:
        record = BookingRecipient(booking_id=booking.id)
        db.add(record)

    record.relation = person.relation.upper()
    record.name = person.name.strip()
    record.phone = (person.phone or "").strip() or None
    record.age = person.age
    record.address = (person.address or "").strip() or None
    record.notes = (person.notes or "").strip() or None


# Statuses a server-mode booking only reaches through the backend's own
# verification (routers/jobs.py), never because a device said so
SERVER_OWNED = {"IN_PROGRESS": "started_at", "COMPLETED": "completion_verified_at"}

STATUS_ORDER = {"PENDING": 0, "ACCEPTED": 1, "IN_PROGRESS": 2, "COMPLETED": 3}


def allowed_status(db: Session, booking: Booking, detail: BookingDetail, proposed: str) -> str:
    """
    The status to store. Bookings from older apps take what the device
    says, as before. A server-mode booking can't be pushed into work or
    completion by a device - only the backend's verified steps do that -
    and can't slide back from a step the backend already verified.
    """
    if not lifecycle.is_server_mode(detail):
        return proposed

    report = lifecycle.report_for(db, booking.id, create=False)
    current = booking.status

    needed = SERVER_OWNED.get(proposed)

    if needed and (report is None or getattr(report, needed) is None):
        return current if current else "ACCEPTED"

    if (
        current in STATUS_ORDER and proposed in STATUS_ORDER
        and STATUS_ORDER[proposed] < STATUS_ORDER[current]
        and STATUS_ORDER[current] >= STATUS_ORDER["IN_PROGRESS"]
    ):
        return current

    return proposed


def apply_sync(db: Session, data: BookingSync, caller: Optional[User] = None) -> Booking:
    detail = db.query(BookingDetail).filter(
        BookingDetail.firebase_order_id == data.firebase_order_id
    ).first()

    if detail:
        booking = db.query(Booking).filter(
            Booking.id == detail.booking_id
        ).first()
    else:
        booking, detail = create_booking_record(db, data)

    # An app that uses server codes may say so after the first sync (the
    # partner's phone sometimes syncs first), but only before work starts
    if (
        detail.verification_mode is None
        and (data.verification_mode or "").upper() == lifecycle.SERVER_MODE
        and booking.status in ("PENDING", "ACCEPTED")
        and (data.current_step or 0) < 4
    ):
        detail.verification_mode = lifecycle.SERVER_MODE

    booking.status = allowed_status(db, booking, detail, booking_status_for(data))

    scheduled_at = parse_timestamp(data.scheduled_at)

    if scheduled_at:
        booking.booking_time = scheduled_at

    # A paid bill is final; its total can't be changed afterwards
    if data.total_amount is not None and detail.payment_status != "PAID":
        sync_gst(detail, data)
        booking.total_amount = data.total_amount

    if data.address:
        booking.address = data.address

    if data.latitude is not None and data.longitude is not None:
        booking.latitude = data.latitude
        booking.longitude = data.longitude

    if not lifecycle.is_server_mode(detail) or (data.current_step or 0) < 4:
        detail.current_step = data.current_step

    if data.duration_minutes:
        detail.duration_minutes = data.duration_minutes

    sync_recipient(db, booking, data)
    detail.repair_photo_url = (
        photo_link(data.repair_photo_url) or detail.repair_photo_url
    )
    detail.extra_amount = sync_extra_charges(db, booking, data)
    detail.base_amount = (booking.total_amount or 0.0) - detail.extra_amount

    # Payment is recorded only by POST /payments/verify after Razorpay
    # confirms it. The app can't mark a booking PAID (or undo one) here.
    if (
        data.payment_status
        and data.payment_status != "PAID"
        and detail.payment_status != "PAID"
    ):
        detail.payment_status = data.payment_status

    detail.accepted_at = parse_timestamp(data.accepted_at) or detail.accepted_at
    if not lifecycle.is_server_mode(detail) or booking.status == "COMPLETED":
        detail.completed_at = parse_timestamp(data.completed_at) or detail.completed_at

    sync_review(db, booking, data)

    lifecycle.refresh(
        db, booking, detail, "SYNC",
        actor_user_id=caller.id if caller else None,
        actor_role=(
            "CUSTOMER" if caller and caller.id == booking.user_id
            else "PARTNER" if caller else None
        ),
    )

    return booking


def to_iso_utc(value: Optional[datetime]) -> Optional[str]:
    # Stored times are naive UTC; mark them so the browser converts correctly
    return f"{value.isoformat()}Z" if value else None


# =========================================================
# BILLING HISTORY
# Every booking a customer made, with its bill: service charge, the extra
# parts the partner added, what was paid and the payment reference.
# =========================================================

# Declined, expired and unanswered requests never produced a bill
BILLABLE_STATUSES = ("ACCEPTED", "IN_PROGRESS", "COMPLETED")


@router.get("/billing/{customer_identifier}")
def get_billing_history(
    customer_identifier: str,
    partner_id: Optional[str] = None,
    db: Session = Depends(get_db),
    caller: User = Depends(require_user)
):
    user = resolve_customer(db, customer_identifier)

    if not user:
        raise HTTPException(
            status_code=404,
            detail="Customer not found"
        )

    if user.id != caller.id and not is_admin(caller):
        raise HTTPException(
            status_code=403,
            detail="You can only see your own bills."
        )

    filters = [Booking.user_id == user.id]

    # Only the work done by one partner, e.g. from the chat with them
    if partner_id:
        partner_uuid = parse_uuid(partner_id)

        if not partner_uuid:
            return []

        filters.append(Booking.partner_id == partner_uuid)

    return build_bills(db, filters)


@router.get("/partner-billing/{partner_identifier}")
def get_partner_billing(
    partner_identifier: str,
    customer_id: Optional[str] = None,
    db: Session = Depends(get_db),
    caller: User = Depends(require_user)
):
    """
    A partner's jobs with what they earned from each one. Pass customer_id
    to show only the jobs done for one customer (from the chat with them).
    """
    partner_uuid = parse_uuid(partner_identifier)
    partner = resolve_partner(db, partner_uuid) if partner_uuid else None

    if not partner:
        raise HTTPException(
            status_code=404,
            detail="Partner not found"
        )

    if not owns_partner(caller, partner) and not is_admin(caller):
        raise HTTPException(
            status_code=403,
            detail="You can only see your own earnings."
        )

    filters = [Booking.partner_id == partner.id]

    if customer_id:
        customer = resolve_customer(db, customer_id)

        if not customer:
            return []

        filters.append(Booking.user_id == customer.id)

    return build_bills(db, filters)


def build_bills(db: Session, filters: list) -> list:
    PartnerUser = aliased(User)
    CustomerUser = aliased(User)

    rows = (
        db.query(
            Booking, BookingDetail, Service, Partner, PartnerUser, CustomerUser
        )
        .outerjoin(BookingDetail, BookingDetail.booking_id == Booking.id)
        .join(Service, Service.id == Booking.service_id)
        .join(Partner, Partner.id == Booking.partner_id)
        .join(PartnerUser, PartnerUser.id == Partner.user_id)
        .join(CustomerUser, CustomerUser.id == Booking.user_id)
        .filter(Booking.status.in_(BILLABLE_STATUSES), *filters)
        .order_by(Booking.booking_time.desc())
        .all()
    )

    booking_ids = [booking.id for booking, *_ in rows]

    charges_by_booking = {}

    if booking_ids:
        charges = (
            db.query(BookingExtraCharge)
            .filter(BookingExtraCharge.booking_id.in_(booking_ids))
            .order_by(BookingExtraCharge.created_at.asc())
            .all()
        )

        for charge in charges:
            charges_by_booking.setdefault(charge.booking_id, []).append({
                "item": charge.item,
                "amount": charge.amount,
                "status": charge.status,
                "photo_url": charge.photo_url
            })

    complaints = complaints_by_booking(db, booking_ids)

    recipients = {
        person.booking_id: person
        for person in (
            db.query(BookingRecipient)
            .filter(BookingRecipient.booking_id.in_(booking_ids))
            .all()
            if booking_ids else []
        )
    }

    bills = []

    for booking, detail, service, partner, partner_user, customer in rows:
        total = booking.total_amount or 0.0
        extra = detail.extra_amount if detail else 0.0

        # Paid bills use the split saved when the payment was verified;
        # others show what the split will be
        split = calculate_split(total, extra, booking_tax(detail))

        if detail and detail.partner_payout is not None:
            split.update({
                "trust_fee": detail.trust_fee,
                "commission": detail.commission_amount,
                "partner_payout": detail.partner_payout
            })

        bills.append({
            "booking_id": booking.id,
            "service_title": service.title,
            "partner_id": partner.id,
            "partner_name": partner_user.name,
            "partner_avatar": partner_user.avatar,
            "customer_name": customer.name,
            "customer_avatar": customer.avatar,
            "status": booking.status,
            "booking_time": to_iso_utc(booking.booking_time),
            "completed_at": to_iso_utc(detail.completed_at if detail else None),
            "service_price": split["service_price"],
            "trust_fee": split["trust_fee"],
            "commission_percent": split["commission_percent"],
            "commission": split["commission"],
            "partner_payout": split["partner_payout"],
            "extra_amount": extra,
            "extra_charges": charges_by_booking.get(booking.id, []),
            "repair_photo_url": detail.repair_photo_url if detail else None,
            # GST on top of everything above; 0 when none was charged
            "gst_percent": (detail.gst_percent if detail else None) or 0.0,
            "cgst": (detail.cgst_amount if detail else None) or 0.0,
            "sgst": (detail.sgst_amount if detail else None) or 0.0,
            "gstin": detail.gstin if detail else None,
            "total_amount": total,
            "payment_status": detail.payment_status if detail else "PENDING",
            "payment_method": (detail.payment_method if detail else None) or "ONLINE",
            "amount_paid": detail.amount_paid if detail else 0.0,
            "razorpay_payment_id": detail.razorpay_payment_id if detail else None,
            "paid_at": to_iso_utc(detail.paid_at if detail else None),
            "complaint": complaints.get(booking.id),
            "booked_for": (
                {
                    "name": recipients[booking.id].name,
                    "relation": recipients[booking.id].relation
                }
                if booking.id in recipients else None
            )
        })

    return bills


def require_order_party(db: Session, caller: User, data: BookingSync) -> None:
    """
    Both the customer's and the partner's device push the same order as it
    moves along, so either may call this - but nobody else, or a stranger
    could rewrite the status, the bill or the rating on someone's job.
    """
    if has_permission(caller, "bookings"):
        return

    customer = resolve_customer(db, data.customer_id)

    if customer and customer.id == caller.id:
        return

    partner_uuid = parse_uuid(data.partner_id) if data.partner_id else None
    partner = resolve_partner(db, partner_uuid) if partner_uuid else None

    if partner and owns_partner(caller, partner):
        return

    raise HTTPException(
        status_code=403,
        detail="This booking isn't yours."
    )


@router.post("/sync")
def sync_booking(
    data: BookingSync,
    db: Session = Depends(get_db),
    caller: User = Depends(require_user)
):
    require_order_party(db, caller, data)

    try:
        booking = apply_sync(db, data, caller)
        db.commit()
    except IntegrityError:
        # Both devices synced a new order at the same moment; the other
        # request created it, so apply this update to that record
        db.rollback()
        booking = apply_sync(db, data, caller)
        db.commit()

    return {
        "booking_id": booking.id,
        "status": booking.status
    }
