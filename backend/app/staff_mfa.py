"""
Two-step verification for staff (authenticator-app codes, RFC 6238 TOTP).

A staff member scans or types a secret into Google Authenticator, Microsoft
Authenticator, 1Password or similar; from then on starting an admin
session (POST /admin/session) needs the 6-digit code as well as the
Firebase sign-in. A stolen password or Google session alone no longer
opens the portal.

- The secret is encrypted at rest (Fernet, key derived from
  GIGEZEE_SECRET_KEY via app/secrets_util.py).
- A code is accepted for its own 30-second step and one step either side
  (clock drift), and never twice: the last accepted step is stored.
- MAX_FAILURES wrong codes in a row lock the account's codes for
  LOCK_MINUTES. Each refusal is a security event.
- Backup recovery codes (hashed with bcrypt) for account recovery.
- The admin_mfa_required setting: 0 optional, 1 required for Super Admins,
  2 required for every staff member. A Super Admin can reset someone's
  authenticator (lost phone); that is audited.
"""

import base64
import hashlib
import hmac
import secrets
import struct
import time
from datetime import datetime, timedelta
from typing import Optional, List
from urllib.parse import quote

import bcrypt
from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy.orm import Session

from app.app_config import setting
from app.models.security import StaffMfa
from app.secrets_util import derived_key

STEP_SECONDS = 30
DIGITS = 6
DRIFT_STEPS = 1
MAX_FAILURES = 5
LOCK_MINUTES = 15
ISSUER = "GigEzee Admin"

# Recovery codes
RECOVERY_CODE_COUNT = 10
RECOVERY_CODE_LENGTH = 8
RECOVERY_CODE_CHARS = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # No I, O, 0, 1

OPTIONAL = 0
OWNERS = 1
EVERYONE = 2

# All staff roles that exist in the system
STAFF_ROLES = {"OWNER", "ADMIN", "FINANCE", "OPERATIONS", "SUPPORT", "VIEWER"}


class MfaError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def _fernet() -> Fernet:
    return Fernet(base64.urlsafe_b64encode(derived_key("staff-mfa-secret")))


def _encrypt(secret: str) -> str:
    return _fernet().encrypt(secret.encode()).decode()


def _decrypt(token: str) -> Optional[str]:
    try:
        return _fernet().decrypt(token.encode()).decode()
    except (InvalidToken, ValueError):
        # GIGEZEE_SECRET_KEY changed since set-up: the authenticator has to
        # be set up again (a Super Admin resets it)
        return None


def new_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")


def _code_at(secret: str, step: int) -> str:
    padded = secret + "=" * (-len(secret) % 8)
    key = base64.b32decode(padded, casefold=True)
    digest = hmac.new(key, struct.pack(">Q", step), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    number = (struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF) % (10 ** DIGITS)
    return str(number).zfill(DIGITS)


def current_code(secret: str, at: Optional[float] = None) -> str:
    """The code an authenticator shows now (used by the tests)."""
    return _code_at(secret, int((at if at is not None else time.time()) // STEP_SECONDS))


def _matching_step(secret: str, code: str, at: Optional[float] = None) -> Optional[int]:
    now_step = int((at if at is not None else time.time()) // STEP_SECONDS)
    found = None

    # Every candidate is compared, so timing doesn't say which one matched
    for step in range(now_step - DRIFT_STEPS, now_step + DRIFT_STEPS + 1):
        if hmac.compare_digest(_code_at(secret, step), code):
            found = step

    return found


def normalise(code: Optional[str]) -> str:
    return "".join(ch for ch in (code or "") if ch.isdigit())[:DIGITS]


def otpauth_uri(email: str, secret: str) -> str:
    label = quote(f"{ISSUER}:{email}")
    return (
        f"otpauth://totp/{label}?secret={secret}&issuer={quote(ISSUER)}"
        f"&algorithm=SHA1&digits={DIGITS}&period={STEP_SECONDS}"
    )


def record_for(db: Session, email: str) -> Optional[StaffMfa]:
    return db.get(StaffMfa, (email or "").strip().lower())


def is_enabled(row: Optional[StaffMfa]) -> bool:
    return bool(row and row.enabled_at)


def required_for(role: Optional[str]) -> bool:
    """
    MFA is required for all staff roles (OWNER, ADMIN, FINANCE, OPERATIONS, SUPPORT, VIEWER).
    The admin_mfa_required setting still controls the enforcement level:
    0 = optional (not recommended for production)
    1 = required for OWNER only
    2 = required for ALL staff roles
    """
    level = int(setting("admin_mfa_required"))

    if level >= EVERYONE:
        # Every staff role needs two-step verification
        return role in STAFF_ROLES

    if level >= OWNERS and role == "OWNER":
        return True

    return False


def begin_setup(db: Session, email: str) -> tuple:
    """A new pending secret. Returns (secret, otpauth uri)."""
    email = email.strip().lower()
    row = record_for(db, email)

    if is_enabled(row):
        raise MfaError("mfa_already_enabled", "Two-step verification is already on for this account.")

    secret = new_secret()

    if row is None:
        row = StaffMfa(email=email, secret_encrypted=_encrypt(secret), failed_attempts=0)
        db.add(row)
    else:
        row.secret_encrypted = _encrypt(secret)
        row.created_at = datetime.utcnow()
        row.failed_attempts = 0
        row.locked_until = None
        row.last_used_step = None

    db.flush()
    return secret, otpauth_uri(email, secret)


def _check(db: Session, row: StaffMfa, code: str) -> None:
    now = datetime.utcnow()

    if row.locked_until and row.locked_until > now:
        minutes = max(int((row.locked_until - now).total_seconds() // 60) + 1, 1)
        raise MfaError(
            "mfa_locked",
            f"Too many wrong codes. Try again in {minutes} minute{'s' if minutes != 1 else ''}, "
            "or ask a Super Admin to reset your authenticator.",
        )

    secret = _decrypt(row.secret_encrypted)
    code = normalise(code)
    step = _matching_step(secret, code) if secret and len(code) == DIGITS else None

    if step is None or (row.last_used_step is not None and step <= row.last_used_step):
        row.failed_attempts = (row.failed_attempts or 0) + 1

        if row.failed_attempts >= MAX_FAILURES:
            row.locked_until = now + timedelta(minutes=LOCK_MINUTES)
            row.failed_attempts = 0

        db.flush()
        raise MfaError("mfa_invalid", "That code isn't right. Enter the current 6-digit code from your authenticator app.")

    row.last_used_step = step
    row.failed_attempts = 0
    row.locked_until = None
    db.flush()


def confirm_setup(db: Session, email: str, code: str) -> StaffMfa:
    row = record_for(db, email)

    if row is None:
        raise MfaError("mfa_not_started", "Start the set-up first.")

    if is_enabled(row):
        raise MfaError("mfa_already_enabled", "Two-step verification is already on for this account.")

    _check(db, row, code)
    row.enabled_at = datetime.utcnow()
    db.flush()
    return row


def verify(db: Session, email: str, code: Optional[str]) -> None:
    """Raises MfaError unless `code` is a fresh, right code for an enabled account."""
    row = record_for(db, email)

    if not is_enabled(row):
        raise MfaError("mfa_not_enabled", "Two-step verification isn't on for this account.")

    if not normalise(code):
        raise MfaError("mfa_required", "Enter the 6-digit code from your authenticator app.")

    _check(db, row, code)


def remove(db: Session, email: str) -> bool:
    row = record_for(db, email)

    if row is None:
        return False

    db.delete(row)
    db.flush()
    return True


def generate_recovery_codes(db: Session, email: str) -> List[str]:
    """
    Generate new backup recovery codes for a staff member.
    Returns the plain codes (shown once to the user).
    """
    row = record_for(db, email)
    if row is None:
        row = StaffMfa(email=email)
        db.add(row)

    # Generate unique recovery codes
    codes = []
    used = set()
    while len(codes) < RECOVERY_CODE_COUNT:
        code = "".join(secrets.choice(RECOVERY_CODE_CHARS) for _ in range(RECOVERY_CODE_LENGTH))
        if code not in used:
            codes.append(code)
            used.add(code)

    # Hash all codes with bcrypt
    hashed_codes = []
    for code in codes:
        hashed = bcrypt.hashpw(code.encode(), bcrypt.gensalt())
        hashed_codes.append(hashed.decode())

    # Store as newline-separated hashes
    row.recovery_codes_hash = "\n".join(hashed_codes)
    row.recovery_codes_generated_at = datetime.utcnow()
    db.flush()

    return codes


def verify_recovery_code(db: Session, email: str, code: str) -> bool:
    """
    Verify a recovery code and mark it as used (one-time use).
    Returns True if the code was valid and not previously used.
    """
    row = record_for(db, email)
    if row is None or not row.recovery_codes_hash:
        return False

    code = code.strip().upper()

    hashes = row.recovery_codes_hash.split("\n")
    for i, hashed in enumerate(hashes):
        if not hashed:
            continue
        try:
            if bcrypt.checkpw(code.encode(), hashed.encode()):
                # Mark this code as used by removing it
                hashes.pop(i)
                row.recovery_codes_hash = "\n".join(hashes)
                db.flush()
                return True
        except Exception:
            continue

    return False


def has_recovery_codes(db: Session, email: str) -> bool:
    """Check if a staff member has unused recovery codes."""
    row = record_for(db, email)
    if row is None or not row.recovery_codes_hash:
        return False
    return len([h for h in row.recovery_codes_hash.split("\n") if h]) > 0
