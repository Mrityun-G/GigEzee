from datetime import datetime
import uuid

from sqlalchemy import JSON, Boolean, Column, DateTime, ForeignKey, String, Text
from sqlalchemy.dialects.postgresql import UUID

from app.database import Base


class StaffMember(Base):
    """
    A GigEzee staff member added from the admin dashboard, and what their
    role lets them do (see app/authz.py). Everyone in GIGEZEE_ADMIN_EMAILS
    is an owner without needing a row here, so the dashboard can never
    lock every owner out of itself.
    """
    __tablename__ = "admin_staff"

    # Stored lower-cased; matched against the verified email on the
    # staff member's sign-in token
    email = Column(String, primary_key=True)

    # OWNER, ADMIN, FINANCE, SUPPORT or VIEWER
    role = Column(String, nullable=False, default="VIEWER")

    name = Column(String, nullable=True)

    # Removing someone keeps the row, so the audit trail still says who
    # they were and who removed them
    active = Column(Boolean, nullable=False, default=True, server_default="true")

    added_by = Column(String, nullable=True)

    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)

    updated_at = Column(
        DateTime,
        nullable=False,
        default=datetime.utcnow,
        onupdate=datetime.utcnow
    )


class AdminAuditLog(Base):
    """
    Everything a staff member changed, and the sensitive things they
    looked at (ID documents, booking chats, raw tables, exports). Written
    in the same transaction as the change, so a change can't happen
    without its entry.
    """
    __tablename__ = "admin_audit_log"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)

    created_at = Column(DateTime, nullable=False, default=datetime.utcnow, index=True)

    staff_email = Column(String, nullable=False, index=True)

    staff_role = Column(String, nullable=True)

    # What was done, e.g. "partner.deactivate" or "report.export"
    action = Column(String, nullable=False, index=True)

    # What it was done to: "partner", "booking", "withdrawal"...
    target_type = Column(String, nullable=True)

    target_id = Column(String, nullable=True, index=True)

    # One line a person can read
    summary = Column(Text, nullable=True)

    # The values sent, for anyone checking later what exactly changed
    details = Column(JSON, nullable=True)

    ip_address = Column(String, nullable=True)


class UserSignIn(Base):
    """
    One row each time somebody signs in to GigEzee: how (Google or email
    and password), on which app, and from what device. Passwords never
    reach GigEzee at all - Firebase checks them - so none is stored.
    """
    __tablename__ = "user_sign_ins"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)

    user_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id"),
        nullable=False,
        index=True
    )

    # Firebase's name for the method: "google.com", "password", "phone"...
    provider = Column(String, nullable=True)

    # "member", "partner" or "admin"
    portal = Column(String, nullable=True)

    email_verified = Column(Boolean, nullable=True)

    # When Firebase actually checked the password or Google account; a
    # token refreshed later keeps the same auth_time
    auth_time = Column(DateTime, nullable=True)

    user_agent = Column(String, nullable=True)

    created_at = Column(DateTime, nullable=False, default=datetime.utcnow, index=True)


class AdminSession(Base):
    """
    A signed-in session on the admin portal. The portal holds a random
    token; only its SHA-256 is stored. Every admin request needs a live
    session as well as a valid Firebase token, so signing out (or a Super
    Admin revoking the session) ends access at once instead of when the
    Firebase token runs out. See app/admin_sessions.py.
    """
    __tablename__ = "admin_sessions"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)

    token_hash = Column(String(64), nullable=False, unique=True)

    staff_email = Column(String, nullable=False, index=True)

    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False, index=True)

    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)

    last_seen_at = Column(DateTime, nullable=False, default=datetime.utcnow)

    # The session ends here however active it is
    expires_at = Column(DateTime, nullable=False)

    revoked_at = Column(DateTime, nullable=True)

    revoked_by = Column(String, nullable=True)

    # "signed out", "idle", "revoked by ...", "replaced"
    revoke_reason = Column(String, nullable=True)

    ip_address = Column(String, nullable=True)

    user_agent = Column(String, nullable=True)
