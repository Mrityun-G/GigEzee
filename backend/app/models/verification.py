"""
The job's verification record: arrival and completion codes, every
attempt to use them, the job report (notes, timestamps, investigation)
and the history of every status the booking went through.

Codes are never stored. booking_verifications keeps a salted HMAC of
each code (see app/otp.py); verification_attempts records who tried what
and how it went, but never the digits they typed.
"""

from datetime import datetime
import uuid

from sqlalchemy import (
    JSON, Boolean, Column, DateTime, ForeignKey, Index, Integer, String, Text,
)
from sqlalchemy.dialects.postgresql import UUID

from app.database import Base


ARRIVAL = "ARRIVAL"
COMPLETION = "COMPLETION"
STAGES = (ARRIVAL, COMPLETION)

# A code's life: ACTIVE until it is used (VERIFIED), runs out (EXPIRED),
# is replaced by a newer one (SUPERSEDED), takes too many wrong tries
# (LOCKED), or staff complete the stage without it (OVERRIDDEN)
CODE_ACTIVE = "ACTIVE"
CODE_VERIFIED = "VERIFIED"
CODE_EXPIRED = "EXPIRED"
CODE_SUPERSEDED = "SUPERSEDED"
CODE_LOCKED = "LOCKED"
CODE_OVERRIDDEN = "OVERRIDDEN"


class BookingVerification(Base):
    """One arrival or completion code issued for a booking."""
    __tablename__ = "booking_verifications"

    __table_args__ = (
        Index("ix_booking_verifications_booking_stage", "booking_id", "stage"),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)

    booking_id = Column(UUID(as_uuid=True), ForeignKey("bookings.id"), nullable=False)

    # ARRIVAL or COMPLETION
    stage = Column(String, nullable=False)

    # HMAC-SHA256 of the code with a server secret and this row's salt
    code_hash = Column(String(64), nullable=False)

    salt = Column(String(32), nullable=False)

    status = Column(String, nullable=False, default=CODE_ACTIVE, index=True)

    # Who asked for it: the partner ("I have arrived"), the customer (to
    # show it on their own screen), the system or staff
    issued_by_user_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)

    issued_by_role = Column(String, nullable=True)

    # Where it was sent: ["sms"], ["app"], ["sms", "app"]
    delivery = Column(JSON, nullable=True)

    attempts = Column(Integer, nullable=False, default=0)

    max_attempts = Column(Integer, nullable=False, default=5)

    expires_at = Column(DateTime, nullable=False)

    verified_at = Column(DateTime, nullable=True)

    verified_by_user_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)

    # Set only when staff completed the stage without the code
    override_by = Column(String, nullable=True)

    override_reason = Column(Text, nullable=True)

    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)


class VerificationAttempt(Base):
    """
    Every issue, check and override of a code, successful or not.
    `detail` is a short explanation for staff; it never holds a code.
    """
    __tablename__ = "verification_attempts"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)

    booking_id = Column(UUID(as_uuid=True), ForeignKey("bookings.id"), nullable=False, index=True)

    verification_id = Column(
        UUID(as_uuid=True), ForeignKey("booking_verifications.id"), nullable=True
    )

    stage = Column(String, nullable=False)

    # ISSUE, VERIFY or OVERRIDE
    action = Column(String, nullable=False)

    # ISSUED, SUCCESS, WRONG_CODE, EXPIRED, LOCKED, NO_ACTIVE_CODE,
    # RATE_LIMITED, NOT_ALLOWED, OVERRIDE
    outcome = Column(String, nullable=False, index=True)

    actor_user_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)

    # PARTNER, CUSTOMER, ADMIN or SYSTEM
    actor_role = Column(String, nullable=True)

    actor_email = Column(String, nullable=True)

    ip_address = Column(String, nullable=True)

    detail = Column(String, nullable=True)

    created_at = Column(DateTime, nullable=False, default=datetime.utcnow, index=True)


class BookingServiceReport(Base):
    """
    What happened on the job, one row per booking: the customer's
    description of the problem, the partner's notes, when each stage was
    verified, the evidence review and whether staff are investigating.
    """
    __tablename__ = "booking_service_reports"

    booking_id = Column(UUID(as_uuid=True), ForeignKey("bookings.id"), primary_key=True)

    problem_description = Column(Text, nullable=True)

    problem_described_at = Column(DateTime, nullable=True)

    inspection_notes = Column(Text, nullable=True)

    completion_notes = Column(Text, nullable=True)

    arrival_requested_at = Column(DateTime, nullable=True)

    arrival_verified_at = Column(DateTime, nullable=True)

    # partners.id of the partner who entered the code
    arrival_verified_by = Column(UUID(as_uuid=True), nullable=True)

    started_at = Column(DateTime, nullable=True)

    completion_requested_at = Column(DateTime, nullable=True)

    completion_verified_at = Column(DateTime, nullable=True)

    completion_verified_by = Column(UUID(as_uuid=True), nullable=True)

    # The customer confirmed the work by handing over the completion code
    customer_confirmed_at = Column(DateTime, nullable=True)

    # NONE, PENDING_REVIEW, APPROVED, REJECTED, MORE_REQUESTED, FLAGGED
    evidence_status = Column(String, nullable=False, default="NONE", server_default="NONE")

    evidence_review_note = Column(Text, nullable=True)

    evidence_reviewed_by = Column(String, nullable=True)

    evidence_reviewed_at = Column(DateTime, nullable=True)

    # Staff are looking into this booking; payouts for it are held
    under_investigation = Column(Boolean, nullable=False, default=False, server_default="false")

    investigation_reason = Column(Text, nullable=True)

    investigation_opened_by = Column(String, nullable=True)

    investigation_opened_at = Column(DateTime, nullable=True)

    investigation_closed_by = Column(String, nullable=True)

    investigation_closed_at = Column(DateTime, nullable=True)

    investigation_outcome = Column(Text, nullable=True)

    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)


class BookingStatusHistory(Base):
    """
    Every lifecycle status a booking passed through, who moved it there
    and why. Staff changes always carry a reason.
    """
    __tablename__ = "booking_status_history"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)

    booking_id = Column(UUID(as_uuid=True), ForeignKey("bookings.id"), nullable=False, index=True)

    from_status = Column(String, nullable=True)

    to_status = Column(String, nullable=False)

    # SYNC (the apps), OTP, EVIDENCE, PAYMENT, REFUND, COMPLAINT, ADMIN, SYSTEM
    source = Column(String, nullable=False)

    actor_user_id = Column(UUID(as_uuid=True), nullable=True)

    actor_email = Column(String, nullable=True)

    actor_role = Column(String, nullable=True)

    reason = Column(Text, nullable=True)

    created_at = Column(DateTime, nullable=False, default=datetime.utcnow, index=True)
