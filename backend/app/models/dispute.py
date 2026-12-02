"""
Complaints raised by partners, and the history of every complaint.

Customer complaints stay in the complaints table (app/models/escalation.py)
with their reply window and penalties. A partner's complaint about a job
or a customer is a different thing - nobody is penalised automatically -
so it has its own table, and both share dispute_history.
"""

from datetime import datetime
import uuid

from sqlalchemy import Column, DateTime, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID

from app.database import Base


# The brief's complaint categories, used for both kinds of complaint
CATEGORIES = {
    "POOR_SERVICE": "Poor service",
    "INCOMPLETE_SERVICE": "Incomplete service",
    "DAMAGED_PROPERTY": "Damaged property",
    "INCORRECT_PRICING": "Incorrect pricing",
    "PARTNER_MISCONDUCT": "Partner misconduct",
    "CUSTOMER_MISCONDUCT": "Customer misconduct",
    "PAYMENT_ISSUE": "Payment issue",
    "REFUND_ISSUE": "Refund issue",
    "FAKE_COMPLETION": "Fake completion",
    "MISSING_EQUIPMENT": "Missing equipment",
    "OTHER": "Other",
}

# A customer complaint's reason (complaint_reasons content) -> category
REASON_CATEGORIES = {
    "NO_SHOW": "POOR_SERVICE",
    "LATE": "POOR_SERVICE",
    "POOR_WORK": "POOR_SERVICE",
    "INCOMPLETE": "INCOMPLETE_SERVICE",
    "DAMAGED_PROPERTY": "DAMAGED_PROPERTY",
    "OVERCHARGED": "INCORRECT_PRICING",
    "BEHAVIOUR": "PARTNER_MISCONDUCT",
    "PAYMENT_ISSUE": "PAYMENT_ISSUE",
    "REFUND_ISSUE": "REFUND_ISSUE",
    "FAKE_COMPLETION": "FAKE_COMPLETION",
    "MISSING_EQUIPMENT": "MISSING_EQUIPMENT",
    "OTHER": "OTHER",
}

PRIORITIES = ("LOW", "NORMAL", "HIGH", "URGENT")

# partner_complaints.status
OPEN = "OPEN"
INVESTIGATING = "INVESTIGATING"
RESOLVED = "RESOLVED"
DISMISSED = "DISMISSED"


class PartnerComplaint(Base):
    """A partner reporting a problem with a job or its customer."""
    __tablename__ = "partner_complaints"

    __table_args__ = (
        UniqueConstraint("booking_id", "partner_id", name="uq_partner_complaint_booking"),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)

    booking_id = Column(UUID(as_uuid=True), ForeignKey("bookings.id"), nullable=False, index=True)

    partner_id = Column(UUID(as_uuid=True), ForeignKey("partners.id"), nullable=False, index=True)

    customer_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False, index=True)

    category = Column(String, nullable=False)

    description = Column(Text, nullable=False)

    status = Column(String, nullable=False, default=OPEN, index=True)

    priority = Column(String, nullable=False, default="NORMAL")

    # Staff email
    assigned_to = Column(String, nullable=True)

    resolution_notes = Column(Text, nullable=True)

    created_at = Column(DateTime, nullable=False, default=datetime.utcnow, index=True)

    closed_at = Column(DateTime, nullable=True)


class DisputeHistory(Base):
    """
    One step in a complaint's life: raised, replied to, assigned, a note,
    a status change, evidence added, resolved. complaint_kind says which
    table complaint_id points at.
    """
    __tablename__ = "dispute_history"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)

    # CUSTOMER (complaints) or PARTNER (partner_complaints)
    complaint_kind = Column(String, nullable=False)

    complaint_id = Column(UUID(as_uuid=True), nullable=False, index=True)

    booking_id = Column(UUID(as_uuid=True), ForeignKey("bookings.id"), nullable=False, index=True)

    # CUSTOMER, PARTNER, ADMIN or SYSTEM
    actor_type = Column(String, nullable=False)

    actor_email = Column(String, nullable=True)

    actor_user_id = Column(UUID(as_uuid=True), nullable=True)

    # CREATED, REPLIED, ASSIGNED, NOTE, STATUS, PRIORITY, CATEGORY,
    # EVIDENCE, RESOLVED
    action = Column(String, nullable=False)

    from_status = Column(String, nullable=True)

    to_status = Column(String, nullable=True)

    note = Column(Text, nullable=True)

    created_at = Column(DateTime, nullable=False, default=datetime.utcnow, index=True)
