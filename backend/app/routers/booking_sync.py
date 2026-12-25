import logging
import math
import re

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, aliased
from typing import Literal, Optional, Union
from uuid import UUID
from datetime import datetime, timedelta

from app import lifecycle
from app.app_config import setting
from app.authz import has_permission, is_admin, owns_partner, require_user
from app.database import get_db
from app.models.booking import Booking
from app.models.booking_detail import (
    BookingDetail, BookingExtraCharge, BookingRecipient
)
from app.models.partner import Partner
from app.models.partner_service import PartnerService
from app.models.review import Review
from app.models.service import Service
from app.models.user import User
from app.routers.partner_service import resolve_partner
from app.routers.payment import calculate_split
from app.routers.escalations import complaints_by_booking
from app.tax import booking_tax, gst_in_force, gst_lines, tax_problem

logger = logging.getLogger(__name__)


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
    firebase_charge_id: str = Field(min_length=1, max_length=128)
    item: str = Field(max_length=200)
    amount: float = Field(ge=0, le=1_000_000)
    status: Literal["PENDING", "APPROVED", "DECLINED"] = "PENDING"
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


# Who is syncing, as far as the bill is concerned
CUSTOMER, PARTNER, STAFF, SERVER = "CUSTOMER", "PARTNER", "STAFF", "SERVER"

# Phone bookings: the customer answers extra parts on the phone menu, the
# server writes the answer to the live order and the partner's app is the
# only device that syncs it (see app/ivr/phone_bookings.py)
PHONE_SOURCE = "PHONE"

# Elder & Pets, Child Care: priced by the hour. Same test as the app's
# isCareService (src/lib/bookFor.js).
CARE_TITLE = re.compile(r"child|baby|nanny|sitter", re.IGNORECASE)

# Rupees of slack between the app's bill and the catalog, for rounding
PRICE_TOLERANCE = 1.0

# Statuses only the partner's side reports. A customer's phone mirrors them
# once the partner's own sync has recorded them, but can't set them first.
PARTNER_OWNED_STATUSES = ("ACCEPTED", "IN_PROGRESS", "DECLINED")

# Bookings whose live order the two phones still follow
LIVE_STATUSES = ("PENDING", "ACCEPTED", "IN_PROGRESS")

# How far in the past a customer may date a booking (phone clocks drift)
BACKDATE_MINUTES = 30


def is_care_service(service: Service) -> bool:
    return (service.tag or "").lower() == "care" or bool(CARE_TITLE.search(service.title or ""))


def lowest_bill(db: Session, service: Service, partner: Partner, duration_minutes: Optional[int]) -> float:
    """
    The least a booking of this service with this partner can cost before
    GST: the lower of the catalog price and the partner's own price,
    pro rata for the hours booked on care services (as the app's
    priceForHours does), plus the trust fee.
    """
    prices = [float(service.price or 0)]
    offer = db.query(PartnerService).filter(
        PartnerService.partner_id == partner.id,
        PartnerService.service_id == service.id
    ).first()

    if offer is not None and offer.price_override is not None:
        prices.append(float(offer.price_override))

    price = min(prices)

    if duration_minutes and is_care_service(service):
        price = math.floor(price * duration_minutes / (service.duration_minutes or 60) + 0.5)

    return price + setting("trust_fee")


def device_booking_time(proposed: Optional[datetime], fallback: Optional[datetime] = None) -> Optional[datetime]:
    """
    A booking time a phone sent. A booking can't be dated well into the
    past: a backdated "accepted" job would look overdue at once and the
    sweeper would penalise its partner for it. The live order's time can be
    written by the customer's phone, so this holds for the partner's sync
    too. Too old gives `fallback` (now for a new booking, the time already
    recorded for an existing one).
    """
    if proposed is None:
        return fallback

    earliest = datetime.utcnow() - timedelta(minutes=BACKDATE_MINUTES)

    if proposed < earliest:
        return fallback if fallback is not None else datetime.utcnow()

    return proposed


def check_customer_may_book(db: Session, caller: User, partner: Partner, request=None) -> None:
    """A customer's own new booking: rate cap, and a partner who can take it."""
    from app import security_events
    from app.escalations import can_take_bookings

    since = datetime.utcnow() - timedelta(hours=1)
    recent = db.query(Booking).filter(Booking.user_id == caller.id, Booking.created_at >= since).count()
    cap = int(setting("max_bookings_per_hour"))

    if recent >= cap:
        security_events.record(
            "booking.rate_exceeded", security_events.WARNING, request=request, user=caller,
            summary=f"Tried to make more than {cap} bookings in an hour",
            details={"bookings_last_hour": recent, "cap": cap},
        )
        raise HTTPException(
            status_code=429,
            detail="You've made a lot of bookings in the last hour. Please wait a while before booking again.",
        )

    if not can_take_bookings(partner):
        raise HTTPException(
            status_code=409,
            detail="This partner can't take bookings right now. Please choose another partner.",
        )


def create_booking_record(db: Session, data: BookingSync, caller: Optional[User] = None, request=None):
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

    # The app works the bill out; the server makes sure it isn't below what
    # the service costs. Phone bookings (no caller) are priced by the server.
    if caller is not None:
        taxable = (data.total_amount or 0.0) - (data.cgst or 0.0) - (data.sgst or 0.0)
        floor = lowest_bill(db, service, partner, data.duration_minutes)

        if taxable + PRICE_TOLERANCE < floor:
            logger.warning(
                "Booking %s refused: bill %.2f below the catalog %.2f",
                data.firebase_order_id, taxable, floor
            )
            raise HTTPException(
                status_code=409,
                detail="The price of this service has changed. Please go back and book again."
            )

    booking_time = (
        parse_timestamp(data.scheduled_at)
        or parse_timestamp(data.created_at)
        or datetime.utcnow()
    )
    status = booking_status_for(data)

    # The customer's own phone recording their booking. Accepting, starting
    # or declining is the partner's to report: a booking the customer
    # records always starts as a request, whatever status it claims, and
    # can't be backdated. Otherwise anyone could plant "accepted" jobs on a
    # partner that the sweeper would penalise them for not starting.
    if caller is not None:
        booking_time = device_booking_time(booking_time, datetime.utcnow())

    if caller is not None and user.id == caller.id and not has_permission(caller, "bookings"):
        check_customer_may_book(db, caller, partner, request)

        if status in PARTNER_OWNED_STATUSES:
            status = "PENDING"

    booking = Booking(
        user_id=user.id,
        partner_id=partner.id,
        service_id=service.id,
        booking_time=booking_time,
        status=status,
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


ANSWERED = ("APPROVED", "DECLINED")


def sync_extra_charges(
    db: Session, booking: Booking, data: BookingSync, role: str = SERVER,
    detail: Optional[BookingDetail] = None
) -> float:
    """
    Extra parts, with who may do what: the partner adds a part and sets its
    price, the customer approves or declines it, and an answer is final.
    Neither side can change the other's part of it by syncing.
    """
    adds_parts = role in (PARTNER, STAFF, SERVER)
    answers = role in (CUSTOMER, STAFF, SERVER) or (
        role == PARTNER and detail is not None and detail.source == PHONE_SOURCE
    )

    for charge in data.extra_charges:
        record = db.query(BookingExtraCharge).filter(
            BookingExtraCharge.booking_id == booking.id,
            BookingExtraCharge.firebase_charge_id == charge.firebase_charge_id
        ).first()

        if not record:
            # Customers never add parts to their own bill
            if not adds_parts:
                continue

            record = BookingExtraCharge(
                booking_id=booking.id,
                firebase_charge_id=charge.firebase_charge_id,
                status="PENDING"
            )
            db.add(record)
            record.item = charge.item
            record.amount = charge.amount
            record.created_at = parse_timestamp(charge.created_at)

        elif record.status in ANSWERED:
            # The customer's answer stands, at the price they answered
            record.photo_url = record.photo_url or photo_link(charge.photo_url)
            continue

        elif adds_parts:
            # Still waiting for the customer: the partner may correct it
            record.item = charge.item
            record.amount = charge.amount

        if answers and charge.status in ANSWERED:
            record.status = charge.status
            record.responded_at = parse_timestamp(charge.responded_at) or datetime.utcnow()

        record.photo_url = photo_link(charge.photo_url) or record.photo_url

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


def sync_review(db: Session, booking: Booking, data: BookingSync, role: str = SERVER):
    # Same rules as POST /reviews: completed bookings only, one review each.
    # The partner's app syncs the same order, rating included, but only the
    # customer's own sync may record it - otherwise a partner could rate
    # their own job. (Phone customers rate on the call; app/ivr records it.)
    if role not in (CUSTOMER, STAFF, SERVER):
        return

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


def sync_role(db: Session, caller: Optional[User], booking: Booking) -> str:
    """Which side of the booking this sync comes from."""
    if caller is None:
        return SERVER

    if booking.user_id == caller.id:
        return CUSTOMER

    partner = db.get(Partner, booking.partner_id)

    if partner is not None and owns_partner(caller, partner):
        return PARTNER

    # Only staff with the bookings permission get past require_order_party
    return STAFF


def apply_sync(db: Session, data: BookingSync, caller: Optional[User] = None, request=None) -> Booking:
    # Both phones sync the same order at once; the row lock makes the second
    # wait for the first, so a rating or an extra part is never added twice
    detail = db.query(BookingDetail).filter(
        BookingDetail.firebase_order_id == data.firebase_order_id
    ).with_for_update().first()

    is_new = detail is None

    if detail:
        booking = db.query(Booking).filter(
            Booking.id == detail.booking_id
        ).with_for_update().first()
    else:
        booking, detail = create_booking_record(db, data, caller, request)

    role = sync_role(db, caller, booking)

    # The bill as the server last recorded it, before this sync
    previous_total = booking.total_amount or 0.0
    previous_tax = booking_tax(detail)
    previous_extras = detail.extra_amount or 0.0

    # An app that uses server codes may say so after the first sync (the
    # partner's phone sometimes syncs first), but only before work starts
    if (
        detail.verification_mode is None
        and (data.verification_mode or "").upper() == lifecycle.SERVER_MODE
        and booking.status in ("PENDING", "ACCEPTED")
        and (data.current_step or 0) < 4
    ):
        detail.verification_mode = lifecycle.SERVER_MODE

    proposed_status = booking_status_for(data)

    # The customer's phone can't be first to say the partner accepted,
    # started or declined (see PARTNER_OWNED_STATUSES); it keeps whatever
    # the partner's own sync recorded
    if (
        role == CUSTOMER
        and proposed_status in PARTNER_OWNED_STATUSES
        and proposed_status != booking.status
    ):
        proposed_status = booking.status

    booking.status = allowed_status(db, booking, detail, proposed_status)

    scheduled_at = parse_timestamp(data.scheduled_at)

    if scheduled_at and role in (CUSTOMER, PARTNER):
        scheduled_at = device_booking_time(scheduled_at)

    if scheduled_at:
        booking.booking_time = scheduled_at

    # A paid bill is final; its total can't be changed afterwards. The
    # device's GST is still checked (rate fixed at booking, amounts add up).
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

    # The hours are what the bill was checked against (lowest_bill), so they
    # are fixed when the booking is first recorded, like the booked amount
    if is_new:
        detail.duration_minutes = data.duration_minutes

    sync_recipient(db, booking, data)
    detail.repair_photo_url = (
        photo_link(data.repair_photo_url) or detail.repair_photo_url
    )
    detail.extra_amount = sync_extra_charges(db, booking, data, role, detail)

    # After the first sync the bill only moves when an extra part is
    # approved: the booked amount (fixed when it was recorded) plus every
    # approved part, with GST at the booking's rate on top. The server
    # works that out itself, exactly as the app does, so a device can't
    # lower or raise what the customer is charged.
    if not is_new and previous_total > 0 and detail.payment_status != "PAID":
        booked = max(previous_total - previous_tax - previous_extras, 0.0)
        bill = gst_lines(booked + detail.extra_amount, detail.gst_percent or 0.0)

        if data.total_amount is not None and abs(bill["total"] - data.total_amount) > 0.01:
            logger.warning(
                "Booking %s: device sent total %.2f, server bill is %.2f (%s sync); keeping the server's",
                data.firebase_order_id, data.total_amount, bill["total"], role
            )

        booking.total_amount = bill["total"]
        detail.cgst_amount = bill["cgst"]
        detail.sgst_amount = bill["sgst"]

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

    sync_review(db, booking, data, role)

    lifecycle.refresh(
        db, booking, detail, "SYNC",
        actor_user_id=caller.id if caller else None,
        actor_role=(
            "CUSTOMER" if caller and caller.id == booking.user_id
            else "PARTNER" if caller else None
        ),
    )

    return booking


def restore_live_hours(db: Session, data: BookingSync, booking: Booking) -> None:
    """
    Put the booked hours back on the live order when a device's copy differs.
    The partner's app shows the hours from there, so a customer who raised
    them would otherwise get work they didn't pay for.
    """
    detail = db.get(BookingDetail, booking.id)

    if booking.status not in LIVE_STATUSES or data.duration_minutes == detail.duration_minutes:
        return

    logger.warning(
        "Booking %s: device sent %s minutes, %s were booked; keeping the booked time",
        data.firebase_order_id, data.duration_minutes, detail.duration_minutes
    )
    lifecycle.write_live_order(data.firebase_order_id, {"durationMinutes": detail.duration_minutes})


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
            # Both people on the bill already know it; the complaint photo
            # upload (POST /jobs/{order id}/evidence) needs it
            "firebase_order_id": detail.firebase_order_id if detail else None,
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

    A booking the server already has is checked against the customer and
    partner it was recorded with. The ids in the request only count for a
    new booking: anyone can type their own id into a sync of someone
    else's order.
    """
    if has_permission(caller, "bookings"):
        return

    detail = db.query(BookingDetail).filter(
        BookingDetail.firebase_order_id == data.firebase_order_id
    ).first()
    booking = db.get(Booking, detail.booking_id) if detail else None

    if booking is not None:
        if booking.user_id == caller.id:
            return

        partner = db.get(Partner, booking.partner_id)

        if partner is not None and owns_partner(caller, partner):
            return

        raise HTTPException(
            status_code=403,
            detail="This booking isn't yours."
        )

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
    request: Request,
    db: Session = Depends(get_db),
    caller: User = Depends(require_user)
):
    require_order_party(db, caller, data)

    try:
        booking = apply_sync(db, data, caller, request)
        db.commit()
    except IntegrityError:
        # Both devices synced a new order at the same moment; the other
        # request created it, so apply this update to that record
        db.rollback()
        booking = apply_sync(db, data, caller, request)
        db.commit()

    restore_live_hours(db, data, booking)

    return {
        "booking_id": booking.id,
        "status": booking.status
    }
