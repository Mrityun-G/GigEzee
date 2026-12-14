"""
Security records: suspicious events, and staff two-step verification.

Both tables are written only by the backend. Row level security is switched
on for every public table at each start (migrations/004_integrity.sql), so
neither is readable through Supabase's public REST API.
"""

from datetime import datetime
import uuid

from sqlalchemy import JSON, BigInteger, Column, DateTime, Integer, String
from sqlalchemy.dialects.postgresql import UUID

from app.database import Base


class SecurityEvent(Base):
    """
    Something that may be an attack or abuse: a rejected payment signature,
    a forged webhook, a locked verification code, a refused admin sign-in,
    a burst of refused requests. Written by app/security_events.py, never
    edited afterwards; staff read them in the admin portal.

    Never holds a password, token, code, card number or file contents.
    """
    __tablename__ = "security_events"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)

    created_at = Column(DateTime, nullable=False, default=datetime.utcnow, index=True)

    # e.g. payment.signature_invalid, admin.login_failed, rate_limit.exceeded
    event_type = Column(String(60), nullable=False, index=True)

    # info, warning or critical
    severity = Column(String(10), nullable=False, default="warning", index=True)

    ip_address = Column(String(64), nullable=True, index=True)

    user_id = Column(UUID(as_uuid=True), nullable=True, index=True)

    email = Column(String, nullable=True)

    method = Column(String(10), nullable=True)

    path = Column(String(300), nullable=True)

    # Which request this was, as in the X-Request-ID response header and
    # the server log
    request_id = Column(String(64), nullable=True)

    summary = Column(String(500), nullable=True)

    details = Column(JSON, nullable=True)


class StaffMfa(Base):
    """
    A staff member's authenticator app (TOTP, RFC 6238). The shared secret is
    encrypted with a key derived from GIGEZEE_SECRET_KEY (app/staff_mfa.py),
    so a copy of the table alone can't produce codes.

    Also stores hashed backup recovery codes for account recovery.
    """
    __tablename__ = "staff_mfa"

    # Lower-cased staff email, as in admin_staff and GIGEZEE_ADMIN_EMAILS
    email = Column(String, primary_key=True)

    secret_encrypted = Column(String, nullable=False)

    # Null while set-up waits for the first code
    enabled_at = Column(DateTime, nullable=True)

    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)

    # The 30-second step of the last accepted code; a code is never accepted
    # twice, so one read over someone's shoulder can't be replayed
    last_used_step = Column(BigInteger, nullable=True)

    # Wrong codes in a row; reset by a right one
    failed_attempts = Column(Integer, nullable=False, default=0)

    locked_until = Column(DateTime, nullable=True)

    # Backup recovery codes (hashed with bcrypt)
    recovery_codes_hash = Column(String, nullable=True)

    # When recovery codes were last generated
    recovery_codes_generated_at = Column(DateTime, nullable=True)
