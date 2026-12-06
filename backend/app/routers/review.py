from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from uuid import UUID

from app.authz import has_permission, require_admin, require_user
from app.database import get_db
from app.models.review import Review
from app.models.booking import Booking
from app.models.user import User
from app.models.partner import Partner
from app.schemas.review import ReviewCreate, ReviewResponse


router = APIRouter(
    prefix="/reviews",
    tags=["Reviews"]
)


@router.post("/", response_model=ReviewResponse)
def create_review(
    review_data: ReviewCreate,
    db: Session = Depends(get_db),
    caller: User = Depends(require_user)
):
    # Only the customer who had the work done can rate it
    if review_data.user_id != caller.id and not has_permission(caller, "bookings"):
        raise HTTPException(
            status_code=403,
            detail="You can only review your own booking."
        )

    # Check booking. Locked, so two taps (or this and the app's booking
    # sync) can't both pass the duplicate check below.
    booking = db.query(Booking).filter(
        Booking.id == review_data.booking_id
    ).with_for_update().first()

    if not booking:
        raise HTTPException(
            status_code=404,
            detail="Booking not found"
        )

    # Check user
    user = db.query(User).filter(
        User.id == review_data.user_id
    ).first()

    if not user:
        raise HTTPException(
            status_code=404,
            detail="User not found"
        )

    # Check partner
    partner = db.query(Partner).filter(
        Partner.id == review_data.partner_id
    ).first()

    if not partner:
        raise HTTPException(
            status_code=404,
            detail="Partner not found"
        )

    # Make sure booking belongs to this user and partner
    if booking.user_id != review_data.user_id:
        raise HTTPException(
            status_code=400,
            detail="Booking does not belong to this user"
        )

    if booking.partner_id != review_data.partner_id:
        raise HTTPException(
            status_code=400,
            detail="Booking does not belong to this partner"
        )

    # Review only after booking is completed
    if booking.status != "COMPLETED":
        raise HTTPException(
            status_code=400,
            detail="Review can only be added after booking is completed"
        )

    # Prevent duplicate review
    existing_review = db.query(Review).filter(
        Review.booking_id == review_data.booking_id
    ).first()

    if existing_review:
        raise HTTPException(
            status_code=400,
            detail="This booking has already been reviewed"
        )

    # Create review
    new_review = Review(
        booking_id=review_data.booking_id,
        rating=review_data.rating,
        feedback=review_data.feedback
    )

    # The partner's rating is worked out from the reviews table
    db.add(new_review)
    db.commit()
    db.refresh(new_review)

    return new_review


@router.get("/", response_model=list[ReviewResponse])
def get_reviews(
    db: Session = Depends(get_db),
    caller: User = Depends(require_admin)
):
    return db.query(Review).order_by(
        Review.created_at.desc()
    ).all()


@router.get("/partner/{partner_id}", response_model=list[ReviewResponse])
def get_partner_reviews(
    partner_id: UUID,
    db: Session = Depends(get_db),
    caller: User = Depends(require_user)
):

    partner = db.query(Partner).filter(
        Partner.id == partner_id
    ).first()

    if not partner:
        raise HTTPException(
            status_code=404,
            detail="Partner not found"
        )

    return db.query(Review).join(
        Booking, Booking.id == Review.booking_id
    ).filter(
        Booking.partner_id == partner_id
    ).order_by(
        Review.created_at.desc()
    ).all()