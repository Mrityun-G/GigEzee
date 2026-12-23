"""
Admin portal: requests no partner nearby took. Staff see who is free farther
away and link one of them to the customer (app/job_requests.py).
"""

from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app import audit, job_requests
from app.admin_common import iso, money, number, user_brief
from app.authz import require_admin, require_permission
from app.database import get_db
from app.job_requests import ARRANGING, CannotSend, PartnerBusy, RequestClosed
from app.models.job_request import JobRequest
from app.models.service import Service
from app.models.user import User
from app.presence import is_present


router = APIRouter(prefix="/admin/job-requests", tags=["Admin dashboard"])

# Shown for one request, the best choices first
MAX_PARTNERS = 30

ENDED_MESSAGES = {
    "TAKEN": "This request already has a partner.",
    "WITHDRAWN": "The customer cancelled this request.",
    "EXPIRED": "This request has closed.",
}


def request_row(request: JobRequest, customer: Optional[User]) -> dict:
    # Emptied once a request ends; these are all still waiting
    order = request.live_order or {}

    return {
        "id": request.order_id,
        "service": order.get("serviceTitle"),
        "customer": user_brief(customer),
        "booked_for": order.get("bookedFor"),
        "address": order.get("area"),
        "scheduled_at": iso(request.scheduled_at),
        "duration_minutes": request.job_minutes,
        "total_amount": money(order.get("totalAmount")),
        "created_at": iso(request.created_at),
        "closes_at": iso(request.expires_at),
    }


def waiting_request(db: Session, order_id: str, lock: bool = False) -> JobRequest:
    request = job_requests.locked(db, order_id) if lock else db.get(JobRequest, order_id)

    if request is None:
        raise HTTPException(status_code=404, detail="Request not found")

    if request.status != ARRANGING:
        raise ended("TAKEN" if request.status == "ACCEPTED" else request.status)

    return request


def ended(status: str) -> HTTPException:
    return HTTPException(
        status_code=409, detail=ENDED_MESSAGES.get(status, "This request isn't waiting for staff.")
    )


@router.get("")
def list_waiting(
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Everyone waiting for staff to find a partner, the earliest visit first."""
    rows = (
        db.query(JobRequest, User)
        .join(User, User.id == JobRequest.user_id)
        .filter(JobRequest.status == ARRANGING)
        .order_by(JobRequest.scheduled_at, JobRequest.created_at)
        .limit(200)
        .all()
    )

    return {"items": [request_row(request, user) for request, user in rows]}


@router.get("/{order_id}")
def request_detail(
    order_id: str,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """One request, and the partners who could do it."""
    request = waiting_request(db, order_id)
    choices = job_requests.partners_to_arrange(db, request)
    # What the partners nearby said when it was sent to them
    answers = {offer.partner_id: offer.status for offer in job_requests.offers_of(db, order_id)}

    partners = []

    for partner, km in choices[:MAX_PARTNERS]:
        user = db.get(User, partner.user_id)
        partners.append({
            "id": partner.id,
            "name": user.name,
            "phone": user.phone,
            "avatar": user.avatar,
            "present": is_present(partner),
            "distance_km": round(km, 1) if km is not None else None,
            "travels_km": partner.service_radius_km,
            "rating": round(number(partner.rating), 2),
            "verified": bool(partner.is_verified),
            "answer": {"DECLINED": "DECLINED", "CLOSED": "NO_ANSWER"}.get(answers.get(partner.id)),
        })

    return {
        **request_row(request, db.get(User, request.user_id)),
        "partners": partners,
        "partners_total": len(choices),
    }


class Assign(BaseModel):
    partner_id: UUID


@router.post("/{order_id}/assign")
def assign_partner(
    order_id: str,
    data: Assign,
    admin: User = Depends(require_permission("bookings")),
    db: Session = Depends(get_db),
):
    """Link a partner to the customer. It becomes an accepted booking."""
    request = waiting_request(db, order_id, lock=True)
    choice = next(iter(job_requests.partners_to_arrange(db, request, data.partner_id)), None)

    if choice is None:
        raise HTTPException(
            status_code=409, detail="This partner isn't free for this job any more. Please choose another."
        )

    partner, km = choice
    name = db.get(User, partner.user_id).name or "partner"

    # Saved with the booking, or not at all
    audit.record(
        db, admin, "job_request.assign", "job_request", order_id,
        f"Linked {name} to a {request.live_order['serviceTitle']} request",
        {"partner_id": partner.id, "distance_km": round(km, 1) if km is not None else None},
    )

    try:
        job_requests.accept(db, request, partner, by_staff=True, km=km)
    except RequestClosed as closed:
        raise ended(closed.status)
    except PartnerBusy:
        raise HTTPException(status_code=409, detail=f"{name} already has a job at that time.")
    except CannotSend:
        raise HTTPException(
            status_code=503, detail="Couldn't link them just now. Nothing was changed; please try again."
        )

    job_requests.tell_both(db, request, partner)

    return {"status": request.status, "partner_id": partner.id}


class Close(BaseModel):
    note: Optional[str] = Field(default=None, max_length=500)


@router.post("/{order_id}/close")
def close_request(
    order_id: str,
    data: Close,
    admin: User = Depends(require_permission("bookings")),
    db: Session = Depends(get_db),
):
    """Nobody can go: end the request and tell the customer."""
    request = waiting_request(db, order_id, lock=True)
    note = (data.note or "").strip()

    audit.record(
        db, admin, "job_request.close", "job_request", order_id,
        f"Closed a {request.live_order['serviceTitle']} request without a partner" + (f": {note}" if note else ""),
    )

    try:
        job_requests.give_up(db, request)
    except CannotSend:
        raise HTTPException(status_code=503, detail="Couldn't close it just now. Please try again.")

    return {"status": request.status}
