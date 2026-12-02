from sqlalchemy import Column, String, Float, Integer, DateTime, ForeignKey, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from datetime import datetime
import uuid

from app.database import Base


class BookingDetail(Base):
    """
    Extra details for a booking, kept in their own table so the existing
    bookings table is left unchanged. One row per booking.
    """
    __tablename__ = "booking_details"

    booking_id = Column(
        UUID(as_uuid=True),
        ForeignKey("bookings.id"),
        primary_key=True
    )

    # The live order in Firebase that this booking mirrors
    firebase_order_id = Column(
        String,
        unique=True,
        nullable=False
    )

    current_step = Column(Integer, nullable=True)

    # The bill before any approved extra parts cost (GST included)
    base_amount = Column(Float, nullable=True)

    extra_amount = Column(Float, nullable=False, default=0.0)

    # Photo of the finished repair the partner shared before payment
    repair_photo_url = Column(String, nullable=True)

    payment_status = Column(String, nullable=False, default="PENDING")

    # APP or PHONE (booked by calling GigEzee, see app/ivr)
    source = Column(String, nullable=True)

    # ONLINE (Razorpay) or CASH (paid to the partner; phone bookings)
    payment_method = Column(String, nullable=True)

    # How long the customer booked the partner for (care bookings are
    # booked by the hour); empty means the service's usual duration
    duration_minutes = Column(Integer, nullable=True)

    amount_paid = Column(Float, nullable=False, default=0.0)

    razorpay_payment_id = Column(String, nullable=True)

    # The Razorpay order the backend created for this bill
    razorpay_order_id = Column(String, nullable=True)

    # How a verified payment is split (rupees). GigEzee keeps the trust
    # fee and the commission; the partner gets the rest.
    trust_fee = Column(Float, nullable=True)

    commission_amount = Column(Float, nullable=True)

    partner_payout = Column(Float, nullable=True)

    # GST on the bill (see app/tax.py), added on top of everything else.
    # Empty or 0 on bookings made while GigEzee had no GSTIN. GigEzee
    # pays it to the government; it's never part of the partner's share.
    gst_percent = Column(Float, nullable=True)

    cgst_amount = Column(Float, nullable=True)

    sgst_amount = Column(Float, nullable=True)

    # GigEzee's GSTIN when the tax was charged, printed on the bill
    gstin = Column(String, nullable=True)

    # The Route transfer of partner_payout is in booking_payouts

    # Where the job is, in the words staff use (app/lifecycle.py): PENDING,
    # PARTNER_ACCEPTED, PARTNER_ARRIVED, IN_PROGRESS, COMPLETION_REQUESTED,
    # COMPLETED, CANCELLED, DISPUTED, REFUNDED...
    lifecycle_status = Column(String, nullable=True, index=True)

    # SERVER when the arrival and completion codes are issued and checked
    # by the backend (app/otp.py); empty for bookings made by older apps
    verification_mode = Column(String, nullable=True)

    accepted_at = Column(DateTime, nullable=True)

    completed_at = Column(DateTime, nullable=True)

    paid_at = Column(DateTime, nullable=True)

    updated_at = Column(
        DateTime,
        default=datetime.utcnow,
        onupdate=datetime.utcnow
    )


class BookingRecipient(Base):
    """
    The person the service is for, when a customer books for someone
    else: a guest, friend, relative or their child (e.g. a parent at the
    office booking child care at home). One row per booking; bookings
    the customer made for themselves have none.
    """
    __tablename__ = "booking_recipients"

    booking_id = Column(
        UUID(as_uuid=True),
        ForeignKey("bookings.id"),
        primary_key=True
    )

    # GUEST / FRIEND / RELATIVE / CHILD
    relation = Column(String, nullable=False)

    name = Column(String, nullable=False)

    phone = Column(String, nullable=True)

    # Asked for children only
    age = Column(Integer, nullable=True)

    # Where the partner goes, as the customer typed it
    address = Column(Text, nullable=True)

    # Instructions for the partner (school pickup time, allergies...)
    notes = Column(Text, nullable=True)

    created_at = Column(DateTime, default=datetime.utcnow)


class BookingExtraCharge(Base):
    """
    Extra parts cost a partner requested during the work, and whether
    the customer approved it.
    """
    __tablename__ = "booking_extra_charges"

    __table_args__ = (
        UniqueConstraint(
            "booking_id",
            "firebase_charge_id",
            name="uq_booking_extra_charge"
        ),
    )

    id = Column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4
    )

    booking_id = Column(
        UUID(as_uuid=True),
        ForeignKey("bookings.id"),
        nullable=False
    )

    firebase_charge_id = Column(String, nullable=False)

    item = Column(String, nullable=False)

    amount = Column(Float, nullable=False)

    # PENDING / APPROVED / DECLINED
    status = Column(String, nullable=False, default="PENDING")

    # Photo of the part, if the partner attached one
    photo_url = Column(String, nullable=True)

    created_at = Column(DateTime, nullable=True)

    responded_at = Column(DateTime, nullable=True)
