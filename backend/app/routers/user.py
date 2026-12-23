import logging
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, File, Header, HTTPException, UploadFile
from sqlalchemy.orm import Session
from uuid import UUID

from app import google_storage
from app.auth import current_firebase_claims, current_firebase_uid, token_email
from app.authz import has_permission, require_self, require_user
from app.database import get_db
from app.file_checks import read_checked
from app.models.booking import Booking
from app.models.booking_detail import BookingDetail
from app.models.job_request import JobRequest
from app.models.partner_document import PartnerDocument
from app.models.user import User
from app.models.partner import Partner
from app.phone_numbers import PHONE_NEEDED, mobile_digits
from app.schemas.user import UserCreate, UserResponse, UserUpdate
from app.firebase_rtdb import link_partner_owner
from app.sign_ins import record_sign_in
from app.supabase_storage import StorageUnavailable, upload as storage_upload

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/users",
    tags=["Users"]
)


# --------------------------------------------------
# ENSURE PARTNER PROFILE
# --------------------------------------------------

def ensure_partner_profile(
    db: Session,
    user: User
):
    if user.role != "PARTNER":
        return None

    partner = db.query(Partner).filter(
        Partner.user_id == user.id
    ).first()

    if partner:
        # Lets the database rules know this sign-in owns the partner id
        link_partner_owner(partner.id, user.firebase_uid)
        return partner

    partner = Partner(
        user_id=user.id,
        experience_years=0,
        hourly_rate=0.0,
        vehicle=None,
        vehicle_number=None,
        is_online=False,
        is_verified=False,
        latitude=None,
        longitude=None
    )

    db.add(partner)
    db.commit()
    db.refresh(partner)
    link_partner_owner(partner.id, user.firebase_uid)

    return partner


def verified_identity(claims: dict, user_data: UserCreate) -> str:
    """
    The email to store for this sign-in, taken from the signed token.

    The request body is only a request: the app sends the email it shows,
    but anyone can send any email. Staff access is decided by email, so
    a body email would let somebody claim a staff address that hadn't
    signed up yet. The token's email is the one Firebase issued.
    """
    if user_data.firebase_uid != claims["sub"]:
        raise HTTPException(
            status_code=403,
            detail="This sign-in doesn't match the account being synced."
        )

    email = token_email(claims)

    if not email:
        raise HTTPException(
            status_code=400,
            detail="This sign-in has no email address. Please sign in with email or Google."
        )

    return email


def portal_for(user_data: UserCreate) -> str:
    # The login page they used: the partner app sends PARTNER
    return "partner" if (user_data.role or "").upper() == "PARTNER" else "member"


# --------------------------------------------------
# CREATE USER
# --------------------------------------------------

@router.post("/", response_model=UserResponse)
def create_user(
    user_data: UserCreate,
    db: Session = Depends(get_db),
    claims: dict = Depends(current_firebase_claims),
    user_agent: Optional[str] = Header(default=None)
):
    # The account being created has to be the one that signed in, so a
    # caller can't mint a profile for somebody else's Firebase uid.
    if user_data.firebase_uid != claims["sub"]:
        raise HTTPException(
            status_code=403,
            detail="You can only create your own profile."
        )

    email = verified_identity(claims, user_data)

    existing_user = db.query(User).filter(
        User.email == email
    ).first()

    if existing_user:
        raise HTTPException(
            status_code=400,
            detail="User with this email already exists"
        )

    new_user = User(
        firebase_uid=user_data.firebase_uid,
        name=user_data.name,
        email=email,
        phone=user_data.phone,
        avatar=user_data.avatar,
        role=user_data.role
    )

    db.add(new_user)
    record_sign_in(db, new_user, claims, portal_for(user_data), user_agent)
    db.commit()
    db.refresh(new_user)

    # Create partner profile automatically
    ensure_partner_profile(
        db,
        new_user
    )

    return new_user


# --------------------------------------------------
# SYNC FIREBASE USER WITH DATABASE
# --------------------------------------------------

@router.post("/sync", response_model=UserResponse)
def sync_user(
    user_data: UserCreate,
    db: Session = Depends(get_db),
    claims: dict = Depends(current_firebase_claims),
    user_agent: Optional[str] = Header(default=None)
):
    # The uid and the email come from the signed token, never from the
    # body: otherwise anyone could re-point another person's account at
    # their own login, or give their account a staff member's address.
    email = verified_identity(claims, user_data)
    portal = portal_for(user_data)

    # ----------------------------------------------
    # EXISTING FIREBASE USER
    # ----------------------------------------------

    existing_user = (
        db.query(User)
        .filter(
            User.firebase_uid == user_data.firebase_uid
        )
        .first()
    )

    # An account's role is fixed at sign-up; logging in from the other
    # login page must not turn a member into a partner (skipping KYC)
    if existing_user:

        existing_user.name = user_data.name
        existing_user.email = email

        if user_data.phone is not None:
            existing_user.phone = user_data.phone

        if user_data.avatar is not None:
            existing_user.avatar = user_data.avatar

        record_sign_in(db, existing_user, claims, portal, user_agent)
        db.commit()
        db.refresh(existing_user)

        # Ensure PARTNER profile exists
        ensure_partner_profile(
            db,
            existing_user
        )

        return existing_user

    # ----------------------------------------------
    # EXISTING EMAIL
    # ----------------------------------------------

    existing_email = (
        db.query(User)
        .filter(
            User.email == email
        )
        .first()
    )

    if existing_email:

        # An account with this email already exists under a different
        # login. Only Google re-linking the same verified address should
        # ever land here; a mismatch means someone is trying to take it
        # over, so refuse rather than move the account.
        if (
            existing_email.firebase_uid
            and existing_email.firebase_uid != user_data.firebase_uid
        ):
            raise HTTPException(
                status_code=409,
                detail=(
                    "An account already uses this email. Please log in "
                    "with your original sign-in method."
                )
            )

        existing_email.firebase_uid = user_data.firebase_uid
        existing_email.name = user_data.name

        if user_data.phone is not None:
            existing_email.phone = user_data.phone

        if user_data.avatar is not None:
            existing_email.avatar = user_data.avatar

        record_sign_in(db, existing_email, claims, portal, user_agent)
        db.commit()
        db.refresh(existing_email)

        # Ensure PARTNER profile exists
        ensure_partner_profile(
            db,
            existing_email
        )

        return existing_email

    # ----------------------------------------------
    # CREATE NEW USER
    # ----------------------------------------------

    new_user = User(
        firebase_uid=user_data.firebase_uid,
        name=user_data.name,
        email=email,
        phone=user_data.phone,
        avatar=user_data.avatar,
        role=user_data.role
    )

    db.add(new_user)
    record_sign_in(db, new_user, claims, portal, user_agent)
    db.commit()
    db.refresh(new_user)

    # Create partner profile automatically
    ensure_partner_profile(
        db,
        new_user
    )

    return new_user


# --------------------------------------------------
# UPDATE USER PROFILE
# --------------------------------------------------

@router.patch("/{user_id}", response_model=UserResponse)
def update_user(
    user_id: UUID,
    user_data: UserUpdate,
    db: Session = Depends(get_db),
    caller: User = Depends(require_user)
):
    # Reading is open to any staff member (require_self), but changing
    # someone else's profile needs the customers permission: a read-only
    # Viewer or a Finance Admin has no business renaming a customer
    if caller.id != user_id and not has_permission(caller, "customers"):
        raise HTTPException(
            status_code=403,
            detail="You can only change your own profile."
        )

    user = db.query(User).filter(
        User.id == user_id
    ).first()

    if not user:
        raise HTTPException(
            status_code=404,
            detail="User not found"
        )

    # A number is compulsory, so it can be changed but not removed
    phone = mobile_digits(user_data.phone)

    if user_data.phone is not None and phone is None:
        raise HTTPException(status_code=422, detail=PHONE_NEEDED)

    if user_data.name is not None:
        user.name = user_data.name

    if phone is not None:
        user.phone = phone

    if user_data.avatar is not None:
        user.avatar = user_data.avatar

    db.commit()
    db.refresh(user)

    return user


# --------------------------------------------------
# GET USER
# --------------------------------------------------

@router.get("/{user_id}", response_model=UserResponse)
def get_user(
    user_id: UUID,
    db: Session = Depends(get_db),
    caller: User = Depends(require_user)
):
    require_self(caller, user_id)

    user = db.query(User).filter(
        User.id == user_id
    ).first()

    if not user:
        raise HTTPException(
            status_code=404,
            detail="User not found"
        )

    return user


# --------------------------------------------------
# GET USER BY FIREBASE UID
# --------------------------------------------------

@router.get(
    "/firebase/{firebase_uid}",
    response_model=UserResponse
)
def get_user_by_firebase_uid(
    firebase_uid: str,
    db: Session = Depends(get_db),
    caller_uid: str = Depends(current_firebase_uid)
):
    # This is how the app loads its own profile on start-up, so it only
    # ever answers for the account that is signed in.
    if firebase_uid != caller_uid:
        raise HTTPException(
            status_code=403,
            detail="You can only load your own profile."
        )

    user = db.query(User).filter(
        User.firebase_uid == firebase_uid
    ).first()

    if not user:
        raise HTTPException(
            status_code=404,
            detail="User profile not found"
        )

    return user

# --------------------------------------------------
# DELETE ACCOUNT
# The Terms promise a member can have their data removed, and both app
# stores require it. Money records have to be kept for tax and dispute
# reasons, so the personal details are erased from them instead: the
# booking survives, the person behind it does not.
# --------------------------------------------------

OPEN_BOOKING_STATUSES = ("PENDING", "ACCEPTED", "IN_PROGRESS")


@router.delete("/me")
def delete_my_account(
    db: Session = Depends(get_db),
    caller: User = Depends(require_user)
):
    partner = db.query(Partner).filter(
        Partner.user_id == caller.id
    ).first()

    # A job in flight has another person on the other side of it
    open_as_customer = db.query(Booking).filter(
        Booking.user_id == caller.id,
        Booking.status.in_(OPEN_BOOKING_STATUSES)
    ).first()

    open_as_partner = (
        db.query(Booking).filter(
            Booking.partner_id == partner.id,
            Booking.status.in_(OPEN_BOOKING_STATUSES)
        ).first()
        if partner else None
    )

    # Partners nearby, or GigEzee staff, are looking at it right now
    waiting = db.query(JobRequest.order_id).filter(
        JobRequest.user_id == caller.id,
        JobRequest.status.in_(("OPEN", "ARRANGING")),
        JobRequest.expires_at > datetime.utcnow()
    ).first()

    if open_as_customer or open_as_partner or waiting:
        raise HTTPException(
            status_code=409,
            detail=(
                "You still have a booking in progress. Please finish or "
                "cancel it before deleting your account."
            )
        )

    # Work that was done but not paid for yet
    unpaid = db.query(Booking).join(
        BookingDetail, BookingDetail.booking_id == Booking.id
    ).filter(
        Booking.user_id == caller.id,
        Booking.status == "COMPLETED",
        BookingDetail.payment_status != "PAID"
    ).first()

    if unpaid:
        raise HTTPException(
            status_code=409,
            detail=(
                "There's still an unpaid bill on your account. Please "
                "settle it before deleting your account."
            )
        )

    if partner:
        # KYC scans are the most sensitive thing we hold; they go for real
        db.query(PartnerDocument).filter(
            PartnerDocument.partner_id == partner.id
        ).delete(synchronize_session=False)

        partner.is_online = False
        partner.is_verified = False
        partner.latitude = None
        partner.longitude = None
        partner.vehicle = None
        partner.vehicle_number = None
        partner.police_verification_status = "NOT_SUBMITTED"
        partner.police_rejection_reason = None
        partner.id_check_status = "NOT_SUBMITTED"
        partner.id_rejection_reason = None
        partner.deactivated_at = datetime.utcnow()
        partner.deactivation_reason = "Account deleted by the partner"

    # Scrub the person out of the rows that have to stay
    caller.name = "Deleted user"
    caller.email = f"deleted-{caller.id}@users.gigezee.invalid"
    caller.phone = None
    caller.avatar = None

    # Frees the Firebase login and stops any old token resolving to this
    # row, while keeping the NOT NULL + UNIQUE promise on the column
    caller.firebase_uid = f"deleted:{caller.id}"

    db.commit()

    # The old sign-in no longer owns the partner's requests and jobs
    if partner:
        link_partner_owner(partner.id, None)

    return {
        "deleted": True,
        "message": "Your account and personal details have been removed."
    }


# --------------------------------------------------
# PROFILE PHOTO
# Uploaded through the server so the Firebase sign-in can be checked and
# the file looked at before it is stored. The browser used to write
# straight into a Supabase bucket with the anon key, which meant the
# bucket had to accept writes from anyone holding that key.
# --------------------------------------------------

AVATAR_BUCKET = "profile-photos"

AVATAR_TYPES = {
    "image/jpeg": "jpg",
    "image/png": "png",
    "image/webp": "webp",
}

MAX_AVATAR_BYTES = 5 * 1024 * 1024


@router.post("/me/avatar")
async def upload_my_avatar(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    caller: User = Depends(require_user)
):
    # Checked by the file's own bytes, read no further than the limit; the
    # avatar bucket is public, so a script or page labelled as a photo
    # must never land in it
    data, content_type = await read_checked(
        file, MAX_AVATAR_BYTES, AVATAR_TYPES,
        too_large="Please choose an image under 5MB.",
        wrong_type="Please upload a JPG, PNG or WebP image.",
    )

    extension = AVATAR_TYPES[content_type]

    # The name is built here, never taken from the upload: a path sent by
    # the browser could otherwise climb out of the user's own folder.
    path = (
        f"profiles/{caller.id}/avatar-"
        f"{int(datetime.utcnow().timestamp())}.{extension}"
    )

    try:
        if google_storage.photos_on():
            # The name changes with every new photo, so it can be cached
            google_storage.put(
                google_storage.PHOTOS_BUCKET, path, data, content_type,
                "public, max-age=86400"
            )
            url = google_storage.public_url(google_storage.PHOTOS_BUCKET, path)
        else:
            url = storage_upload(
                AVATAR_BUCKET,
                path,
                data,
                content_type=content_type
            )
    except google_storage.AlreadyStored:
        # Two uploads in the same second share a name
        raise HTTPException(status_code=409, detail="Please try again in a moment.")
    except google_storage.GoogleStorageError as error:
        logger.warning("Profile photo upload failed: %s", error)
        raise HTTPException(status_code=503, detail="Couldn't save the photo. Please try again.")
    except StorageUnavailable as error:
        raise HTTPException(status_code=503, detail=str(error))

    caller.avatar = url
    db.commit()

    return {"avatar": url}
