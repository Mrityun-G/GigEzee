"""
Arrival and completion codes, issued and checked by the backend.

- A code is 6 random digits from `secrets`. Only a salted HMAC of it is
  stored (booking_verifications.code_hash); the digits exist in memory
  long enough to be sent by SMS or returned once to the customer.
- Each code expires (otp_expiry_minutes) and locks after
  otp_max_attempts wrong tries. A booking can have at most two live codes
  per stage (the one sent by SMS and the one on the customer's screen);
  issuing a third retires the oldest.
- Issuing is capped per booking and stage (otp_max_issues_per_hour), so a
  partner can't run up SMS costs or cycle codes to guess one.
- Every issue and check is written to verification_attempts, without the
  digits.

These functions don't commit; the caller saves the change together with
whatever it is part of.
"""

import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Optional

from sqlalchemy.orm import Session

from app.app_config import setting
from app.models.verification import (
    CODE_ACTIVE, CODE_EXPIRED, CODE_LOCKED, CODE_OVERRIDDEN, CODE_SUPERSEDED,
    CODE_VERIFIED, STAGES, BookingVerification, VerificationAttempt,
)
from app.secrets_util import constant_time_equal, keyed_hash

CODE_LENGTH = 6

# The SMS code and the one on the customer's own screen
MAX_LIVE_CODES = 2


class OtpError(Exception):
    """Why a code couldn't be issued or checked, in words for the user."""

    def __init__(self, outcome: str, message: str, status_code: int = 400):
        super().__init__(message)
        self.outcome = outcome
        self.message = message
        self.status_code = status_code


@dataclass
class Actor:
    user_id: Optional[object]
    role: str
    email: Optional[str] = None
    ip: Optional[str] = None


def _new_code() -> str:
    return "".join(secrets.choice("0123456789") for _ in range(CODE_LENGTH))


def _hash(booking_id, stage: str, salt: str, code: str) -> str:
    return keyed_hash("booking-otp", f"{booking_id}:{stage}:{salt}:{code}")


def normalise(code: str) -> str:
    return "".join(ch for ch in str(code or "") if ch.isdigit())


def log_attempt(
    db: Session,
    booking_id,
    stage: str,
    action: str,
    outcome: str,
    actor: Actor,
    verification: Optional[BookingVerification] = None,
    detail: Optional[str] = None,
) -> VerificationAttempt:
    entry = VerificationAttempt(
        booking_id=booking_id,
        verification_id=verification.id if verification is not None else None,
        stage=stage,
        action=action,
        outcome=outcome,
        actor_user_id=actor.user_id,
        actor_role=actor.role,
        actor_email=actor.email,
        ip_address=actor.ip,
        detail=(detail or "")[:300] or None,
    )
    db.add(entry)
    return entry


def _expire_old(db: Session, booking_id, stage: str, now: datetime) -> list:
    """Mark run-out codes EXPIRED; return the ones still live, oldest first."""
    live = (
        db.query(BookingVerification)
        .filter(
            BookingVerification.booking_id == booking_id,
            BookingVerification.stage == stage,
            BookingVerification.status == CODE_ACTIVE,
        )
        .order_by(BookingVerification.created_at.asc())
        .with_for_update()
        .all()
    )

    still_live = []

    for row in live:
        if row.expires_at <= now:
            row.status = CODE_EXPIRED
        else:
            still_live.append(row)

    return still_live


def is_verified(db: Session, booking_id, stage: str) -> bool:
    return db.query(BookingVerification.id).filter(
        BookingVerification.booking_id == booking_id,
        BookingVerification.stage == stage,
        BookingVerification.status.in_((CODE_VERIFIED, CODE_OVERRIDDEN)),
    ).first() is not None


def issue(
    db: Session,
    booking_id,
    stage: str,
    actor: Actor,
    delivery: list,
) -> tuple:
    """
    A new code for this booking and stage. Returns (row, code); the code
    must be sent or shown at once and never stored.
    """
    if stage not in STAGES:
        raise ValueError(stage)

    if is_verified(db, booking_id, stage):
        log_attempt(db, booking_id, stage, "ISSUE", "NOT_ALLOWED", actor,
                    detail="stage already verified")
        raise OtpError("NOT_ALLOWED", "This step is already verified.", 409)

    now = datetime.utcnow()
    hour_ago = now - timedelta(hours=1)

    issued_last_hour = db.query(BookingVerification.id).filter(
        BookingVerification.booking_id == booking_id,
        BookingVerification.stage == stage,
        BookingVerification.created_at >= hour_ago,
    ).count()

    if issued_last_hour >= int(setting("otp_max_issues_per_hour")):
        log_attempt(db, booking_id, stage, "ISSUE", "RATE_LIMITED", actor)
        raise OtpError(
            "RATE_LIMITED",
            "Too many codes were sent for this job in the last hour. Please wait and try again.",
            429,
        )

    live = _expire_old(db, booking_id, stage, now)

    # Keep at most MAX_LIVE_CODES, counting the one about to be made
    for row in live[: max(0, len(live) - (MAX_LIVE_CODES - 1))]:
        row.status = CODE_SUPERSEDED

    code = _new_code()
    salt = secrets.token_hex(16)

    row = BookingVerification(
        booking_id=booking_id,
        stage=stage,
        code_hash=_hash(booking_id, stage, salt, code),
        salt=salt,
        status=CODE_ACTIVE,
        issued_by_user_id=actor.user_id,
        issued_by_role=actor.role,
        delivery=list(delivery),
        attempts=0,
        max_attempts=int(setting("otp_max_attempts")),
        expires_at=now + timedelta(minutes=setting("otp_expiry_minutes")),
        created_at=now,
    )
    db.add(row)
    db.flush()

    log_attempt(db, booking_id, stage, "ISSUE", "ISSUED", actor, row,
                detail=f"sent via {', '.join(delivery) or 'nothing'}")

    return row, code


def verify(db: Session, booking_id, stage: str, code: str, actor: Actor) -> BookingVerification:
    """
    Check a code. On success the matching code is VERIFIED and any other
    live one for the stage is retired. Raises OtpError otherwise; the
    attempt is logged either way, so the caller should commit even when
    this raises.
    """
    code = normalise(code)
    now = datetime.utcnow()

    if is_verified(db, booking_id, stage):
        log_attempt(db, booking_id, stage, "VERIFY", "NOT_ALLOWED", actor,
                    detail="stage already verified")
        raise OtpError("NOT_ALLOWED", "This step is already verified.", 409)

    live = _expire_old(db, booking_id, stage, now)

    if not live:
        last = (
            db.query(BookingVerification)
            .filter(BookingVerification.booking_id == booking_id,
                    BookingVerification.stage == stage)
            .order_by(BookingVerification.created_at.desc())
            .first()
        )
        outcome = "LOCKED" if last is not None and last.status == CODE_LOCKED else (
            "EXPIRED" if last is not None else "NO_ACTIVE_CODE"
        )
        log_attempt(db, booking_id, stage, "VERIFY", outcome, actor, last)
        message = {
            "LOCKED": "Too many wrong codes. Ask the customer for a new code.",
            "EXPIRED": "That code has expired. Ask the customer for a new code.",
            "NO_ACTIVE_CODE": "No code has been sent for this step yet.",
        }[outcome]
        raise OtpError(outcome, message, 409 if outcome == "NO_ACTIVE_CODE" else 400)

    if len(code) != CODE_LENGTH:
        for row in live:
            _wrong_try(row)
        log_attempt(db, booking_id, stage, "VERIFY", "WRONG_CODE", actor, live[-1],
                    detail="wrong length")
        _report_lock(db, booking_id, stage, live, actor)
        raise OtpError("WRONG_CODE", _wrong_message(live), 400)

    match = None

    # Compare against every live code, always, so timing says nothing
    for row in live:
        if constant_time_equal(row.code_hash, _hash(booking_id, stage, row.salt, code)):
            match = row

    if match is None:
        for row in live:
            _wrong_try(row)
        log_attempt(db, booking_id, stage, "VERIFY", "WRONG_CODE", actor, live[-1])
        _report_lock(db, booking_id, stage, live, actor)
        raise OtpError("WRONG_CODE", _wrong_message(live), 400)

    match.status = CODE_VERIFIED
    match.verified_at = now
    match.verified_by_user_id = actor.user_id

    for row in live:
        if row is not match:
            row.status = CODE_SUPERSEDED

    log_attempt(db, booking_id, stage, "VERIFY", "SUCCESS", actor, match)

    return match


def _wrong_try(row: BookingVerification) -> None:
    row.attempts = (row.attempts or 0) + 1

    if row.attempts >= (row.max_attempts or 1):
        row.status = CODE_LOCKED


def _report_lock(db: Session, booking_id, stage: str, live: list, actor: Actor) -> None:
    """Every live code for this step just locked: that many wrong guesses is worth a look."""
    if not live or any(row.status != CODE_LOCKED for row in live):
        return

    from app import security_events

    # Saved with the caller's commit, which happens even though the check failed
    security_events.record(
        "otp.locked", security_events.WARNING, db=db,
        facts={"ip_address": actor.ip, "path": f"/jobs/{stage.lower()}/verify", "method": "POST"},
        email=actor.email,
        summary=f"The {stage.lower()} code for a booking locked after too many wrong tries",
        details={"booking_id": booking_id, "stage": stage, "role": actor.role,
                 "user_id": actor.user_id, "attempts": max(row.attempts or 0 for row in live)},
    )


def _wrong_message(live: list) -> str:
    left = max((row.max_attempts or 0) - (row.attempts or 0) for row in live)

    if left <= 0:
        return "Too many wrong codes. Ask the customer for a new code."

    return f"That code is wrong. {left} {'try' if left == 1 else 'tries'} left."


def override(
    db: Session,
    booking_id,
    stage: str,
    actor: Actor,
    reason: str,
) -> BookingVerification:
    """
    Staff complete a stage without the code (a dispute, a customer with no
    phone). Recorded as OVERRIDDEN with who and why - never as a match.
    """
    now = datetime.utcnow()

    if is_verified(db, booking_id, stage):
        raise OtpError("NOT_ALLOWED", "This step is already verified.", 409)

    for row in _expire_old(db, booking_id, stage, now):
        row.status = CODE_SUPERSEDED

    salt = secrets.token_hex(16)
    row = BookingVerification(
        booking_id=booking_id,
        stage=stage,
        # A hash of nothing anyone knows: this row can never match a code
        code_hash=_hash(booking_id, stage, salt, secrets.token_hex(16)),
        salt=salt,
        status=CODE_OVERRIDDEN,
        issued_by_user_id=actor.user_id,
        issued_by_role=actor.role,
        delivery=[],
        attempts=0,
        max_attempts=0,
        expires_at=now,
        verified_at=now,
        verified_by_user_id=actor.user_id,
        override_by=actor.email,
        override_reason=reason,
        created_at=now,
    )
    db.add(row)
    db.flush()

    log_attempt(db, booking_id, stage, "OVERRIDE", "OVERRIDE", actor, row, detail=reason)

    return row


def live_code_expiry(db: Session, booking_id, stage: str) -> Optional[datetime]:
    """When the newest live code runs out, or None."""
    row = (
        db.query(BookingVerification)
        .filter(
            BookingVerification.booking_id == booking_id,
            BookingVerification.stage == stage,
            BookingVerification.status == CODE_ACTIVE,
            BookingVerification.expires_at > datetime.utcnow(),
        )
        .order_by(BookingVerification.created_at.desc())
        .first()
    )

    return row.expires_at if row else None
