"""
Sending a customer's job to every nearby partner; the first to accept gets it.

The customer picks a job, never a partner. The server finds the partners who
are online with the app open, offer that service, are free at that time and
are within job_radius_km, and puts an offer in front of each of them. Whoever
accepts first is linked to the customer; everyone else's offer closes.

The phones only ask. Who is offered a job, what it costs and who got it are
decided here, with the request's row locked, so two partners can't both win.
The live database is written by the server alone:

    orders/<order id>                   the job; has no partner until accepted
    bookingRequests/<partner>/<order>   one partner's offer

Until a partner accepts, their offer leaves out the customer's phone number
and exact address (the privacy policy promises that).
"""

import logging
import math
import secrets
import string
import time
from datetime import datetime, timedelta
from typing import Optional

from sqlalchemy.orm import Session

from app import lifecycle, messaging
from app.app_config import setting
from app.escalations import can_take_bookings
from app.firebase_rtdb import rtdb
from app.models.booking import Booking
from app.models.booking_detail import BookingDetail
from app.models.job_request import JobOffer, JobRequest
from app.models.partner import Partner
from app.models.partner_service import PartnerService
from app.models.service import Service
from app.models.user import User
from app.presence import presence_cutoff
from app.tax import gst_in_force, gst_lines
from app.working_hours import works_at

logger = logging.getLogger(__name__)

# How long partners have to answer; the countdown on their screen
REQUEST_EXPIRY_SECONDS = 105

# A tap at the last second still counts by the time it reaches the server
ACCEPT_GRACE_SECONDS = 5

DEFAULT_JOB_MINUTES = 60

KM_PER_DEGREE_LAT = 111.0

HIDDEN_ADDRESS = "Address shown once you accept"

OPEN = "OPEN"
ACCEPTED = "ACCEPTED"
DECLINED = "DECLINED"
EXPIRED = "EXPIRED"
WITHDRAWN = "WITHDRAWN"
FAILED = "FAILED"

SENT = "SENT"
TAKEN = "TAKEN"
CLOSED = "CLOSED"


class RequestClosed(Exception):
    """The request is no longer open; `status` says how it ended."""

    def __init__(self, status: str):
        super().__init__(status)
        self.status = status


class PartnerBusy(Exception):
    """The partner already has a job at that time."""


class CannotSend(Exception):
    """The live database couldn't be updated; nothing was changed."""


def _now_ms() -> int:
    return int(time.time() * 1000)


def _to_ms(value: datetime) -> int:
    # Stored times are naive UTC
    return int((value - datetime(1970, 1, 1)).total_seconds() * 1000)


def new_order_id() -> str:
    alphabet = string.ascii_letters + string.digits
    return "J" + "".join(secrets.choice(alphabet) for _ in range(19))


def publish(changes: dict) -> None:
    """Write several places in the live database at once: all or none."""
    rtdb("/").update(changes)


# ---------------------------------------------------------
# Who gets the job offered
# ---------------------------------------------------------

def is_busy(db: Session, partner_id, start: datetime, minutes: int) -> bool:
    """Whether the partner has an accepted job overlapping this time."""
    end = start + timedelta(minutes=minutes)

    rows = (
        db.query(Booking.booking_time, BookingDetail.duration_minutes, Service.duration_minutes)
        .join(Service, Service.id == Booking.service_id)
        .outerjoin(BookingDetail, BookingDetail.booking_id == Booking.id)
        .filter(
            Booking.partner_id == partner_id,
            Booking.status.in_(("ACCEPTED", "IN_PROGRESS")),
            Booking.booking_time >= start - timedelta(days=1),
            Booking.booking_time < end,
        )
        .all()
    )

    return any(
        booked + timedelta(minutes=own or usual or DEFAULT_JOB_MINUTES) > start
        for booked, own, usual in rows
    )


def nearby_partners(
    db: Session, service: Service, lat: float, lng: float,
    start: datetime, minutes: int, police_verified: bool = False, exclude_user_id=None,
) -> list:
    """
    (partner, km) for everyone who can take this job, nearest first: within
    job_radius_km, or closer if the partner chose a shorter service radius.
    """
    from app.routers.service import haversine_km

    radius = setting("job_radius_km")
    d_lat = radius / KM_PER_DEGREE_LAT
    d_lng = radius / max(KM_PER_DEGREE_LAT * math.cos(math.radians(lat)), 1e-6)

    query = (
        db.query(Partner)
        .join(PartnerService, PartnerService.partner_id == Partner.id)
        .filter(
            PartnerService.service_id == service.id,
            PartnerService.is_active == True,  # noqa: E712
            Partner.is_online == True,  # noqa: E712
            Partner.last_seen_at > presence_cutoff(),
            Partner.latitude.between(lat - d_lat, lat + d_lat),
            Partner.longitude.between(lng - d_lng, lng + d_lng),
        )
    )

    if police_verified or service.requires_police_verification:
        query = query.filter(Partner.police_verification_status == "VERIFIED")

    if exclude_user_id is not None:
        query = query.filter(Partner.user_id != exclude_user_id)

    found = {}

    for partner in query.all():
        km = haversine_km(lat, lng, partner.latitude, partner.longitude)

        if (
            km <= min(radius, partner.service_radius_km or radius)
            and can_take_bookings(partner)
            and works_at(partner, start, minutes)
            and not is_busy(db, partner.id, start, minutes)
        ):
            found[partner.id] = (partner, km)

    return sorted(found.values(), key=lambda row: (row[1], str(row[0].id)))


# ---------------------------------------------------------
# Sending it out
# ---------------------------------------------------------

def price_for(service: Service, duration_minutes: Optional[int]) -> float:
    """The catalog price, pro rata for care booked by the hour (as the app's
    priceForHours). No partner is chosen yet, so a partner's own price
    doesn't apply; they see what they'd earn before accepting."""
    from app.routers.booking_sync import is_care_service

    price = float(service.price or 0)

    if duration_minutes and is_care_service(service):
        return math.floor(price * duration_minutes / (service.duration_minutes or 60) + 0.5)

    return price


def bill_for(service: Service, duration_minutes: Optional[int]) -> dict:
    price = price_for(service, duration_minutes)
    trust_fee = setting("trust_fee")
    percent, gstin = gst_in_force()

    return {
        "price": price, "trust_fee": trust_fee, "percent": percent, "gstin": gstin,
        **gst_lines(price + trust_fee, percent),
    }


def rough_area(address: Optional[str], typed: bool) -> str:
    """What a partner sees before accepting. A place picked on the map is an
    area name already; a typed address loses its door number and street."""
    text = (address or "").strip()

    if not typed:
        return text or "Nearby"

    parts = [part.strip() for part in text.split(",") if part.strip()]
    return ", ".join(parts[-2:]) if len(parts) >= 4 else HIDDEN_ADDRESS


def build_order(order_id, customer, service, bill, *, area, lat, lng, scheduled_at,
                scheduled_label, duration_minutes, booked_for, created_ms) -> dict:
    """The live order, in the shape the apps read. Partner details are added
    by accept(); the codes come from the server (app/otp.py)."""
    return {
        "orderId": order_id,
        "requestId": order_id,
        # Sent to everyone nearby: the server, not the phones, closes it
        "broadcast": True,
        "customerId": str(customer.id),
        "customerUid": customer.firebase_uid,
        "customerName": customer.name or "GigEzee Customer",
        "customerAvatar": customer.avatar or "",
        "customerPhone": customer.phone or "",
        "bookedFor": booked_for,
        "durationMinutes": duration_minutes,
        "serviceId": str(service.id),
        "serviceTitle": service.title,
        "category": service.tag or "Home Services",
        "totalAmount": bill["total"],
        "baseAmount": bill["taxable"],
        "servicePrice": bill["price"],
        "trustFee": bill["trust_fee"],
        "gstPercent": bill["percent"],
        "cgst": bill["cgst"],
        "sgst": bill["sgst"],
        "gstin": bill["gstin"],
        "totalPaid": 0,
        "paymentStatus": "PENDING",
        "bookingStatus": "PENDING",
        "status": "PENDING",
        "serviceStatus": "pending",
        "currentStep": 1,
        "otpMode": "server",
        "etaMinutes": 12,
        "area": area,
        "customerLat": lat,
        "customerLng": lng,
        "scheduledAt": _to_ms(scheduled_at),
        "scheduledLabel": scheduled_label,
        "createdAt": created_ms,
        "expiresIn": REQUEST_EXPIRY_SECONDS,
    }


def build_offer(order: dict, service: Service, partner_id, km: float) -> dict:
    """One partner's view of the job before anyone has accepted it."""
    person = order.get("bookedFor")

    return {
        "status": "PENDING",
        "bookingStatus": "PENDING",
        "paymentStatus": "PENDING",
        "broadcast": True,
        "orderId": order["orderId"],
        "partnerId": str(partner_id),
        "customerId": order["customerId"],
        # Lets the customer save their rating here after the job
        "customerFirebaseUid": order["customerUid"],
        "customerName": (order["customerName"].split() or ["Customer"])[0],
        "customerRating": 5,
        "bookedFor": (
            {"relation": person["relation"], "age": person.get("age")} if person else None
        ),
        "durationMinutes": order["durationMinutes"],
        "serviceId": order["serviceId"],
        "serviceTitle": order["serviceTitle"],
        "serviceDescription": service.description or "",
        "category": order["category"],
        "payout": order["totalAmount"],
        "servicePrice": order["servicePrice"],
        "distance": f"{km:.1f} km",
        "etaMins": max(1, round(km / 22 * 60)),
        "area": rough_area(order["area"], typed=bool(person)),
        "scheduledAt": order["scheduledAt"],
        "scheduledLabel": order["scheduledLabel"],
        "createdAt": order["createdAt"],
        "expiresIn": REQUEST_EXPIRY_SECONDS,
    }


def send(db: Session, customer: User, service: Service, partners: list, bill: dict, *,
         area, lat, lng, scheduled_at, scheduled_label, duration_minutes, booked_for) -> dict:
    """Offer the job to `partners` and return the live order. Commits."""
    order_id = new_order_id()
    now = datetime.utcnow()

    order = build_order(
        order_id, customer, service, bill, area=area, lat=lat, lng=lng,
        scheduled_at=scheduled_at, scheduled_label=scheduled_label,
        duration_minutes=duration_minutes, booked_for=booked_for, created_ms=_to_ms(now),
    )

    request = JobRequest(
        order_id=order_id, user_id=customer.id, service_id=service.id, status=OPEN,
        latitude=lat, longitude=lng, scheduled_at=scheduled_at,
        job_minutes=duration_minutes or service.duration_minutes or DEFAULT_JOB_MINUTES,
        live_order=order, created_at=now,
        expires_at=now + timedelta(seconds=REQUEST_EXPIRY_SECONDS),
    )
    db.add(request)
    db.flush()

    changes = {f"orders/{order_id}": order}

    for partner, km in partners:
        db.add(JobOffer(order_id=order_id, partner_id=partner.id, distance_km=round(km, 2)))
        changes[f"bookingRequests/{partner.id}/{order_id}"] = build_offer(order, service, partner.id, km)

    # Saved before any partner can see it, so an instant accept finds it
    db.commit()

    try:
        publish(changes)
    except Exception as error:
        logger.exception("Job request %s couldn't be sent", order_id)
        _finish(request, FAILED)
        db.commit()
        raise CannotSend() from error

    try:
        for partner, km in partners:
            messaging.notify(
                db, db.get(User, partner.user_id), "partner", "New job nearby",
                f"{service.title}, {km:.1f} km away. The first partner to accept gets it.",
                screen="partner", tab="jobs",
            )
        db.commit()
    except Exception:
        # The offer itself is already on their screens
        db.rollback()
        logger.exception("Couldn't add notifications for job request %s", order_id)

    return order


# ---------------------------------------------------------
# Closing it
# ---------------------------------------------------------

def locked(db: Session, order_id: str) -> Optional[JobRequest]:
    """The request, held until this transaction ends: accepts, cancels and
    expiry of the same job happen strictly one after another."""
    return (
        db.query(JobRequest)
        .filter(JobRequest.order_id == order_id)
        .populate_existing()
        .with_for_update()
        .first()
    )


def offers_of(db: Session, order_id: str) -> list:
    return db.query(JobOffer).filter(JobOffer.order_id == order_id).populate_existing().all()


def _finish(request: JobRequest, status: str) -> None:
    request.status = status
    request.closed_at = datetime.utcnow()
    request.live_order = None
    # Roughly where demand was, no longer whose door
    request.latitude = round(request.latitude, 2)
    request.longitude = round(request.longitude, 2)


def is_overdue(request: JobRequest, grace: int = 0) -> bool:
    return datetime.utcnow() >= request.expires_at + timedelta(seconds=grace)


def close(db: Session, request: JobRequest, status: str) -> None:
    """End an open request with nobody taking it. Needs the lock; commits."""
    stamp = {EXPIRED: "expiredAt", WITHDRAWN: "withdrawnAt", DECLINED: "declinedAt"}[status]
    now_ms = _now_ms()
    changes = {
        f"orders/{request.order_id}/status": status,
        f"orders/{request.order_id}/bookingStatus": status,
        f"orders/{request.order_id}/{stamp}": now_ms,
    }

    for offer in offers_of(db, request.order_id):
        if offer.status == SENT:
            offer.status = CLOSED
            path = f"bookingRequests/{offer.partner_id}/{request.order_id}"
            changes[f"{path}/status"] = status
            changes[f"{path}/bookingStatus"] = status

    _finish(request, status)
    db.flush()

    try:
        publish(changes)
    except Exception as error:
        db.rollback()
        logger.exception("Job request %s couldn't be closed", request.order_id)
        raise CannotSend() from error

    db.commit()


def accept(db: Session, request: JobRequest, partner: Partner) -> None:
    """
    Give the job to this partner, if it is still open. Needs the lock;
    commits. The booking, the customer's live order and everyone else's
    offer change together, or not at all.
    """
    from app.routers.booking_sync import BookingSync, apply_sync

    if request.status == ACCEPTED and request.accepted_partner_id == partner.id:
        return  # their first tap got through; the answer was lost

    if request.status != OPEN:
        raise RequestClosed(TAKEN if request.status == ACCEPTED else request.status)

    if is_overdue(request, ACCEPT_GRACE_SECONDS):
        close(db, request, EXPIRED)
        raise RequestClosed(EXPIRED)

    # Two different jobs at the same hour can't both go to this partner
    db.query(Partner.id).filter(Partner.id == partner.id).with_for_update().first()

    if is_busy(db, partner.id, request.scheduled_at, request.job_minutes):
        raise PartnerBusy()

    order = request.live_order
    owner = db.get(User, partner.user_id)
    now_ms = _now_ms()
    person = order.get("bookedFor")

    booking = apply_sync(db, BookingSync(
        firebase_order_id=request.order_id,
        customer_id=str(request.user_id),
        partner_id=str(partner.id),
        service_id=str(request.service_id),
        booking_status=ACCEPTED,
        current_step=3,
        address=order["area"],
        latitude=order["customerLat"],
        longitude=order["customerLng"],
        total_amount=order["totalAmount"],
        gst_percent=order["gstPercent"],
        cgst=order["cgst"],
        sgst=order["sgst"],
        payment_status="PENDING",
        scheduled_at=order["scheduledAt"],
        duration_minutes=order.get("durationMinutes"),
        booked_for=person,
        created_at=order["createdAt"],
        accepted_at=now_ms,
        verification_mode=lifecycle.SERVER_MODE,
    ))

    taken = {
        "partnerId": str(partner.id),
        "helperName": owner.name or "GigEzee Partner",
        "helperAvatar": owner.avatar or "",
        "helperRating": float(partner.rating or 0),
        "helperPhone": owner.phone or "",
        "helperVehicle": partner.vehicle or "",
        "helperVehicleNumber": partner.vehicle_number or "",
        "helperVerified": bool(partner.is_verified),
        "helperPoliceVerified": partner.police_verification_status == "VERIFIED",
        "status": ACCEPTED,
        "bookingStatus": ACCEPTED,
        "serviceStatus": "en_route",
        "currentStep": 3,
        "acceptedAt": now_ms,
    }
    changes = {f"orders/{request.order_id}/{key}": value for key, value in taken.items()}

    for offer in offers_of(db, request.order_id):
        path = f"bookingRequests/{offer.partner_id}/{request.order_id}"

        if offer.partner_id == partner.id:
            offer.status = ACCEPTED
            offer.answered_at = datetime.utcnow()
            changes[f"{path}/status"] = ACCEPTED
            changes[f"{path}/bookingStatus"] = ACCEPTED
            changes[f"{path}/acceptedAt"] = now_ms
        elif offer.status == SENT:
            offer.status = TAKEN
            changes[f"{path}/status"] = TAKEN
            changes[f"{path}/bookingStatus"] = TAKEN

    request.accepted_partner_id = partner.id
    _finish(request, ACCEPTED)
    db.flush()

    try:
        publish(changes)
    except Exception as error:
        db.rollback()
        logger.exception("Job request %s couldn't be given to a partner", request.order_id)
        raise CannotSend() from error

    db.commit()
    logger.info("Job request %s went to partner %s (booking %s)", request.order_id, partner.id, booking.id)


def decline(db: Session, request: JobRequest, offer: JobOffer) -> None:
    """This partner doesn't want it. Needs the lock; commits. When nobody is
    left to answer, the customer is told at once instead of waiting."""
    if request.status != OPEN or offer.status != SENT:
        return

    offer.status = DECLINED
    offer.answered_at = datetime.utcnow()
    db.flush()

    path = f"bookingRequests/{offer.partner_id}/{request.order_id}"

    try:
        publish({f"{path}/status": DECLINED, f"{path}/bookingStatus": DECLINED})
    except Exception as error:
        db.rollback()
        raise CannotSend() from error

    if any(other.status == SENT for other in offers_of(db, request.order_id)):
        db.commit()
    else:
        close(db, request, DECLINED)


def close_overdue(db: Session) -> int:
    """Expire requests nobody answered whose customer closed the app (their
    phone normally asks for it). Run by the background sweeper."""
    overdue = db.query(JobRequest.order_id).filter(
        JobRequest.status == OPEN,
        JobRequest.expires_at < datetime.utcnow() - timedelta(minutes=1),
    ).all()
    count = 0

    for (order_id,) in overdue:
        try:
            request = locked(db, order_id)

            if request is not None and request.status == OPEN:
                close(db, request, EXPIRED)
                count += 1
            else:
                db.rollback()
        except CannotSend:
            continue

    return count
