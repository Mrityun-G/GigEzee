"""
The job on the day: arrival code, start, completion code, evidence and
notes. Used by the customer and partner apps for bookings in server
verification mode (booking_details.verification_mode = SERVER).

    partner  POST /jobs/{order}/arrival/request    "I have arrived"
    customer POST /jobs/{order}/arrival/code       show my arrival code
    partner  POST /jobs/{order}/arrival/verify     enter the customer's code
    partner  POST /jobs/{order}/evidence           before/during/after photos
    partner  POST /jobs/{order}/evidence/upload-link
                                                   where to send a big video
    both     GET  /jobs/{order}/evidence           the files, by short-lived link
    uploader PATCH/DELETE /jobs/{order}/evidence/{id}
                                                   relabel or take back a file
                                                   while its stage is open
    partner  POST /jobs/{order}/start              needs arrival + before photos
    partner  POST /jobs/{order}/completion/request needs after photos + notes
    customer POST /jobs/{order}/completion/code    show my completion code
    partner  POST /jobs/{order}/completion/verify  enter the customer's code

The backend writes each verified step to the live Firebase order, so both
phones move on together. Codes never reach Firebase, logs or staff.
"""

import json
import secrets
import uuid
from datetime import datetime, timedelta
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from app import evidence_store, lifecycle, messaging, otp
from app.app_config import setting
from app.authz import client_ip, require_user
from app.database import get_db
from app.models.booking import Booking
from app.models.booking_detail import BookingDetail, BookingExtraCharge
from app.models.dispute import CATEGORIES, DisputeHistory, PartnerComplaint
from app.models.escalation import Complaint
from app.models.evidence import (
    AFTER, BEFORE, CATEGORIES as EVIDENCE_CATEGORIES, COMPLAINT, DURING,
    PENDING_REVIEW, STAGE_FOLDERS, ServiceEvidence,
)
from app.models.partner import Partner
from app.models.service import Service
from app.models.user import User
from app.models.verification import ARRIVAL, COMPLETION

router = APIRouter(tags=["Job verification"])

CUSTOMER = "CUSTOMER"
PARTNER = "PARTNER"

# Files one person can add to one stage of one booking
MAX_FILES_PER_STAGE = 30

NO_STORE = {"Cache-Control": "no-store", "Pragma": "no-cache"}


class Job:
    """Everything an endpoint needs about the booking and the caller."""

    def __init__(self, booking, detail, report, partner, partner_user, customer, service, role, caller):
        self.booking = booking
        self.detail = detail
        self.report = report
        self.partner = partner
        self.partner_user = partner_user
        self.customer = customer
        self.service = service
        self.role = role
        self.caller = caller

    @property
    def service_title(self) -> str:
        return self.service.title if self.service else "your service"

    def actor(self, request: Optional[Request]) -> otp.Actor:
        return otp.Actor(
            user_id=self.caller.id,
            role=self.role,
            email=None,
            ip=client_ip(request),
        )


def load_job(db: Session, order_id: str, caller: User, lock: bool = False) -> Job:
    query = db.query(BookingDetail).filter(BookingDetail.firebase_order_id == order_id)

    if lock:
        query = query.with_for_update()

    detail = query.first()
    booking = db.get(Booking, detail.booking_id) if detail else None

    if not detail or not booking:
        raise HTTPException(
            status_code=404,
            detail="This booking hasn't reached the server yet. Please try again in a moment.",
        )

    partner = db.get(Partner, booking.partner_id)
    partner_user = db.get(User, partner.user_id) if partner else None
    customer = db.get(User, booking.user_id)

    if booking.user_id == caller.id:
        role = CUSTOMER
    elif partner is not None and partner.user_id == caller.id:
        role = PARTNER
    else:
        # Staff use the admin portal for bookings; nobody else sees this one
        raise HTTPException(status_code=403, detail="This booking isn't yours.")

    report = lifecycle.report_for(db, booking.id)

    return Job(booking, detail, report, partner, partner_user, customer,
               db.get(Service, booking.service_id), role, caller)


def need(job: Job, role: str) -> None:
    if job.role != role:
        who = "the partner" if role == PARTNER else "the customer"
        raise HTTPException(status_code=403, detail=f"Only {who} on this booking can do this.")


def need_server_mode(job: Job) -> None:
    if not lifecycle.is_server_mode(job.detail):
        raise HTTPException(
            status_code=409,
            detail="This booking uses the app's own codes. Update the app to use server codes.",
        )


def otp_failure(db: Session, error: otp.OtpError) -> HTTPException:
    # The attempt (and any lock) is saved even though the request fails
    db.commit()
    return HTTPException(status_code=error.status_code, detail={"code": error.outcome, "message": error.message})


def evidence_counts(db: Session, booking_id) -> dict:
    rows = (
        db.query(ServiceEvidence.stage, func.count(ServiceEvidence.id))
        .filter(
            ServiceEvidence.booking_id == booking_id,
            ServiceEvidence.uploader_role == PARTNER,
            # A file the partner took back doesn't count towards the minimum
            ServiceEvidence.withdrawn_at.is_(None),
        )
        .group_by(ServiceEvidence.stage)
        .all()
    )
    counts = {stage: int(count) for stage, count in rows}
    return {stage: counts.get(stage, 0) for stage in (BEFORE, DURING, AFTER)}


def pending_extras(db: Session, booking_id) -> bool:
    return db.query(BookingExtraCharge.id).filter(
        BookingExtraCharge.booking_id == booking_id,
        BookingExtraCharge.status == "PENDING",
    ).first() is not None


def state(db: Session, job: Job) -> dict:
    report = job.report
    counts = evidence_counts(db, job.booking.id)
    min_before = int(setting("evidence_min_before"))
    min_after = int(setting("evidence_min_after"))
    started = report.started_at is not None

    return {
        "booking_id": job.booking.id,
        "mode": job.detail.verification_mode or "APP",
        "status": job.booking.status,
        "lifecycle_status": job.detail.lifecycle_status,
        "role": job.role,
        "arrival": {
            "requested_at": lifecycle.stamp(report.arrival_requested_at),
            "verified_at": lifecycle.stamp(report.arrival_verified_at),
            "code_expires_at": lifecycle.stamp(otp.live_code_expiry(db, job.booking.id, ARRIVAL)),
        },
        "started_at": lifecycle.stamp(report.started_at),
        "completion": {
            "requested_at": lifecycle.stamp(report.completion_requested_at),
            "verified_at": lifecycle.stamp(report.completion_verified_at),
            "code_expires_at": lifecycle.stamp(otp.live_code_expiry(db, job.booking.id, COMPLETION)),
        },
        "evidence": counts,
        "requirements": {"before": min_before, "after": min_after},
        "notes": {
            "problem_description": report.problem_description,
            "inspection_notes": report.inspection_notes,
            "completion_notes": report.completion_notes,
        },
        "can_start": (
            report.arrival_verified_at is not None and not started
            and counts[BEFORE] >= min_before
        ),
        "can_request_completion": (
            started and report.completion_verified_at is None
            and counts[AFTER] >= min_after
        ),
        "sms_available": messaging.sms_on(),
        "under_investigation": bool(report.under_investigation),
    }


@router.get("/jobs/{order_id}/verification")
def verification_state(order_id: str, caller: User = Depends(require_user), db: Session = Depends(get_db)):
    job = load_job(db, order_id, caller)
    db.commit()
    return state(db, job)


# ---------------------------------------------------------
# Arrival
# ---------------------------------------------------------

def arrival_open(job: Job) -> None:
    if job.booking.status != "ACCEPTED":
        raise HTTPException(status_code=409, detail="Arrival can be confirmed once the partner has accepted the job and before work starts.")

    if job.report.arrival_verified_at is not None:
        raise HTTPException(status_code=409, detail="Arrival is already verified.")


@router.post("/jobs/{order_id}/arrival/request")
def request_arrival(
    order_id: str,
    request: Request,
    caller: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    """The partner is at the door. The customer gets an arrival code."""
    job = load_job(db, order_id, caller, lock=True)
    need(job, PARTNER)
    need_server_mode(job)
    arrival_open(job)

    now = datetime.utcnow()
    job.report.arrival_requested_at = now
    sent_by_sms = False

    # With SMS on, the code goes to the customer's registered phone now.
    # Without it, the customer's app shows a code when they open it.
    if messaging.sms_on() and job.customer and job.customer.phone:
        try:
            row, code = otp.issue(db, job.booking.id, ARRIVAL, job.actor(request), ["sms"])
        except otp.OtpError as error:
            raise otp_failure(db, error)

        status = messaging.send_sms(
            db, "arrival_otp", job.customer.phone,
            {"code": code, "service": job.service_title, "minutes": int(setting("otp_expiry_minutes"))},
            user_id=job.customer.id, booking_id=job.booking.id,
        )
        del code
        sent_by_sms = status == "SENT"

    messaging.notify(
        db, job.customer, "member",
        "Your partner has arrived",
        f"{job.partner_user.name if job.partner_user else 'Your partner'} is at your door for "
        f"{job.service_title}. "
        + ("Your arrival code was sent by SMS." if sent_by_sms else "Open the booking to see your arrival code."),
        screen="tracking", tab="requests", booking_id=job.booking.id,
    )

    db.commit()

    live = lifecycle.write_live_order(order_id, {
        "arrivalRequestedAt": lifecycle.stamp(now),
        "serviceStatus": "at_door",
    })

    return {**state(db, job), "sent_by_sms": sent_by_sms, "live_updated": live}


@router.post("/jobs/{order_id}/arrival/code")
def show_arrival_code(
    order_id: str,
    request: Request,
    caller: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    """The customer's own arrival code, shown once on their screen."""
    job = load_job(db, order_id, caller, lock=True)
    need(job, CUSTOMER)
    need_server_mode(job)
    arrival_open(job)

    try:
        row, code = otp.issue(db, job.booking.id, ARRIVAL, job.actor(request), ["app"])
    except otp.OtpError as error:
        raise otp_failure(db, error)

    db.commit()

    return Response_json({"code": code, "expires_at": lifecycle.stamp(row.expires_at)})


class CodeInput(BaseModel):
    code: str = Field(min_length=4, max_length=12)


@router.post("/jobs/{order_id}/arrival/verify")
def verify_arrival(
    order_id: str,
    data: CodeInput,
    request: Request,
    caller: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    job = load_job(db, order_id, caller, lock=True)
    need(job, PARTNER)
    need_server_mode(job)
    arrival_open(job)

    try:
        otp.verify(db, job.booking.id, ARRIVAL, data.code, job.actor(request))
    except otp.OtpError as error:
        raise otp_failure(db, error)

    now = datetime.utcnow()
    job.report.arrival_verified_at = now
    job.report.arrival_verified_by = job.partner.id
    job.report.arrival_requested_at = job.report.arrival_requested_at or now

    lifecycle.refresh(db, job.booking, job.detail, "OTP", actor_user_id=caller.id, actor_role=PARTNER,
                      reason="Arrival code verified")

    messaging.notify(
        db, job.customer, "member", "Arrival verified",
        f"{job.partner_user.name if job.partner_user else 'Your partner'} is checking the problem. "
        "Work starts once they've photographed it.",
        screen="tracking", tab="requests", booking_id=job.booking.id,
    )
    db.commit()

    live = lifecycle.write_live_order(order_id, {
        "verified/arrivalAt": lifecycle.stamp(now),
        "arrivedAt": lifecycle.stamp(now),
        "serviceStatus": "arrived",
        "etaMinutes": 0,
    })

    return {**state(db, job), "live_updated": live}


# ---------------------------------------------------------
# Notes
# ---------------------------------------------------------

class NotesInput(BaseModel):
    problem_description: Optional[str] = Field(default=None, max_length=2000)
    inspection_notes: Optional[str] = Field(default=None, max_length=2000)
    completion_notes: Optional[str] = Field(default=None, max_length=2000)


@router.post("/jobs/{order_id}/notes")
def save_notes(order_id: str, data: NotesInput, caller: User = Depends(require_user), db: Session = Depends(get_db)):
    """
    The customer describes the problem; the partner writes inspection and
    completion notes. Each can be changed only until its stage is over,
    so the record can't be rewritten after the fact.
    """
    job = load_job(db, order_id, caller, lock=True)
    report = job.report

    if job.role == CUSTOMER:
        if data.inspection_notes is not None or data.completion_notes is not None:
            raise HTTPException(status_code=403, detail="Only the partner writes job notes.")

        if data.problem_description is not None:
            if report.started_at is not None or job.booking.status in ("COMPLETED", "IN_PROGRESS"):
                raise HTTPException(status_code=409, detail="Work has started; add anything new to a complaint instead.")
            report.problem_description = data.problem_description.strip() or None
            report.problem_described_at = datetime.utcnow()
    else:
        if data.problem_description is not None:
            raise HTTPException(status_code=403, detail="The customer describes the problem.")

        if data.inspection_notes is not None:
            if report.started_at is not None:
                raise HTTPException(status_code=409, detail="Inspection notes are fixed once work starts.")
            report.inspection_notes = data.inspection_notes.strip() or None

        if data.completion_notes is not None:
            if report.completion_requested_at is not None:
                raise HTTPException(status_code=409, detail="Completion notes are fixed once completion is requested.")
            report.completion_notes = data.completion_notes.strip() or None

    db.commit()
    return state(db, job)


# ---------------------------------------------------------
# Start
# ---------------------------------------------------------

class StartInput(BaseModel):
    inspection_notes: Optional[str] = Field(default=None, max_length=2000)


@router.post("/jobs/{order_id}/start")
def start_work(
    order_id: str,
    data: StartInput,
    caller: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    job = load_job(db, order_id, caller, lock=True)
    need(job, PARTNER)
    need_server_mode(job)
    report = job.report

    if report.started_at is not None:
        return {**state(db, job), "live_updated": True}

    if report.arrival_verified_at is None:
        raise HTTPException(status_code=409, detail="Verify your arrival with the customer's code first.")

    if data.inspection_notes is not None and data.inspection_notes.strip():
        report.inspection_notes = data.inspection_notes.strip()

    if not report.inspection_notes:
        raise HTTPException(status_code=422, detail="Write a short note on what you found before starting.")

    before = evidence_counts(db, job.booking.id)[BEFORE]
    needed = int(setting("evidence_min_before"))

    if before < needed:
        raise HTTPException(
            status_code=409,
            detail=f"Add {needed - before} more before-service photo{'s' if needed - before != 1 else ''} of the problem first.",
        )

    now = datetime.utcnow()
    report.started_at = now
    job.booking.status = "IN_PROGRESS"
    job.detail.current_step = 4

    lifecycle.refresh(db, job.booking, job.detail, "EVIDENCE", actor_user_id=caller.id, actor_role=PARTNER,
                      reason="Before-service evidence uploaded; work started")

    messaging.notify(
        db, job.customer, "member", "Work has started",
        f"{job.partner_user.name if job.partner_user else 'Your partner'} has started {job.service_title}.",
        screen="tracking", tab="requests", booking_id=job.booking.id,
    )
    db.commit()

    live = lifecycle.write_live_order(order_id, {
        "verified/startedAt": lifecycle.stamp(now),
        "currentStep": 4,
        "serviceStatus": "in_progress",
        "startedAt": lifecycle.stamp(now),
        "etaMinutes": 0,
    })

    return {**state(db, job), "live_updated": live}


# ---------------------------------------------------------
# Completion
# ---------------------------------------------------------

def completion_open(job: Job) -> None:
    if job.report.started_at is None or job.booking.status != "IN_PROGRESS":
        raise HTTPException(status_code=409, detail="The work must be in progress first.")

    if job.report.completion_verified_at is not None:
        raise HTTPException(status_code=409, detail="Completion is already verified.")


class CompletionRequestInput(BaseModel):
    completion_notes: Optional[str] = Field(default=None, max_length=2000)


@router.post("/jobs/{order_id}/completion/request")
def request_completion(
    order_id: str,
    data: CompletionRequestInput,
    request: Request,
    caller: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    """The partner says the work is done. The customer gets a completion code."""
    job = load_job(db, order_id, caller, lock=True)
    need(job, PARTNER)
    need_server_mode(job)
    completion_open(job)
    report = job.report

    if data.completion_notes is not None and data.completion_notes.strip():
        if report.completion_requested_at is None:
            report.completion_notes = data.completion_notes.strip()

    if not report.completion_notes:
        raise HTTPException(status_code=422, detail="Write a short note on what you did first.")

    after = evidence_counts(db, job.booking.id)[AFTER]
    needed = int(setting("evidence_min_after"))

    if after < needed:
        raise HTTPException(
            status_code=409,
            detail=f"Add {needed - after} more after-service photo{'s' if needed - after != 1 else ''} of the finished work first.",
        )

    if pending_extras(db, job.booking.id):
        raise HTTPException(status_code=409, detail="The customer must approve or decline the extra parts cost first.")

    now = datetime.utcnow()
    first_request = report.completion_requested_at is None
    report.completion_requested_at = report.completion_requested_at or now
    sent_by_sms = False

    if messaging.sms_on() and job.customer and job.customer.phone:
        try:
            row, code = otp.issue(db, job.booking.id, COMPLETION, job.actor(request), ["sms"])
        except otp.OtpError as error:
            raise otp_failure(db, error)

        status = messaging.send_sms(
            db, "completion_otp", job.customer.phone,
            {"code": code, "service": job.service_title, "minutes": int(setting("otp_expiry_minutes"))},
            user_id=job.customer.id, booking_id=job.booking.id,
        )
        del code
        sent_by_sms = status == "SENT"

    if first_request:
        lifecycle.refresh(db, job.booking, job.detail, "OTP", actor_user_id=caller.id, actor_role=PARTNER,
                          reason="After-service evidence uploaded; completion requested")

    messaging.notify(
        db, job.customer, "member", "Is the work done?",
        f"{job.partner_user.name if job.partner_user else 'Your partner'} says {job.service_title} is finished. "
        "Check the work and the photos, then give them your completion code"
        + (" (sent by SMS)." if sent_by_sms else " from the booking screen."),
        screen="tracking", tab="requests", booking_id=job.booking.id,
    )
    db.commit()

    live = lifecycle.write_live_order(order_id, {
        "completionRequestedAt": lifecycle.stamp(report.completion_requested_at),
        "serviceStatus": "completion_requested",
    })

    return {**state(db, job), "sent_by_sms": sent_by_sms, "live_updated": live}


@router.post("/jobs/{order_id}/completion/code")
def show_completion_code(
    order_id: str,
    request: Request,
    caller: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    job = load_job(db, order_id, caller, lock=True)
    need(job, CUSTOMER)
    need_server_mode(job)
    completion_open(job)

    if job.report.completion_requested_at is None:
        raise HTTPException(status_code=409, detail="Your partner hasn't asked to finish the job yet.")

    try:
        row, code = otp.issue(db, job.booking.id, COMPLETION, job.actor(request), ["app"])
    except otp.OtpError as error:
        raise otp_failure(db, error)

    db.commit()

    return Response_json({"code": code, "expires_at": lifecycle.stamp(row.expires_at)})


@router.post("/jobs/{order_id}/completion/verify")
def verify_completion(
    order_id: str,
    data: CodeInput,
    request: Request,
    caller: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    job = load_job(db, order_id, caller, lock=True)
    need(job, PARTNER)
    need_server_mode(job)
    completion_open(job)

    if job.report.completion_requested_at is None:
        raise HTTPException(status_code=409, detail="Ask for completion first.")

    if pending_extras(db, job.booking.id):
        raise HTTPException(status_code=409, detail="The customer must approve or decline the extra parts cost first.")

    try:
        otp.verify(db, job.booking.id, COMPLETION, data.code, job.actor(request))
    except otp.OtpError as error:
        raise otp_failure(db, error)

    now = datetime.utcnow()
    complete_booking(db, job, now, caller.id, PARTNER, "Completion code verified by the customer")
    db.commit()

    live = write_completed(order_id, job, now)

    return {**state(db, job), "live_updated": live}


def complete_booking(db: Session, job: Job, now: datetime, actor_user_id, actor_role: str, reason: str,
                     actor_email: Optional[str] = None) -> None:
    job.report.completion_verified_at = now
    job.report.completion_verified_by = job.partner.id if job.partner else None
    job.report.customer_confirmed_at = now if actor_role == PARTNER else job.report.customer_confirmed_at
    job.booking.status = "COMPLETED"
    job.detail.current_step = 5
    job.detail.completed_at = job.detail.completed_at or now

    lifecycle.refresh(db, job.booking, job.detail, "OTP" if actor_role == PARTNER else "ADMIN",
                      actor_user_id=actor_user_id, actor_email=actor_email, actor_role=actor_role, reason=reason)

    cash = job.detail.payment_method == "CASH"

    messaging.notify(
        db, job.customer, "member",
        "Work complete" if cash else "Work complete · payment due",
        f"{job.service_title} is complete."
        + ("" if cash else f" Please pay ₹{job.booking.total_amount or 0:,.2f} in the app."),
        screen="tracking", tab="requests", booking_id=job.booking.id,
    )

    if job.partner_user is not None:
        messaging.notify(
            db, job.partner_user, "partner", "Job verified complete",
            f"The customer confirmed {job.service_title}."
            + ("" if cash else " You'll be told when they pay."),
            screen="partner", tab="jobs", booking_id=job.booking.id,
        )


def write_completed(order_id: str, job: Job, now: datetime) -> bool:
    fields = {
        "verified/completionAt": lifecycle.stamp(now),
        "currentStep": 5,
        "bookingStatus": "COMPLETED",
        "status": "COMPLETED",
        "serviceStatus": "completed",
        "completedAt": lifecycle.stamp(now),
    }

    if job.detail.payment_status != "PAID":
        fields["paymentStatus"] = "PENDING"

    return lifecycle.write_live_order(order_id, fields)


# ---------------------------------------------------------
# Evidence
# ---------------------------------------------------------

def evidence_window(job: Job, stage: str, db: Session) -> None:
    """Whether this person may add this kind of evidence right now."""
    report = job.report
    status = job.booking.status
    server = lifecycle.is_server_mode(job.detail)
    finished = status in ("COMPLETED", "CANCELLED", "DECLINED", "EXPIRED")

    if stage == COMPLAINT:
        has_complaint = (
            db.query(Complaint.id).filter(Complaint.booking_id == job.booking.id).first()
            if job.role == CUSTOMER else
            db.query(PartnerComplaint.id).filter(
                PartnerComplaint.booking_id == job.booking.id,
                PartnerComplaint.partner_id == job.partner.id,
            ).first()
        )
        if not has_complaint:
            raise HTTPException(status_code=409, detail="Raise a complaint about this booking first.")
        return

    if job.role == CUSTOMER:
        if stage != BEFORE or report.started_at is not None or status not in ("PENDING", "ACCEPTED"):
            raise HTTPException(status_code=403, detail="You can add photos of the problem before work starts.")
        return

    if finished or report.completion_verified_at is not None:
        raise HTTPException(status_code=409, detail="This job is finished. Add anything new to a complaint.")

    if stage == BEFORE:
        if server and report.arrival_verified_at is None:
            raise HTTPException(status_code=409, detail="Verify your arrival with the customer's code first.")
        if report.started_at is not None or status == "IN_PROGRESS":
            raise HTTPException(status_code=409, detail="Work has started; add these as during-service photos.")
        return

    # DURING and AFTER
    if server and report.started_at is None:
        raise HTTPException(status_code=409, detail="Start the work first.")

    if not server and status not in ("ACCEPTED", "IN_PROGRESS"):
        raise HTTPException(status_code=409, detail="This job isn't in progress.")

    if stage == DURING and report.completion_requested_at is not None:
        raise HTTPException(status_code=409, detail="Completion was requested; add these as after-service photos.")


def to_float(value: Optional[str], low: float, high: float) -> Optional[float]:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if low <= number <= high else None


def parse_captured(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    try:
        if value.isdigit():
            return datetime.utcfromtimestamp(int(value) / 1000)
        return datetime.fromisoformat(value.replace("Z", "+00:00")).replace(tzinfo=None)
    except (ValueError, OverflowError, OSError):
        return None


def store_evidence(
    db: Session,
    booking: Booking,
    uploader: User,
    uploader_role: str,
    stage: str,
    category: str,
    declared_type: str,
    data: bytes,
    notes: Optional[str] = None,
    latitude: Optional[float] = None,
    longitude: Optional[float] = None,
    accuracy: Optional[float] = None,
    captured_at: Optional[datetime] = None,
    complaint_id=None,
) -> ServiceEvidence:
    """Check, store and record one file. Shared with the admin portal."""
    try:
        content_type, file_type, extension = evidence_store.check_file(declared_type, data)
    except evidence_store.StorageError as error:
        raise HTTPException(status_code=400, detail=str(error))

    evidence_id = uuid.uuid4()
    backend = evidence_store.backend()
    path = f"{booking.id}/{STAGE_FOLDERS[stage]}/{evidence_id}-{secrets.token_hex(4)}.{extension}"

    now = datetime.utcnow()

    row = ServiceEvidence(
        id=evidence_id,
        booking_id=booking.id,
        customer_id=booking.user_id,
        partner_id=booking.partner_id,
        uploaded_by_user_id=uploader.id,
        uploader_role=uploader_role,
        stage=stage,
        category=category,
        storage_backend=backend,
        bucket=evidence_store.bucket_for(backend),
        storage_path=path,
        file_type=file_type,
        content_type=content_type,
        size_bytes=len(data),
        sha256=evidence_store.sha256(data),
        notes=(notes or "").strip()[:2000] or None,
        latitude=latitude,
        longitude=longitude,
        location_accuracy_m=accuracy,
        captured_at=captured_at,
        status=PENDING_REVIEW,
        complaint_id=complaint_id,
        retain_until=now + timedelta(days=setting("evidence_retention_days")),
        created_at=now,
    )
    db.add(row)
    db.flush()

    try:
        evidence_store.put(db, row, data)
    except evidence_store.StorageError as error:
        db.rollback()
        raise HTTPException(status_code=503, detail=str(error))

    report = lifecycle.report_for(db, booking.id)

    # New evidence needs a fresh look, even on a booking already reviewed
    if report.evidence_status in ("NONE", "APPROVED"):
        report.evidence_status = PENDING_REVIEW

    return row


class UploadLinkInput(BaseModel):
    content_type: str = Field(max_length=100)
    size: int = Field(gt=0)


def upload_link(booking: Booking, uploader: User, data: UploadLinkInput) -> dict:
    """
    {"direct": false} when the file should go through the API as usual.
    Shared with the admin portal.
    """
    content_type = data.content_type.split(";")[0].strip().lower()

    if content_type not in evidence_store.VIDEO_TYPES:
        raise HTTPException(status_code=400, detail="Only MP4, WebM or MOV videos can be sent this way.")

    if data.size > evidence_store.MAX_VIDEO_BYTES:
        raise HTTPException(status_code=400, detail="Videos can be up to 40 MB. Record a shorter clip.")

    try:
        link = evidence_store.upload_link(booking.id, uploader.id, content_type)
    except evidence_store.StorageError as error:
        raise HTTPException(status_code=503, detail=str(error))

    return {"direct": link is not None, **(link or {})}


async def evidence_bytes(booking: Booking, uploader: User, file: Optional[UploadFile],
                         upload_id: Optional[uuid.UUID]) -> tuple:
    """
    (declared type, bytes) of a file sent with the request, or of one sent
    to its upload link. Shared with the admin portal.
    """
    if (file is None) == (upload_id is None):
        raise HTTPException(status_code=422, detail="Choose a photo or video.")

    if file is not None:
        return file.content_type, await file.read(evidence_store.MAX_VIDEO_BYTES + 1)

    try:
        # What the file really is gets checked from its bytes, as always
        return "", await run_in_threadpool(evidence_store.claim_upload, booking.id, uploader.id, upload_id)
    except evidence_store.StorageError as error:
        raise HTTPException(status_code=409, detail=str(error))


def evidence_item(row: ServiceEvidence, with_link: bool = True, can_edit: bool = False) -> dict:
    return {
        "id": row.id,
        "stage": row.stage,
        "category": row.category,
        "file_type": row.file_type,
        "content_type": row.content_type,
        "size_bytes": row.size_bytes,
        "notes": row.notes,
        "uploader_role": row.uploader_role,
        "status": row.status,
        "review_note": row.review_note if row.status in ("REJECTED", "MORE_REQUESTED") else None,
        "has_location": row.latitude is not None,
        "captured_at": lifecycle.stamp(row.captured_at),
        "created_at": lifecycle.stamp(row.created_at),
        "edited": row.edited_at is not None,
        "purged": row.purged_at is not None,
        # Whether the caller may still relabel or take back this file
        "can_edit": can_edit,
        "url": evidence_store.signed_url(row) if with_link else None,
    }


# Complaint files and staff files are never changed by the apps
EDITABLE_STAGES = (BEFORE, DURING, AFTER)


def change_window(job: Job, row: ServiceEvidence, db: Session) -> None:
    """
    Whether the caller may relabel or take back this file now: only their
    own file, on a job stage that is still open, and only before staff
    have looked at it. Once work starts the before-work files are fixed;
    once the completion code is asked for, so are the rest.
    """
    if row.uploaded_by_user_id != job.caller.id:
        raise HTTPException(status_code=403, detail="Only the person who added this file can change it.")

    if row.withdrawn_at is not None or row.purged_at is not None:
        raise HTTPException(status_code=404, detail="This file has already been removed.")

    if row.stage not in EDITABLE_STAGES:
        raise HTTPException(status_code=409, detail="Files added to a complaint can't be changed.")

    if row.status != PENDING_REVIEW:
        raise HTTPException(status_code=409, detail="GigEzee has already reviewed this file, so it can't be changed.")

    try:
        evidence_window(job, row.stage, db)
    except HTTPException:
        raise HTTPException(status_code=409, detail="This part of the job is over, so its files can't be changed.")

    if row.stage in (DURING, AFTER) and job.report.completion_requested_at is not None:
        raise HTTPException(
            status_code=409,
            detail="You've asked for the completion code, so these files can't be changed.",
        )


def may_change(job: Job, row: ServiceEvidence, db: Session) -> bool:
    try:
        change_window(job, row, db)
    except HTTPException:
        return False
    return True


def own_evidence(db: Session, job: Job, evidence_id: str) -> ServiceEvidence:
    from app.admin_common import as_uuid

    key = as_uuid(evidence_id)
    row = db.get(ServiceEvidence, key) if key else None

    if row is None or row.booking_id != job.booking.id:
        raise HTTPException(status_code=404, detail="File not found")

    return row


def check_stage_has_room(job: Job, stage: str, caller: User, db: Session) -> None:
    already = db.query(func.count(ServiceEvidence.id)).filter(
        ServiceEvidence.booking_id == job.booking.id,
        ServiceEvidence.stage == stage,
        ServiceEvidence.uploaded_by_user_id == caller.id,
    ).scalar()

    if already >= MAX_FILES_PER_STAGE:
        raise HTTPException(status_code=429, detail="That's the most files one stage can hold.")


class JobUploadLinkInput(UploadLinkInput):
    stage: str = Field(pattern=r"^(BEFORE|DURING|AFTER|COMPLAINT)$")


@router.post("/jobs/{order_id}/evidence/upload-link")
def evidence_upload_link(
    order_id: str,
    data: JobUploadLinkInput,
    caller: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    """
    Where to send a video too big for the API. Send it there, then call
    POST /jobs/{order}/evidence with upload_id in place of the file.
    """
    job = load_job(db, order_id, caller)
    evidence_window(job, data.stage, db)
    check_stage_has_room(job, data.stage, caller, db)

    return upload_link(job.booking, caller, data)


@router.post("/jobs/{order_id}/evidence")
async def upload_evidence(
    order_id: str,
    background: BackgroundTasks,
    file: Optional[UploadFile] = File(default=None),
    upload_id: Optional[uuid.UUID] = Form(default=None),
    stage: str = Form(..., pattern=r"^(BEFORE|DURING|AFTER|COMPLAINT)$"),
    category: str = Form(..., min_length=2, max_length=40),
    notes: Optional[str] = Form(default=None, max_length=2000),
    latitude: Optional[str] = Form(default=None),
    longitude: Optional[str] = Form(default=None),
    accuracy: Optional[str] = Form(default=None),
    captured_at: Optional[str] = Form(default=None),
    caller: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    job = load_job(db, order_id, caller, lock=True)

    if category not in EVIDENCE_CATEGORIES[stage]:
        raise HTTPException(status_code=422, detail="Pick what this photo shows.")

    evidence_window(job, stage, db)

    check_stage_has_room(job, stage, caller, db)

    declared_type, data = await evidence_bytes(job.booking, caller, file, upload_id)

    complaint_id = None

    if stage == COMPLAINT and job.role == CUSTOMER:
        complaint = db.query(Complaint).filter(Complaint.booking_id == job.booking.id).first()
        complaint_id = complaint.id if complaint else None

    lat = to_float(latitude, -90, 90)
    lng = to_float(longitude, -180, 180)

    row = store_evidence(
        db, job.booking, caller, job.role, stage, category, declared_type, data,
        notes=notes,
        latitude=lat if lng is not None else None,
        longitude=lng if lat is not None else None,
        accuracy=to_float(accuracy, 0, 100000),
        captured_at=parse_captured(captured_at),
        complaint_id=complaint_id,
    )

    if stage == COMPLAINT:
        kind = "CUSTOMER" if job.role == CUSTOMER else "PARTNER"
        target = (
            complaint_id if job.role == CUSTOMER else
            db.query(PartnerComplaint.id).filter(PartnerComplaint.booking_id == job.booking.id,
                                                 PartnerComplaint.partner_id == job.partner.id).scalar()
        )
        if target:
            db.add(DisputeHistory(
                complaint_kind=kind, complaint_id=target, booking_id=job.booking.id,
                actor_type=job.role, actor_user_id=caller.id, action="EVIDENCE",
                note=f"Added a {row.file_type.lower()}",
            ))

    db.commit()

    if upload_id is not None:
        background.add_task(evidence_store.discard_upload, job.booking.id, caller.id, upload_id)

    return {"evidence": evidence_item(row, can_edit=may_change(job, row, db)), "state": state(db, job)}


@router.get("/jobs/{order_id}/evidence")
def list_evidence(order_id: str, caller: User = Depends(require_user), db: Session = Depends(get_db)):
    """The booking's evidence for its customer and partner (not files taken back)."""
    job = load_job(db, order_id, caller)
    rows = (
        db.query(ServiceEvidence)
        .filter(ServiceEvidence.booking_id == job.booking.id, ServiceEvidence.withdrawn_at.is_(None))
        .order_by(ServiceEvidence.created_at.asc())
        .all()
    )
    db.commit()

    return {
        "items": [evidence_item(row, can_edit=may_change(job, row, db)) for row in rows],
        "state": state(db, job),
    }


class EvidenceEdit(BaseModel):
    category: Optional[str] = Field(default=None, min_length=2, max_length=40)
    notes: Optional[str] = Field(default=None, max_length=2000)


@router.patch("/jobs/{order_id}/evidence/{evidence_id}")
def edit_evidence(
    order_id: str,
    evidence_id: str,
    data: EvidenceEdit,
    caller: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    """The uploader changes what a file shows or its note. The file itself never changes."""
    job = load_job(db, order_id, caller, lock=True)
    row = own_evidence(db, job, evidence_id)
    change_window(job, row, db)

    if data.category is not None and data.category not in EVIDENCE_CATEGORIES[row.stage]:
        raise HTTPException(status_code=422, detail="Pick what this photo shows.")

    changed = False

    if data.category is not None and data.category != row.category:
        row.category = data.category
        changed = True

    if data.notes is not None:
        notes = data.notes.strip()[:2000] or None
        if notes != row.notes:
            row.notes = notes
            changed = True

    if changed:
        row.edited_at = datetime.utcnow()

    db.commit()

    return {"evidence": evidence_item(row, can_edit=may_change(job, row, db)), "state": state(db, job)}


@router.delete("/jobs/{order_id}/evidence/{evidence_id}")
def withdraw_evidence(
    order_id: str,
    evidence_id: str,
    caller: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    """
    The uploader takes a file back (a blurred or wrong photo). It stops
    counting and showing in the apps; the file and its record are kept,
    and staff see it marked as removed.
    """
    job = load_job(db, order_id, caller, lock=True)
    row = own_evidence(db, job, evidence_id)
    change_window(job, row, db)

    row.withdrawn_at = datetime.utcnow()
    db.commit()

    return {"state": state(db, job)}


@router.get("/evidence/{evidence_id}/file")
def evidence_file(evidence_id: str, expires: int, sig: str, db: Session = Depends(get_db)):
    """A database-stored file, through a signed link that runs out in minutes."""
    from app.admin_common import as_uuid

    key = as_uuid(evidence_id)

    if key is None or not evidence_store.link_is_valid(key, expires, sig):
        raise HTTPException(status_code=403, detail="This link has expired.")

    row = db.get(ServiceEvidence, key)
    data = evidence_store.read_blob(db, row) if row is not None else None

    if data is None:
        raise HTTPException(status_code=404, detail="File not found")

    return Response(
        content=data,
        media_type=row.content_type,
        headers={"Cache-Control": "private, max-age=300", "X-Content-Type-Options": "nosniff"},
    )


# ---------------------------------------------------------
# Partner complaints
# ---------------------------------------------------------

class PartnerComplaintInput(BaseModel):
    category: str
    description: str = Field(min_length=5, max_length=2000)


@router.post("/jobs/{order_id}/partner-complaint")
def partner_complaint(
    order_id: str,
    data: PartnerComplaintInput,
    caller: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    job = load_job(db, order_id, caller)
    need(job, PARTNER)

    if data.category not in CATEGORIES:
        raise HTTPException(status_code=422, detail="Pick what the problem is about.")

    if job.booking.status == "PENDING":
        raise HTTPException(status_code=409, detail="Accept the job first.")

    existing = db.query(PartnerComplaint).filter(
        PartnerComplaint.booking_id == job.booking.id,
        PartnerComplaint.partner_id == job.partner.id,
    ).first()

    if existing:
        raise HTTPException(status_code=409, detail="You've already reported a problem with this job.")

    complaint = PartnerComplaint(
        booking_id=job.booking.id,
        partner_id=job.partner.id,
        customer_id=job.booking.user_id,
        category=data.category,
        description=data.description.strip(),
        priority="HIGH" if data.category in ("CUSTOMER_MISCONDUCT", "PAYMENT_ISSUE") else "NORMAL",
    )
    db.add(complaint)
    db.flush()

    db.add(DisputeHistory(
        complaint_kind="PARTNER", complaint_id=complaint.id, booking_id=job.booking.id,
        actor_type=PARTNER, actor_user_id=caller.id, action="CREATED", to_status="OPEN",
        note=f"{CATEGORIES[data.category]}: {complaint.description[:300]}",
    ))
    db.commit()

    return {
        "id": complaint.id,
        "category": complaint.category,
        "category_label": CATEGORIES[complaint.category],
        "status": complaint.status,
        "created_at": lifecycle.stamp(complaint.created_at),
    }


@router.get("/jobs/{order_id}/partner-complaint")
def get_partner_complaint(order_id: str, caller: User = Depends(require_user), db: Session = Depends(get_db)):
    job = load_job(db, order_id, caller)
    need(job, PARTNER)

    complaint = db.query(PartnerComplaint).filter(
        PartnerComplaint.booking_id == job.booking.id,
        PartnerComplaint.partner_id == job.partner.id,
    ).first()
    db.commit()

    if complaint is None:
        return None

    return {
        "id": complaint.id,
        "category": complaint.category,
        "category_label": CATEGORIES.get(complaint.category, complaint.category),
        "status": complaint.status,
        "resolution_notes": complaint.resolution_notes,
        "created_at": lifecycle.stamp(complaint.created_at),
        "closed_at": lifecycle.stamp(complaint.closed_at),
    }


@router.get("/complaint-categories")
def complaint_categories():
    return [{"value": key, "label": label} for key, label in CATEGORIES.items()]


def Response_json(body: dict) -> Response:
    """JSON that no browser, proxy or service worker may keep (it holds a code)."""
    return Response(content=json.dumps(body), media_type="application/json", headers=NO_STORE)
