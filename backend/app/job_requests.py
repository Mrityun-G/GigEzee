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

When nobody nearby can take a job, or nobody accepts it in time, it goes to
GigEzee staff instead of ending (status ARRANGING). They see partners farther
away who are free, and link one to the customer
(app/routers/admin_job_requests.py).
"""

import logging
import math
import secrets
import string
import time
from datetime import datetime, timedelta
from typing import Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from app import authz, lifecycle, messaging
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
from app.presence import is_present, presence_cutoff
from app.tax import gst_in_force, gst_lines
from app.working_hours import works_at

logger = logging.getLogger(__name__)

# How long partners have to answer; the countdown on their screen
REQUEST_EXPIRY_SECONDS = 105

# A tap at the last second still counts by the time it reaches the server
ACCEPT_GRACE_SECONDS = 5

# How long staff can still arrange a partner after the time the customer
# asked for; then the request closes and the customer is told
ARRANGE_HOURS = 2

DEFAULT_JOB_MINUTES = 60

KM_PER_DEGREE_LAT = 111.0

HIDDEN_ADDRESS = "Address shown once you accept"

OPEN = "OPEN"
ARRANGING = "ARRANGING"
ACCEPTED = "ACCEPTED"
DECLINED = "DECLINED"
EXPIRED = "EXPIRED"
WITHDRAWN = "WITHDRAWN"
FAILED = "FAILED"

# The customer is still waiting for a partner
WAITING = (OPEN, ARRANGING)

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


def offering(db: Session, service: Service, police_verified: bool = False, exclude_user_id=None):
    """Partners who offer this service and may do this job, wherever they are."""
    query = (
        db.query(Partner)
        .join(PartnerService, PartnerService.partner_id == Partner.id)
        .filter(
            PartnerService.service_id == service.id,
            PartnerService.is_active == True,  # noqa: E712
        )
    )

    if police_verified or service.requires_police_verification:
        query = query.filter(Partner.police_verification_status == "VERIFIED")

    if exclude_user_id is not None:
        query = query.filter(Partner.user_id != exclude_user_id)

    return query


def is_free(db: Session, partner: Partner, start: datetime, minutes: int) -> bool:
    return (
        can_take_bookings(partner)
        and works_at(partner, start, minutes)
        and not is_busy(db, partner.id, start, minutes)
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

    query = offering(db, service, police_verified, exclude_user_id).filter(
        Partner.is_online == True,  # noqa: E712
        Partner.last_seen_at > presence_cutoff(),
        Partner.latitude.between(lat - d_lat, lat + d_lat),
        Partner.longitude.between(lng - d_lng, lng + d_lng),
    )

    found = {}

    for partner in query.all():
        km = haversine_km(lat, lng, partner.latitude, partner.longitude)

        if (
            km <= min(radius, partner.service_radius_km or radius)
            and is_free(db, partner, start, minutes)
        ):
            found[partner.id] = (partner, km)

    return sorted(found.values(), key=lambda row: (row[1], str(row[0].id)))


def visit_start(request: JobRequest) -> datetime:
    """When the partner would go: the time asked for, or now if that has passed."""
    return max(request.scheduled_at, datetime.utcnow())


def partners_to_arrange(db: Session, request: JobRequest, partner_id=None) -> list:
    """
    (partner, km) staff can link to this request: anyone free then who offers
    the job, at any distance. Online ones first, then the nearest; km is None
    for a partner whose location isn't known.
    """
    from app.routers.service import haversine_km

    person = (request.live_order or {}).get("bookedFor")
    start = visit_start(request)

    query = offering(
        db, db.get(Service, request.service_id),
        police_verified=bool(person and person["relation"] == "CHILD"),
        exclude_user_id=request.user_id,
    )

    if partner_id is not None:
        query = query.filter(Partner.id == partner_id)

    found = {}

    for partner in query.all():
        if is_free(db, partner, start, request.job_minutes):
            placed = None not in (partner.latitude, partner.longitude)
            found[partner.id] = (partner, haversine_km(
                request.latitude, request.longitude, partner.latitude, partner.longitude
            ) if placed else None)

    return sorted(found.values(), key=lambda row: (
        not is_present(row[0]), row[1] is None, row[1] or 0, str(row[0].id)
    ))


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


def build_offer(order: dict, service: Service, partner_id, km: Optional[float]) -> dict:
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
        "distance": f"{km:.1f} km" if km is not None else "",
        "etaMins": max(1, round((km or 0) / 22 * 60)),
        "area": rough_area(order["area"], typed=bool(person)),
        "scheduledAt": order["scheduledAt"],
        "scheduledLabel": order["scheduledLabel"],
        "createdAt": order["createdAt"],
        "expiresIn": REQUEST_EXPIRY_SECONDS,
    }


def arrange_until(scheduled_at: datetime) -> datetime:
    return max(scheduled_at, datetime.utcnow()) + timedelta(hours=ARRANGE_HOURS)


def send(db: Session, customer: User, service: Service, partners: list, bill: dict, *,
         area, lat, lng, scheduled_at, scheduled_label, duration_minutes, booked_for) -> dict:
    """Offer the job to `partners`, or hand it to staff when there are none.
    Returns the live order. Commits."""
    order_id = new_order_id()
    now = datetime.utcnow()

    order = build_order(
        order_id, customer, service, bill, area=area, lat=lat, lng=lng,
        scheduled_at=scheduled_at, scheduled_label=scheduled_label,
        duration_minutes=duration_minutes, booked_for=booked_for, created_ms=_to_ms(now),
    )

    if not partners:
        order["arranging"] = True

    request = JobRequest(
        order_id=order_id, user_id=customer.id, service_id=service.id,
        status=OPEN if partners else ARRANGING,
        latitude=lat, longitude=lng, scheduled_at=scheduled_at,
        job_minutes=duration_minutes or service.duration_minutes or DEFAULT_JOB_MINUTES,
        live_order=order, created_at=now,
        expires_at=(
            now + timedelta(seconds=REQUEST_EXPIRY_SECONDS) if partners else arrange_until(scheduled_at)
        ),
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
    stamp = {EXPIRED: "expiredAt", WITHDRAWN: "withdrawnAt"}[status]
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


def hand_to_staff(db: Session, request: JobRequest) -> None:
    """Nobody nearby took it: GigEzee staff look farther away, and the
    customer keeps waiting. Needs the lock; commits."""
    changes = {f"orders/{request.order_id}/arranging": True}

    for offer in offers_of(db, request.order_id):
        if offer.status == SENT:
            offer.status = CLOSED
            path = f"bookingRequests/{offer.partner_id}/{request.order_id}"
            changes[f"{path}/status"] = EXPIRED
            changes[f"{path}/bookingStatus"] = EXPIRED

    request.status = ARRANGING
    request.expires_at = arrange_until(request.scheduled_at)
    db.flush()

    try:
        publish(changes)
    except Exception as error:
        db.rollback()
        logger.exception("Job request %s couldn't be handed to staff", request.order_id)
        raise CannotSend() from error

    db.commit()


def give_up(db: Session, request: JobRequest) -> None:
    """Staff found nobody either. Needs the lock; commits."""
    customer_id, service_id = request.user_id, request.service_id
    order_id, visit = request.order_id, visit_text(request.scheduled_at)

    close(db, request, EXPIRED)

    try:
        title = db.get(Service, service_id).title
        messaging.notify(
            db, db.get(User, customer_id), "member", "No partner available",
            f"We couldn't find a partner for {title} on {visit}. Please try another time.",
            screen="home", tab="home",
            sms=("request_unfilled", {"service": title, "when": visit}),
        )
        db.commit()
    except Exception:
        db.rollback()
        logger.exception("Couldn't tell the customer that job request %s closed", order_id)


def visit_text(value: datetime) -> str:
    """A stored time as people in India read it: "24 Dec, 4:00 PM"."""
    local = value + timedelta(hours=5, minutes=30)
    return f"{local.day} {local:%b}, {local.hour % 12 or 12}:{local:%M %p}"


def accept(db: Session, request: JobRequest, partner: Partner, by_staff: bool = False,
           km: Optional[float] = None) -> bool:
    """
    Give the job to this partner, if it is still open. Needs the lock;
    commits. The booking, the customer's live order and everyone else's
    offer change together, or not at all. `by_staff` links a partner to a
    request staff are arranging. False when it was this partner's already.
    """
    from app.routers.booking_sync import BookingSync, apply_sync

    if request.status == ACCEPTED and request.accepted_partner_id == partner.id:
        return False  # their first tap got through; the answer was lost

    if request.status != (ARRANGING if by_staff else OPEN):
        raise RequestClosed(TAKEN if request.status == ACCEPTED else request.status)

    if not by_staff and is_overdue(request, ACCEPT_GRACE_SECONDS):
        hand_to_staff(db, request)
        raise RequestClosed(ARRANGING)

    # Two different jobs at the same hour can't both go to this partner
    db.query(Partner.id).filter(Partner.id == partner.id).with_for_update().first()

    start = visit_start(request) if by_staff else request.scheduled_at

    if is_busy(db, partner.id, start, request.job_minutes):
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

    if by_staff:
        taken.update(arranging=False, arrangedByStaff=True)

    changes = {f"orders/{request.order_id}/{key}": value for key, value in taken.items()}
    offers = offers_of(db, request.order_id)

    if by_staff:
        # They may never have been sent it, so the whole offer is written
        own = next((offer for offer in offers if offer.partner_id == partner.id), None)

        if own is None:
            own = JobOffer(order_id=request.order_id, partner_id=partner.id, distance_km=round(km or 0, 2))
            db.add(own)

        own.status = ACCEPTED
        own.answered_at = datetime.utcnow()
        offers = [offer for offer in offers if offer is not own]
        changes[f"bookingRequests/{partner.id}/{request.order_id}"] = {
            **build_offer(order, db.get(Service, request.service_id), partner.id, km),
            "status": ACCEPTED,
            "bookingStatus": ACCEPTED,
            "acceptedAt": now_ms,
            "arrangedByStaff": True,
        }

    for offer in offers:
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
    return True


def tell_both(db: Session, request: JobRequest, partner: Partner) -> None:
    """Staff linked them, so neither may have the app open: a notification
    and an SMS to each. Commits."""
    customer, owner = db.get(User, request.user_id), db.get(User, partner.user_id)
    title = db.get(Service, request.service_id).title
    visit = visit_text(request.scheduled_at)
    name = owner.name or "Your partner"

    try:
        messaging.notify(
            db, customer, "member", "We found you a partner",
            f"{name} will do your {title} job on {visit}. Their phone number is on the Requests screen.",
            screen="tracking", tab="requests",
            sms=("partner_arranged", {"partner": name, "service": title, "when": visit, "phone": owner.phone or ""}),
        )
        messaging.notify(
            db, owner, "partner", "GigEzee arranged a job for you",
            f"{title} on {visit}. Open it from the Jobs tab to see the customer's address and phone number.",
            screen="partner", tab="jobs",
            sms=("job_arranged", {"service": title, "when": visit}),
        )
        db.commit()
    except Exception:
        # The link itself is already saved
        db.rollback()
        logger.exception("Couldn't tell people about job request %s", request.order_id)


def alert_staff(bind, order_id: str) -> None:
    """Email and SMS the Super Admins that a request needs a partner. The
    admin portal shows it anyway; this reaches them when it isn't open. Run
    after the response, on its own connection."""
    if not (messaging.email_on() or messaging.sms_on()):
        return

    with Session(bind=bind) as db:
        request = db.get(JobRequest, order_id)

        if request is None or request.status != ARRANGING:
            return

        order = request.live_order
        params = {
            "service": order["serviceTitle"],
            "area": rough_area(order["area"], typed=bool(order.get("bookedFor"))),
            "when": visit_text(request.scheduled_at),
        }

        if params["area"] == HIDDEN_ADDRESS:
            params["area"] = "the customer"

        try:
            if messaging.email_on():
                for email in sorted(authz.ADMIN_EMAILS):
                    messaging.send_email(db, "partner_needed", email, params)

            if messaging.sms_on():
                for user in db.query(User).filter(
                    func.lower(User.email).in_(authz.ADMIN_EMAILS), User.email_verified.is_(True),
                    User.phone.isnot(None),
                ):
                    messaging.send_sms(db, "partner_needed", user.phone, params, user_id=user.id)

            db.commit()
        except Exception:
            db.rollback()
            logger.exception("Couldn't alert staff about job request %s", order_id)


def decline(db: Session, request: JobRequest, offer: JobOffer) -> None:
    """This partner doesn't want it. Needs the lock; commits. When nobody is
    left to answer, staff take over at once instead of waiting."""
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
        hand_to_staff(db, request)


def close_overdue(db: Session) -> int:
    """Hand requests nobody answered to staff when the customer closed the app
    (their phone normally asks for it), and end those staff couldn't arrange
    in time. Run by the background sweeper."""
    overdue = db.query(JobRequest.order_id).filter(
        JobRequest.status.in_(WAITING),
        JobRequest.expires_at < datetime.utcnow() - timedelta(minutes=1),
    ).all()
    count = 0

    for (order_id,) in overdue:
        try:
            request = locked(db, order_id)

            # Looked at again now that it's locked: somebody may have been faster
            if request is not None and request.status in WAITING and is_overdue(request):
                if request.status == OPEN:
                    hand_to_staff(db, request)
                    alert_staff(db.get_bind(), order_id)
                else:
                    give_up(db, request)
                count += 1
            else:
                db.rollback()
        except CannotSend:
            continue

    return count
