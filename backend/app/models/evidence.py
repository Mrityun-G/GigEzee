"""
Photos and videos that show what a job looked like before, during and
after the work, plus anything added to a complaint or by staff.

Files live in a private bucket (Google Cloud Storage or Supabase Storage)
and are only ever shown through short-lived signed links
(app/evidence_store.py). When neither is configured (local development,
tests), or the bucket can't be reached, the bytes are kept in
evidence_blobs instead, behind the same access checks.

Nothing here can be replaced or deleted by a customer or partner. While
a stage of the job is still open, and before staff have reviewed the
file, its uploader may change its label or note (edited_at) or take it
back (withdrawn_at). A file taken back stays here, file and all: it no
longer counts towards the photos a job needs and the apps stop showing
it, but staff still see it, marked as removed. The only real removal is
the retention purge, which drops the file and keeps the metadata row
with purged_at set.
"""

from datetime import datetime
import uuid

from sqlalchemy import (
    Column, DateTime, Float, ForeignKey, Integer, LargeBinary, String, Text,
)
from sqlalchemy.dialects.postgresql import UUID

from app.database import Base


BEFORE = "BEFORE"
DURING = "DURING"
AFTER = "AFTER"
COMPLAINT = "COMPLAINT"
ADMIN_REVIEW = "ADMIN_REVIEW"

STAGES = (BEFORE, DURING, AFTER, COMPLAINT, ADMIN_REVIEW)

# Folder names inside the booking's folder in the bucket
STAGE_FOLDERS = {
    BEFORE: "before-service",
    DURING: "during-service",
    AFTER: "after-service",
    COMPLAINT: "complaints",
    ADMIN_REVIEW: "admin-review",
}

CATEGORIES = {
    BEFORE: ("PROBLEM", "DAMAGED_EQUIPMENT", "AFFECTED_AREA", "ADDITIONAL", "VIDEO_EXPLANATION"),
    DURING: ("REPAIR_PROCESS", "REPLACED_COMPONENT", "ADDITIONAL_DAMAGE", "WORK_PROGRESS", "INSPECTION_VIDEO"),
    AFTER: ("FINAL_EQUIPMENT", "FINAL_RESULT", "REPLACED_PARTS", "OTHER"),
    COMPLAINT: ("COMPLAINT",),
    ADMIN_REVIEW: ("ADMIN_REVIEW",),
}

PENDING_REVIEW = "PENDING_REVIEW"
APPROVED = "APPROVED"
REJECTED = "REJECTED"
MORE_REQUESTED = "MORE_REQUESTED"
FLAGGED = "FLAGGED"

REVIEW_STATUSES = (PENDING_REVIEW, APPROVED, REJECTED, MORE_REQUESTED, FLAGGED)


class ServiceEvidence(Base):
    __tablename__ = "service_evidence"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)

    booking_id = Column(UUID(as_uuid=True), ForeignKey("bookings.id"), nullable=False, index=True)

    # The booking's customer (users.id) and partner (partners.id), copied
    # here so access checks and searches don't need the booking
    customer_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)

    partner_id = Column(UUID(as_uuid=True), ForeignKey("partners.id"), nullable=True)

    uploaded_by_user_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)

    # PARTNER, CUSTOMER or ADMIN
    uploader_role = Column(String, nullable=False)

    stage = Column(String, nullable=False, index=True)

    category = Column(String, nullable=False)

    # GOOGLE, SUPABASE or DATABASE
    storage_backend = Column(String, nullable=False)

    bucket = Column(String, nullable=True)

    storage_path = Column(String, nullable=False, unique=True)

    # IMAGE or VIDEO
    file_type = Column(String, nullable=False)

    content_type = Column(String, nullable=False)

    size_bytes = Column(Integer, nullable=False)

    # Proves later that the file is the one that was uploaded
    sha256 = Column(String(64), nullable=False)

    notes = Column(Text, nullable=True)

    # Only when the uploader's device shared its location
    latitude = Column(Float, nullable=True)

    longitude = Column(Float, nullable=True)

    location_accuracy_m = Column(Float, nullable=True)

    # When the device says the photo was taken, if it said
    captured_at = Column(DateTime, nullable=True)

    status = Column(String, nullable=False, default=PENDING_REVIEW, index=True)

    review_note = Column(Text, nullable=True)

    reviewed_by = Column(String, nullable=True)

    reviewed_at = Column(DateTime, nullable=True)

    # Set for files added to a customer complaint
    complaint_id = Column(UUID(as_uuid=True), ForeignKey("complaints.id"), nullable=True)

    retain_until = Column(DateTime, nullable=True, index=True)

    # The retention purge removed the file; this row stays as the record
    purged_at = Column(DateTime, nullable=True)

    # The uploader last changed the label or note
    edited_at = Column(DateTime, nullable=True)

    # The uploader took the file back while its stage was open. The file
    # is kept for staff; it no longer counts or shows in the apps.
    withdrawn_at = Column(DateTime, nullable=True)

    created_at = Column(DateTime, nullable=False, default=datetime.utcnow, index=True)


class EvidenceBlob(Base):
    """The file itself, only when Supabase Storage isn't configured."""
    __tablename__ = "evidence_blobs"

    evidence_id = Column(UUID(as_uuid=True), ForeignKey("service_evidence.id"), primary_key=True)

    data = Column(LargeBinary, nullable=False)
