"""
Server-side sessions for the admin portal.

The portal starts a session right after Firebase sign-in
(POST /admin/session) and sends its token on every request in the
X-Admin-Session header. The backend stores only the token's SHA-256.
A session ends when the staff member signs out, when it has been idle for
admin_session_idle_minutes, after ABSOLUTE_HOURS whatever happens, or
when a Super Admin revokes it. Removing a staff member ends their sessions.

Without this, signing out of the portal only forgot the token in the
browser: a copied Firebase token kept working for up to an hour.
"""

import hashlib
import os
import secrets
from datetime import datetime, timedelta
from typing import Optional

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.app_config import setting
from app.models.staff import AdminSession

HEADER = "X-Admin-Session"

ABSOLUTE_HOURS = 12

# Write last_seen_at at most this often, so every request isn't a write
TOUCH_SECONDS = 60

# Switched off only by the older test suites, which predate sessions
REQUIRED = (os.getenv("GIGEZEE_ADMIN_SESSIONS") or "1").strip() != "0"


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def start(db: Session, user, email: str, ip: Optional[str], user_agent: Optional[str]) -> tuple:
    """A new session for this staff member. Returns (row, token)."""
    token = secrets.token_urlsafe(32)
    now = datetime.utcnow()

    row = AdminSession(
        token_hash=_hash(token),
        staff_email=email.strip().lower(),
        user_id=user.id,
        created_at=now,
        last_seen_at=now,
        expires_at=now + timedelta(hours=ABSOLUTE_HOURS),
        ip_address=ip,
        user_agent=(user_agent or "")[:300] or None,
    )
    db.add(row)
    db.flush()

    return row, token


def _error(code: str, message: str) -> HTTPException:
    return HTTPException(status_code=401, detail={"code": code, "message": message})


def check(db: Session, user, token: Optional[str]) -> AdminSession:
    """The live session for this token and user, or a 401."""
    if not token:
        raise _error("admin_session_required", "Please sign in to the admin portal again.")

    row = db.query(AdminSession).filter(AdminSession.token_hash == _hash(token)).first()

    if row is None or row.user_id != user.id:
        raise _error("admin_session_required", "Please sign in to the admin portal again.")

    now = datetime.utcnow()

    if row.revoked_at is not None:
        raise _error("admin_session_expired", "This session has ended. Please sign in again.")

    idle = timedelta(minutes=setting("admin_session_idle_minutes"))

    if now >= row.expires_at or now - row.last_seen_at > idle:
        row.revoked_at = now
        row.revoke_reason = "expired" if now >= row.expires_at else "idle"
        db.commit()
        raise _error(
            "admin_session_expired",
            "You were signed out after a period without activity. Please sign in again.",
        )

    if (now - row.last_seen_at).total_seconds() >= TOUCH_SECONDS:
        row.last_seen_at = now
        db.commit()

    return row


def current(db: Session, user, token: Optional[str]) -> Optional[AdminSession]:
    if not token:
        return None

    row = db.query(AdminSession).filter(AdminSession.token_hash == _hash(token)).first()
    return row if row is not None and row.user_id == user.id else None


def revoke(row: AdminSession, by: str, reason: str) -> None:
    if row.revoked_at is None:
        row.revoked_at = datetime.utcnow()
        row.revoked_by = by
        row.revoke_reason = reason[:200]


def revoke_all_for(db: Session, email: str, by: str, reason: str) -> int:
    rows = db.query(AdminSession).filter(
        AdminSession.staff_email == email.strip().lower(),
        AdminSession.revoked_at.is_(None),
    ).all()

    for row in rows:
        revoke(row, by, reason)

    return len(rows)


def is_live(row: AdminSession) -> bool:
    now = datetime.utcnow()
    idle = timedelta(minutes=setting("admin_session_idle_minutes"))
    return row.revoked_at is None and now < row.expires_at and now - row.last_seen_at <= idle
