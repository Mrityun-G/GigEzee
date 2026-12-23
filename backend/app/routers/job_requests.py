from datetime import datetime, timedelta
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app import job_requests, security_events
from app.app_config import setting
from app.authz import require_user
from app.database import get_db
from app.escalations import can_take_bookings
from app.job_requests import CannotSend, PartnerBusy, RequestClosed
from app.lifecycle import live_orders_available
from app.models.booking import Booking
from app.models.job_request import JobOffer, JobRequest
from app.models.partner import Partner
from app.models.service import Service
from app.models.user import User
from app.phone_numbers import mobile_digits
from app.routers.booking_sync import RECIPIENT_RELATIONS, RecipientSync, is_care_service


# =========================================================
# JOB REQUESTS
# The customer asks for a job; every partner nearby who can do it is
# offered it, and the first to accept gets it (app/job_requests.py). When
# nobody can, GigEzee staff arrange a partner (admin_job_requests.py).
# =========================================================

router = APIRouter(
    prefix="/job-requests",
    tags=["Job requests"]
)

# The booking screen offers the next 30 days
MAX_DAYS_AHEAD = 32

# Phone clocks drift a little
PAST_GRACE_MINUTES = 10

CLOSED_MESSAGES = {
    "TAKEN": "Another partner accepted this job first.",
    "EXPIRED": "This request has expired.",
    "ARRANGING": "This request has expired.",
    "WITHDRAWN": "The customer cancelled this request.",
}


class JobRequestCreate(BaseModel):
    service_id: UUID
    # Where the partner goes
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    area: str = Field(default="", max_length=300)
    # Epoch milliseconds, and the same time as the customer saw it
    scheduled_at: int = Field(gt=0, lt=10 ** 14)
    scheduled_label: str = Field(default="", max_length=100)
    # Care is booked by the hour
    duration_minutes: Optional[int] = Field(default=None, ge=60, le=12 * 60)
    booked_for: Optional[RecipientSync] = None
    # The total on the customer's screen; refused if the price has changed
    expected_total: float = Field(ge=0)


def unavailable() -> HTTPException:
    return HTTPException(
        status_code=503,
        detail="We couldn't reach the partners just now. Please try again in a moment."
    )


def alert_if_handed_over(background: BackgroundTasks, db: Session, job: JobRequest, before: str) -> None:
    """Tell staff once, when the request has just become theirs."""
    if before == job_requests.OPEN and job.status == job_requests.ARRANGING:
        background.add_task(job_requests.alert_staff, db.get_bind(), job.order_id)


def check_rate(db: Session, caller: User, request: Request) -> None:
    since = datetime.utcnow() - timedelta(hours=1)
    # Every accepted request is also a booking, so count those once
    recent = (
        db.query(JobRequest).filter(
            JobRequest.user_id == caller.id, JobRequest.created_at >= since,
            JobRequest.status != "ACCEPTED",
        ).count()
        + db.query(Booking).filter(Booking.user_id == caller.id, Booking.created_at >= since).count()
    )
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


@router.post("")
def create_job_request(
    data: JobRequestCreate,
    request: Request,
    background: BackgroundTasks,
    db: Session = Depends(get_db),
    caller: User = Depends(require_user)
):
    if mobile_digits(caller.phone) is None:
        raise HTTPException(
            status_code=409,
            detail="Please add your mobile number in Edit Profile before booking."
        )

    service = db.query(Service).filter(
        Service.id == data.service_id, Service.is_active == True  # noqa: E712
    ).first()

    if service is None:
        raise HTTPException(status_code=404, detail="This job isn't offered any more.")

    now = datetime.utcnow()
    scheduled_at = datetime(1970, 1, 1) + timedelta(milliseconds=data.scheduled_at)

    if not now - timedelta(minutes=PAST_GRACE_MINUTES) <= scheduled_at <= now + timedelta(days=MAX_DAYS_AHEAD):
        raise HTTPException(status_code=422, detail="Please pick another date and time.")

    person = None

    if data.booked_for is not None:
        if data.booked_for.relation.upper() not in RECIPIENT_RELATIONS:
            raise HTTPException(status_code=422, detail="Please say who the booking is for.")

        person = {**data.booked_for.model_dump(), "relation": data.booked_for.relation.upper()}

    duration = data.duration_minutes if is_care_service(service) else None
    bill = job_requests.bill_for(service, duration)

    if abs(bill["total"] - data.expected_total) > 0.01:
        raise HTTPException(
            status_code=409,
            detail="The price of this service has changed. Please go back and book again."
        )

    if not live_orders_available():
        raise unavailable()

    # One at a time: a double tap, or a second phone, waits here
    db.query(User.id).filter(User.id == caller.id).with_for_update().first()

    waiting = db.query(JobRequest.order_id).filter(
        JobRequest.user_id == caller.id, JobRequest.status.in_(job_requests.WAITING),
        JobRequest.expires_at > now
    ).first()

    if waiting:
        raise HTTPException(
            status_code=409,
            detail="You already have a request waiting for a partner. Please wait a moment or cancel it first."
        )

    check_rate(db, caller, request)

    partners = job_requests.nearby_partners(
        db, service, data.latitude, data.longitude, scheduled_at,
        duration or service.duration_minutes or job_requests.DEFAULT_JOB_MINUTES,
        # Nobody is left alone with a child unless their police check passed
        police_verified=bool(person and person["relation"] == "CHILD"),
        exclude_user_id=caller.id,
    )

    try:
        order = job_requests.send(
            db, caller, service, partners, bill,
            area=((person or {}).get("address") or data.area or "Nearby").strip(),
            lat=data.latitude, lng=data.longitude, scheduled_at=scheduled_at,
            scheduled_label=data.scheduled_label, duration_minutes=duration, booked_for=person,
        )
    except CannotSend:
        raise unavailable()

    if not partners:
        background.add_task(job_requests.alert_staff, db.get_bind(), order["orderId"])

    return {"order": order, "partners_notified": len(partners)}


def own_request(db: Session, order_id: str, caller: User) -> JobRequest:
    job = job_requests.locked(db, order_id)

    if job is None or job.user_id != caller.id:
        raise HTTPException(status_code=404, detail="Request not found")

    return job


@router.post("/{order_id}/cancel")
def cancel_job_request(
    order_id: str,
    db: Session = Depends(get_db),
    caller: User = Depends(require_user)
):
    job = own_request(db, order_id, caller)

    if job.status == "ACCEPTED":
        raise HTTPException(status_code=409, detail="A partner has already accepted this request.")

    if job.status in job_requests.WAITING:
        try:
            job_requests.close(db, job, job_requests.WITHDRAWN)
        except CannotSend:
            raise unavailable()

    return {"status": job.status}


@router.post("/{order_id}/expire")
def expire_job_request(
    order_id: str,
    background: BackgroundTasks,
    db: Session = Depends(get_db),
    caller: User = Depends(require_user)
):
    """The customer's phone saw the time run out. The server's clock decides;
    GigEzee staff then look for a partner farther away."""
    job = own_request(db, order_id, caller)

    if job.status == "OPEN" and job_requests.is_overdue(job, job_requests.ACCEPT_GRACE_SECONDS):
        try:
            job_requests.hand_to_staff(db, job)
        except CannotSend:
            raise unavailable()

        alert_if_handed_over(background, db, job, job_requests.OPEN)

    return {"status": job.status}


def offered_job(db: Session, order_id: str, caller: User):
    """(request, offer, partner) for a job this partner was offered."""
    partner = db.query(Partner).filter(Partner.user_id == caller.id).first()
    # Locked first, so the offer read next can't change under us
    job = job_requests.locked(db, order_id) if partner else None
    offer = db.get(JobOffer, (order_id, partner.id)) if job else None

    if offer is None:
        raise HTTPException(status_code=404, detail="Request not found")

    return job, offer, partner


@router.post("/{order_id}/accept")
def accept_job_request(
    order_id: str,
    db: Session = Depends(get_db),
    caller: User = Depends(require_user)
):
    job, _, partner = offered_job(db, order_id, caller)
    before = job.status

    if not can_take_bookings(partner):
        raise HTTPException(status_code=403, detail="Your account can't take jobs right now.")

    try:
        job_requests.accept(db, job, partner)
    except RequestClosed as closed:
        if before == job_requests.OPEN and closed.status == job_requests.ARRANGING:
            # Now, because background tasks don't run after an error
            job_requests.alert_staff(db.get_bind(), order_id)

        raise HTTPException(
            status_code=409,
            detail=CLOSED_MESSAGES.get(closed.status, "This request is no longer open.")
        )
    except PartnerBusy:
        raise HTTPException(
            status_code=409,
            detail="You already have a job at that time. Decline this request to avoid a double booking."
        )
    except CannotSend:
        raise HTTPException(
            status_code=503, detail="Couldn't accept the job just now. Please try again."
        )

    return {"status": "ACCEPTED", "order_id": order_id, "partner_id": partner.id}


@router.post("/{order_id}/decline")
def decline_job_request(
    order_id: str,
    background: BackgroundTasks,
    db: Session = Depends(get_db),
    caller: User = Depends(require_user)
):
    job, offer, _ = offered_job(db, order_id, caller)
    before = job.status

    try:
        job_requests.decline(db, job, offer)
    except CannotSend:
        raise HTTPException(
            status_code=503, detail="Couldn't decline the job just now. Please try again."
        )

    alert_if_handed_over(background, db, job, before)

    return {"status": offer.status}
