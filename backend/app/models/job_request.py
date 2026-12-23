from sqlalchemy import Column, DateTime, Float, ForeignKey, Integer, String
from sqlalchemy.dialects.postgresql import JSONB, UUID
from datetime import datetime

from app.database import Base


class JobRequest(Base):
    """
    A job a customer asked for, before any partner has taken it. It becomes
    a booking when the first partner accepts (app/job_requests.py); one
    nobody took never does, because a booking always has a partner.
    """
    __tablename__ = "job_requests"

    # The live order in Firebase, and the booking's firebase_order_id later
    order_id = Column(String, primary_key=True)

    user_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=False, index=True
    )

    service_id = Column(
        UUID(as_uuid=True), ForeignKey("services.id"), nullable=False
    )

    # OPEN while partners nearby can answer, then ARRANGING if none took it
    # (GigEzee staff look for one farther away). Ends as ACCEPTED, EXPIRED
    # (nobody found), WITHDRAWN (the customer cancelled) or FAILED (it
    # couldn't be sent). Older rows may say DECLINED (every partner said no).
    status = Column(String, nullable=False, default="OPEN", index=True)

    accepted_partner_id = Column(
        UUID(as_uuid=True), ForeignKey("partners.id"), nullable=True
    )

    latitude = Column(Float, nullable=False)

    longitude = Column(Float, nullable=False)

    # When the visit is, and how long the partner is busy with it
    scheduled_at = Column(DateTime, nullable=False)

    job_minutes = Column(Integer, nullable=False)

    # The live order as sent, with the customer's name, number and address.
    # Emptied when the request closes: the booking has them by then.
    live_order = Column(JSONB(none_as_null=True), nullable=True)

    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)

    expires_at = Column(DateTime, nullable=False)

    closed_at = Column(DateTime, nullable=True)


class JobOffer(Base):
    """One partner a job request was sent to, and what they answered."""
    __tablename__ = "job_offers"

    order_id = Column(
        String, ForeignKey("job_requests.order_id"), primary_key=True
    )

    partner_id = Column(
        UUID(as_uuid=True), ForeignKey("partners.id"), primary_key=True
    )

    distance_km = Column(Float, nullable=False)

    # SENT, ACCEPTED, DECLINED, TAKEN (another partner was first) or CLOSED
    status = Column(String, nullable=False, default="SENT")

    answered_at = Column(DateTime, nullable=True)
