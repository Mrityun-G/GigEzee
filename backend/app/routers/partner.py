from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Response
from sqlalchemy.orm import Session
from uuid import UUID
from typing import Optional
from urllib.parse import quote
from pydantic import BaseModel, Field
from datetime import datetime, timedelta

from app import audit
from app.auth import current_firebase_uid
from app.authz import (
    has_permission,
    is_admin,
    owns_partner,
    require_admin,
    require_own_partner,
    require_permission,
    require_user,
)
from app.database import get_db
from app.escalations import is_deactivated, is_suspended
from app.file_checks import read_checked, safe_file_name
from app.presence import is_present, mark_seen
from app.firebase_rtdb import link_partner_owner
from app.models.partner import Partner
from app.phone_numbers import mobile_digits
from app.models.user import User
from app.models.partner_document import ID_DOCUMENT_TYPES, PartnerDocument
from app.models.booking import Booking
from app.models.booking_detail import BookingDetail
from app.models.service import Service
from app.routers.partner_service import resolve_partner
from app.routers.payment import calculate_split
from app.schemas.partner import PartnerCreate, PartnerResponse
from app.tax import booking_tax
from app.working_hours import (
    clean_days_off,
    clean_working_hours,
    working_hours_fields,
)


router = APIRouter(
    prefix="/partners",
    tags=["Partners"]
)


@router.post("/", response_model=PartnerResponse)
def create_partner(
    partner_data: PartnerCreate,
    db: Session = Depends(get_db),
    caller: User = Depends(require_user)
):
    if partner_data.user_id != caller.id and not has_permission(caller, "partners"):
        raise HTTPException(
            status_code=403,
            detail="You can only create your own partner profile."
        )

    user = db.query(User).filter(
        User.id == partner_data.user_id
    ).first()

    if not user:
        raise HTTPException(
            status_code=404,
            detail="User not found"
        )

    existing_partner = db.query(Partner).filter(
        Partner.user_id == partner_data.user_id
    ).first()

    if existing_partner:
        raise HTTPException(
            status_code=400,
            detail="This user is already a partner"
        )

    new_partner = Partner(
        user_id=partner_data.user_id,
        experience_years=partner_data.experience_years,
        hourly_rate=partner_data.hourly_rate,
        vehicle=partner_data.vehicle,
        vehicle_number=partner_data.vehicle_number,
        latitude=partner_data.latitude,
        longitude=partner_data.longitude
    )

    db.add(new_partner)
    db.commit()
    db.refresh(new_partner)

    return new_partner


@router.get("/", response_model=list[PartnerResponse])
def get_partners(
    db: Session = Depends(get_db),
    caller: User = Depends(require_admin)
):
    return db.query(Partner).all()


@router.get("/{partner_id}", response_model=PartnerResponse)
def get_partner(
    partner_id: UUID,
    db: Session = Depends(get_db),
    caller: User = Depends(require_user)
):
    # Accepts either partners.id or the partner's users.id. Customers read
    # this to see a helper's rate and experience before booking.
    partner = get_partner_or_404(db, partner_id)

    # The partner's app reads this before it listens for requests: make
    # sure the database rules know this sign-in owns them (cached)
    if partner.user_id == caller.id:
        link_partner_owner(partner.id, caller.firebase_uid)

    return partner

# =========================================================
# POLICE VERIFICATION
# Partner uploads a police clearance certificate; an admin then sets
# partners.police_verification_status to VERIFIED or REJECTED
# (e.g. in the Supabase table editor).
# =========================================================

POLICE_CERTIFICATE = "POLICE_CERTIFICATE"

ALLOWED_CERTIFICATE_TYPES = {
    "application/pdf",
    "image/jpeg",
    "image/png",
    "image/webp"
}

MAX_CERTIFICATE_BYTES = 5 * 1024 * 1024


def get_partner_or_404(db: Session, identifier: UUID) -> Partner:
    # Accepts either partners.id or users.id
    partner = resolve_partner(db, identifier)

    if not partner:
        raise HTTPException(
            status_code=404,
            detail="Partner not found"
        )

    return partner


async def read_document_upload(file: UploadFile) -> tuple:
    """
    (bytes, content type) once the file is a PDF or image of an allowed
    size - checked by its contents, not its label. The type returned is the
    one found in the bytes; that is what gets stored and served.
    """
    return await read_checked(
        file, MAX_CERTIFICATE_BYTES, ALLOWED_CERTIFICATE_TYPES,
        too_large="File must be 5 MB or smaller",
        wrong_type="Upload a PDF, JPG, PNG or WebP file",
    )


def document_file_response(document: PartnerDocument) -> Response:
    # Encoded, so a name with quotes or non-English letters can't break
    # the header
    return Response(
        content=document.data,
        media_type=document.content_type,
        headers={
            "Content-Disposition":
                f"inline; filename*=UTF-8''{quote(document.file_name or 'document')}"
        }
    )


def police_verification_response(partner: Partner, document):
    return {
        "partner_id": partner.id,
        "status": partner.police_verification_status,
        "rejection_reason": partner.police_rejection_reason,
        "file_name": document.file_name if document else None,
        "uploaded_at": document.uploaded_at if document else None
    }


@router.get("/{identifier}/police-verification")
def get_police_verification(
    identifier: UUID,
    db: Session = Depends(get_db),
    caller: User = Depends(require_user)
):
    partner = require_own_partner(db, caller, identifier)

    document = db.query(PartnerDocument).filter(
        PartnerDocument.partner_id == partner.id,
        PartnerDocument.document_type == POLICE_CERTIFICATE
    ).first()

    return police_verification_response(partner, document)


def record_staff_upload(db: Session, caller: User, partner: Partner, label: str) -> None:
    """Staff upload documents for partners they add; the audit trail says who."""
    if not owns_partner(caller, partner):
        audit.record(
            db, caller, "document.upload", "partner", partner.id,
            f"Uploaded the partner's {label}",
        )


@router.post("/{identifier}/police-verification")
async def upload_police_certificate(
    identifier: UUID,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    caller: User = Depends(require_user)
):
    partner = require_own_partner(db, caller, identifier)

    data, content_type = await read_document_upload(file)

    # One certificate per partner; a new upload replaces the old one
    document = db.query(PartnerDocument).filter(
        PartnerDocument.partner_id == partner.id,
        PartnerDocument.document_type == POLICE_CERTIFICATE
    ).first()

    if not document:
        document = PartnerDocument(
            partner_id=partner.id,
            document_type=POLICE_CERTIFICATE
        )
        db.add(document)

    document.file_name = safe_file_name(file.filename, "police-certificate")
    document.content_type = content_type
    document.data = data
    document.uploaded_at = datetime.utcnow()

    # Every new upload needs a fresh review
    partner.police_verification_status = "UNDER_REVIEW"
    partner.police_rejection_reason = None
    record_staff_upload(db, caller, partner, "police clearance certificate")

    db.commit()
    db.refresh(partner)
    db.refresh(document)

    return police_verification_response(partner, document)


@router.get("/{identifier}/police-certificate")
def download_police_certificate(
    identifier: UUID,
    admin: User = Depends(require_permission("kyc_documents")),
    db: Session = Depends(get_db)
):
    # For admins reviewing the certificate before approving it. Nobody
    # else may read it - not even the customers the partner works for.
    # Restricted to OWNER and OPERATIONS roles via kyc_documents permission.
    partner = get_partner_or_404(db, identifier)

    document = db.query(PartnerDocument).filter(
        PartnerDocument.partner_id == partner.id,
        PartnerDocument.document_type == POLICE_CERTIFICATE
    ).first()

    if not document:
        raise HTTPException(
            status_code=404,
            detail="No police certificate uploaded"
        )

    audit.record(
        db, admin, "document.view", "partner", partner.id,
        "Opened the police clearance certificate",
        {"document_type": POLICE_CERTIFICATE}
    )
    db.commit()

    return document_file_response(document)


# =========================================================
# ID DOCUMENTS
# Aadhaar, PAN and Voter ID, uploaded at sign-up or from the dashboard.
# Kept in the database like the police certificate, so GigEzee staff can
# check them; once staff approve them, customers see the partner's
# "Verified Partner" tick (partners.is_verified).
# =========================================================

def id_check_response(db: Session, partner: Partner) -> dict:
    # Names and dates only; the files themselves are never sent back here
    rows = db.query(
        PartnerDocument.document_type,
        PartnerDocument.file_name,
        PartnerDocument.uploaded_at
    ).filter(
        PartnerDocument.partner_id == partner.id,
        PartnerDocument.document_type.in_(ID_DOCUMENT_TYPES.values())
    ).all()

    uploaded = {row.document_type: row for row in rows}

    return {
        "partner_id": partner.id,
        "status": partner.id_check_status,
        "rejection_reason": partner.id_rejection_reason,
        "documents": {
            kind: (
                {
                    "file_name": uploaded[document_type].file_name,
                    "uploaded_at": uploaded[document_type].uploaded_at
                }
                if document_type in uploaded else None
            )
            for kind, document_type in ID_DOCUMENT_TYPES.items()
        }
    }


def id_document_type(kind: str) -> str:
    document_type = ID_DOCUMENT_TYPES.get(kind)

    if not document_type:
        raise HTTPException(status_code=404, detail="Unknown document")

    return document_type


@router.get("/{identifier}/id-documents")
def get_id_documents(
    identifier: UUID,
    db: Session = Depends(get_db),
    caller: User = Depends(require_user)
):
    partner = require_own_partner(db, caller, identifier)

    return id_check_response(db, partner)


@router.post("/{identifier}/id-documents/{kind}")
async def upload_id_document(
    identifier: UUID,
    kind: str,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    caller: User = Depends(require_user)
):
    document_type = id_document_type(kind)
    partner = require_own_partner(db, caller, identifier)
    data, content_type = await read_document_upload(file)

    # One of each; a new upload replaces the old one
    document = db.query(PartnerDocument).filter(
        PartnerDocument.partner_id == partner.id,
        PartnerDocument.document_type == document_type
    ).first()

    if not document:
        document = PartnerDocument(
            partner_id=partner.id,
            document_type=document_type
        )
        db.add(document)

    document.file_name = safe_file_name(file.filename, kind)
    document.content_type = content_type
    document.data = data
    document.uploaded_at = datetime.utcnow()
    db.flush()

    uploaded = db.query(PartnerDocument.id).filter(
        PartnerDocument.partner_id == partner.id,
        PartnerDocument.document_type.in_(ID_DOCUMENT_TYPES.values())
    ).count()

    # A changed document hasn't been checked, so the tick waits for staff
    # again; they're asked to look once all three are in
    partner.id_check_status = (
        "UNDER_REVIEW" if uploaded == len(ID_DOCUMENT_TYPES) else "NOT_SUBMITTED"
    )
    partner.id_rejection_reason = None
    partner.is_verified = False
    record_staff_upload(db, caller, partner, kind.replace("_", " ") + " document")

    db.commit()
    db.refresh(partner)

    return id_check_response(db, partner)


@router.get("/{identifier}/id-documents/{kind}/file")
def download_id_document(
    identifier: UUID,
    kind: str,
    admin: User = Depends(require_permission("kyc_documents")),
    db: Session = Depends(get_db)
):
    # For staff checking the document. Nobody else may read it - not
    # even the partner's customers.
    # Restricted to OWNER and OPERATIONS roles via kyc_documents permission.
    document_type = id_document_type(kind)
    partner = get_partner_or_404(db, identifier)

    document = db.query(PartnerDocument).filter(
        PartnerDocument.partner_id == partner.id,
        PartnerDocument.document_type == document_type
    ).first()

    if not document:
        raise HTTPException(status_code=404, detail="Not uploaded")

    audit.record(
        db, admin, "document.view", "partner", partner.id,
        f"Opened the {kind.replace('_', ' ')} document",
        {"document_type": document_type}
    )
    db.commit()

    return document_file_response(document)


# =========================================================
# PARTNER OVERVIEW
# Live dashboard numbers, calculated from the bookings stored in Supabase
# =========================================================

UPCOMING_STATUSES = ("ACCEPTED", "IN_PROGRESS")

# Used when a service has no duration set
DEFAULT_JOB_MINUTES = 60


def job_minutes(service: Service, detail: Optional[BookingDetail]) -> int:
    # Hours the customer booked (care bookings), else the usual length
    return (
        (detail.duration_minutes if detail else None)
        or service.duration_minutes
        or DEFAULT_JOB_MINUTES
    )


ALLOWED_SERVICE_RADII_KM = (3, 5, 10, 15)


class ServiceRadiusUpdate(BaseModel):
    service_radius_km: int


@router.patch("/{identifier}/service-radius")
def update_service_radius(
    identifier: UUID,
    data: ServiceRadiusUpdate,
    db: Session = Depends(get_db),
    caller: User = Depends(require_user)
):
    if data.service_radius_km not in ALLOWED_SERVICE_RADII_KM:
        raise HTTPException(
            status_code=400,
            detail="Service radius must be 3, 5, 10 or 15 km"
        )

    partner = require_own_partner(db, caller, identifier)
    partner.service_radius_km = data.service_radius_km

    db.commit()

    return {
        "partner_id": partner.id,
        "service_radius_km": partner.service_radius_km
    }


class WorkingHoursUpdate(BaseModel):
    # {"mon": {"start": "09:00", "end": "18:00"}, ..., "sun": null};
    # null altogether = no fixed hours
    working_hours: Optional[dict] = None
    days_off: list[str] = Field(default_factory=list)


# The partner sets which days and times they work and their days off;
# customers then only see booking times inside them
@router.put("/{identifier}/working-hours")
def update_working_hours(
    identifier: UUID,
    data: WorkingHoursUpdate,
    db: Session = Depends(get_db),
    caller: User = Depends(require_user)
):
    partner = require_own_partner(db, caller, identifier)

    try:
        partner.working_hours = clean_working_hours(data.working_hours)
        partner.days_off = clean_days_off(data.days_off)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from None

    db.commit()

    return {"partner_id": partner.id, **working_hours_fields(partner)}


class OnlineStatusUpdate(BaseModel):
    is_online: bool
    # Where the partner is when going online; customers see the distance
    latitude: Optional[float] = None
    longitude: Optional[float] = None


# Partners only receive bookings while online; only the partner can switch
@router.patch("/{identifier}/online")
def update_online_status(
    identifier: UUID,
    data: OnlineStatusUpdate,
    firebase_uid: str = Depends(current_firebase_uid),
    db: Session = Depends(get_db)
):
    partner = get_partner_or_404(db, identifier)
    owner = db.get(User, partner.user_id)

    if not owner or owner.firebase_uid != firebase_uid:
        raise HTTPException(
            status_code=403,
            detail="You can only change your own status"
        )

    if data.is_online and is_deactivated(partner):
        raise HTTPException(
            status_code=403,
            detail="Your account has been deactivated by GigEzee, so you can't go online"
        )

    if data.is_online and is_suspended(partner):
        raise HTTPException(
            status_code=403,
            detail="Your account is suspended, so you can't go online yet"
        )

    # Customers call this number once they book
    if data.is_online and mobile_digits(owner.phone) is None:
        raise HTTPException(
            status_code=409,
            detail="Add your mobile number in Edit Profile before you go online"
        )

    partner.is_online = data.is_online

    # Listed straight away, rather than after the app's first check-in
    if data.is_online:
        mark_seen(partner)

    if data.latitude is not None and data.longitude is not None:
        partner.latitude = data.latitude
        partner.longitude = data.longitude

    db.commit()

    return {
        "partner_id": partner.id,
        "is_online": partner.is_online
    }


class LocationUpdate(BaseModel):
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)


# Sent by the partner's app while online, so the customers' nearby map
# shows where partners are now rather than where they went online
@router.patch("/{identifier}/location")
def update_location(
    identifier: UUID,
    data: LocationUpdate,
    firebase_uid: str = Depends(current_firebase_uid),
    db: Session = Depends(get_db)
):
    partner = get_partner_or_404(db, identifier)
    owner = db.get(User, partner.user_id)

    if not owner or owner.firebase_uid != firebase_uid:
        raise HTTPException(
            status_code=403,
            detail="You can only update your own location"
        )

    # Offline partners aren't on the map; don't track them
    if partner.is_online:
        partner.latitude = data.latitude
        partner.longitude = data.longitude
        mark_seen(partner)
        db.commit()

    return {
        "partner_id": partner.id,
        "updated": bool(partner.is_online)
    }


# Sent by the partner's app every minute while online, whether or not
# they've moved. A partner whose app stops sending it (closed, phone off)
# drops off customers' lists after PARTNER_PRESENCE_MINUTES and comes
# back with the next one; their online choice is left as it is.
@router.post("/{identifier}/heartbeat")
def heartbeat(
    identifier: UUID,
    firebase_uid: str = Depends(current_firebase_uid),
    db: Session = Depends(get_db)
):
    partner = get_partner_or_404(db, identifier)
    owner = db.get(User, partner.user_id)

    if not owner or owner.firebase_uid != firebase_uid:
        raise HTTPException(
            status_code=403,
            detail="You can only check in for yourself"
        )

    if partner.is_online:
        mark_seen(partner)
        db.commit()

    return {
        "partner_id": partner.id,
        "is_online": bool(partner.is_online)
    }


# The number a member calls once they've booked. Kept out of the
# home-screen listing so a partner's phone isn't handed to everyone who
# opens the app - it's asked for here, for one partner, by a signed-in
# member who is making a booking.
@router.get("/{identifier}/contact")
def get_partner_contact(
    identifier: UUID,
    firebase_uid: str = Depends(current_firebase_uid),
    db: Session = Depends(get_db)
):
    partner = get_partner_or_404(db, identifier)
    owner = db.get(User, partner.user_id)

    if not owner:
        raise HTTPException(status_code=404, detail="Partner not found")

    caller = db.query(User).filter(User.firebase_uid == firebase_uid).first()

    if caller is None:
        raise HTTPException(status_code=404, detail="Account not found")

    # Their own number, a customer who has booked them, or a customer about
    # to book them (they're online now, which booking needs). Not anyone
    # walking the partner list: that would hand every partner's phone
    # number to whoever asks.
    has_booked = db.query(Booking.id).filter(
        Booking.partner_id == partner.id,
        Booking.user_id == caller.id
    ).first() is not None

    about_to_book = (
        caller.role != "PARTNER"
        and is_present(partner)
        and not is_suspended(partner)
        and not is_deactivated(partner)
    )

    if not (
        owner.id == caller.id
        or has_booked
        or about_to_book
        or is_admin(caller)
    ):
        raise HTTPException(
            status_code=403,
            detail="You can see a partner's number once you book them."
        )

    return {
        "partner_id": partner.id,
        "name": owner.name,
        "phone": owner.phone
    }


def to_iso_utc(value: Optional[datetime]) -> Optional[str]:
    # Stored times are naive UTC; mark them so the browser converts correctly
    return f"{value.isoformat()}Z" if value else None


@router.get("/{identifier}/overview")
def get_partner_overview(
    identifier: UUID,
    caller: User = Depends(require_user),
    tz_offset_minutes: int = 0,
    db: Session = Depends(get_db)
):
    """
    tz_offset_minutes is the browser's Date.getTimezoneOffset()
    (e.g. -330 for India), so "today" matches the partner's local day.
    """
    partner = require_own_partner(db, caller, identifier)

    offset = timedelta(minutes=tz_offset_minutes)

    def local_date(value: Optional[datetime]):
        return (value - offset).date() if value else None

    today = local_date(datetime.utcnow())
    week_start = today - timedelta(days=6)

    rows = (
        db.query(Booking, BookingDetail)
        .outerjoin(BookingDetail, BookingDetail.booking_id == Booking.id)
        .filter(Booking.partner_id == partner.id)
        .all()
    )

    today_earnings = 0.0
    week_earnings = 0.0
    total_earnings = 0.0
    today_completed = 0
    total_completed = 0

    for booking, detail in rows:
        if detail and detail.payment_status == "PAID":
            # The partner's share after GigEzee's trust fee and commission,
            # not the full amount the customer paid
            paid = (
                detail.partner_payout
                if detail.partner_payout is not None
                else calculate_split(
                    detail.amount_paid or 0.0,
                    detail.extra_amount or 0.0,
                    booking_tax(detail)
                )["partner_payout"]
            )
            paid_on = local_date(detail.paid_at)

            total_earnings += paid

            if paid_on == today:
                today_earnings += paid

            if paid_on and week_start <= paid_on <= today:
                week_earnings += paid

        if booking.status == "COMPLETED":
            total_completed += 1

            if detail and local_date(detail.completed_at) == today:
                today_completed += 1

    # Enough to fill the partner's calendar, not just the dashboard list
    upcoming = (
        db.query(Booking, Service, User, BookingDetail)
        .join(Service, Service.id == Booking.service_id)
        .join(User, User.id == Booking.user_id)
        .outerjoin(BookingDetail, BookingDetail.booking_id == Booking.id)
        .filter(
            Booking.partner_id == partner.id,
            Booking.status.in_(UPCOMING_STATUSES)
        )
        .order_by(Booking.booking_time.asc())
        .limit(100)
        .all()
    )

    return {
        "partner_id": partner.id,
        "today_earnings": round(today_earnings, 2),
        "week_earnings": round(week_earnings, 2),
        "total_earnings": round(total_earnings, 2),
        "today_completed_jobs": today_completed,
        "total_completed_jobs": total_completed,
        "rating": round(partner.rating or 0.0, 2),
        "reviews_count": partner.reviews_count or 0,
        "service_radius_km": partner.service_radius_km or 5,
        "is_online": bool(partner.is_online),
        # So the partner's dashboard shows the hours customers see
        **working_hours_fields(partner),
        "upcoming_jobs": [
            {
                "booking_id": booking.id,
                "order_id": detail.firebase_order_id if detail else None,
                "title": service.title,
                "category": service.category,
                "customer_name": user.name,
                "address": booking.address,
                "amount": booking.total_amount,
                "status": booking.status,
                "booking_time": to_iso_utc(booking.booking_time),
                "duration_minutes": job_minutes(service, detail)
            }
            for booking, service, user, detail in upcoming
        ]
    }


# =========================================================
# PARTNER BUSY SLOTS
# Times the partner is already booked, so customers can't pick them.
# Only start and end times are returned, never customer details.
# =========================================================

@router.get("/{identifier}/busy-slots")
def get_partner_busy_slots(
    identifier: UUID,
    db: Session = Depends(get_db),
    caller: User = Depends(require_user)
):
    partner = get_partner_or_404(db, identifier)

    rows = (
        db.query(Booking, Service, BookingDetail)
        .join(Service, Service.id == Booking.service_id)
        .outerjoin(BookingDetail, BookingDetail.booking_id == Booking.id)
        .filter(
            Booking.partner_id == partner.id,
            Booking.status.in_(UPCOMING_STATUSES),
            Booking.booking_time >= datetime.utcnow() - timedelta(days=1)
        )
        .order_by(Booking.booking_time.asc())
        .all()
    )

    return [
        {
            "start": to_iso_utc(booking.booking_time),
            "end": to_iso_utc(
                booking.booking_time + timedelta(
                    minutes=job_minutes(service, detail)
                )
            )
        }
        for booking, service, detail in rows
    ]
