"""
How people sign in to GigEzee.

Every app sign-in goes through Firebase (email and password, or Google).
The sign-in token says which method was used; the backend copies that
onto the user and keeps a short history in user_sign_ins, so staff can see
who uses Google and who uses a password, when they last signed in, and on
which app. Passwords never reach GigEzee - Firebase checks them - so
there is nothing secret here to leak.

Accounts created before this existed have no history yet. With the
Firebase service account set (FIREBASE_SERVICE_ACCOUNT, see
app/firebase_rtdb.py), Firebase's own record fills that gap.
"""

import logging
import secrets
from datetime import datetime
from typing import Iterable, Optional

from sqlalchemy.orm import Session

from app.auth import sign_in_provider
from app.models.staff import UserSignIn
from app.models.user import User

logger = logging.getLogger(__name__)


PROVIDER_LABELS = {
    "google.com": "Google",
    "password": "Email & password",
    "phone": "Phone (OTP)",
    "anonymous": "Guest",
    "custom": "Custom token",
    # Not a Firebase method: customers who book by calling GigEzee
    "ivr": "Phone call booking",
}

# How many sign-ins are kept per person
KEEP_SIGN_INS = 50


def provider_label(provider: Optional[str]) -> str:
    if not provider:
        return "Not recorded yet"

    return PROVIDER_LABELS.get(provider, provider)


def account_kind(user: User) -> Optional[str]:
    """Accounts that never sign in through Firebase at all."""
    uid = user.firebase_uid or ""

    if uid.startswith("phone:"):
        return "ivr"

    if uid.startswith("deleted:"):
        return "deleted"

    return None


def _from_epoch(seconds) -> Optional[datetime]:
    try:
        return datetime.utcfromtimestamp(int(seconds)) if seconds else None
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def record_sign_in(
    db: Session,
    user: User,
    claims: dict,
    portal: str,
    user_agent: Optional[str] = None,
) -> None:
    """
    Copy what the token says onto the user, and add a history row for a
    new sign-in. A retried request carries the same token, so the same
    auth_time on the same app isn't counted twice.
    """
    provider = sign_in_provider(claims)
    auth_time = _from_epoch(claims.get("auth_time"))
    now = datetime.utcnow()

    user.email_verified = bool(claims.get("email_verified"))
    user.sign_in_provider = provider or user.sign_in_provider
    user.last_sign_in_at = now

    if user.id is None:
        db.flush()

    latest = (
        db.query(UserSignIn)
        .filter(UserSignIn.user_id == user.id)
        .order_by(UserSignIn.created_at.desc())
        .first()
    )

    if (
        latest
        and auth_time
        and latest.auth_time == auth_time
        and latest.portal == portal
    ):
        return

    db.add(UserSignIn(
        user_id=user.id,
        provider=provider,
        portal=portal,
        email_verified=bool(claims.get("email_verified")),
        auth_time=auth_time,
        user_agent=(user_agent or "")[:300] or None,
        created_at=now,
    ))
    db.flush()

    stale = (
        db.query(UserSignIn.id)
        .filter(UserSignIn.user_id == user.id)
        .order_by(UserSignIn.created_at.desc())
        .offset(KEEP_SIGN_INS)
        .all()
    )

    if stale:
        db.query(UserSignIn).filter(
            UserSignIn.id.in_([row.id for row in stale])
        ).delete(synchronize_session=False)


# ---------------------------------------------------------
# Firebase's own record of an account
# ---------------------------------------------------------

def _ms(value) -> Optional[str]:
    try:
        return f"{datetime.utcfromtimestamp(int(value) / 1000).isoformat()}Z" if value else None
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def _safe_record(record) -> dict:
    """The parts of a Firebase account staff may see. Never password data."""
    metadata = record.user_metadata

    return {
        "uid": record.uid,
        "email": record.email,
        "email_verified": bool(record.email_verified),
        "disabled": bool(record.disabled),
        "phone_number": record.phone_number,
        "providers": [info.provider_id for info in (record.provider_data or [])],
        "created_at": _ms(metadata.creation_timestamp if metadata else None),
        "last_sign_in_at": _ms(metadata.last_sign_in_timestamp if metadata else None),
        "last_refresh_at": _ms(getattr(metadata, "last_refresh_timestamp", None) if metadata else None),
    }


def firebase_accounts(uids: Iterable[str]) -> dict:
    """
    {"available": bool, "reason": str, "accounts": {uid: record}} for up
    to 100 Firebase uids. Unavailable (no service account) is a normal
    answer, not an error: the dashboard then shows GigEzee's own history.
    """
    wanted = [
        uid for uid in dict.fromkeys(uids)
        if uid and not uid.startswith(("phone:", "deleted:"))
    ][:100]

    try:
        from firebase_admin import auth as firebase_auth
        from app.firebase_rtdb import FirebaseUnavailable, _firebase_app

        app = _firebase_app()
    except FirebaseUnavailable as error:
        return {
            "available": False,
            "reason": (
                "Firebase's own sign-in records need FIREBASE_SERVICE_ACCOUNT "
                f"on the server ({error})."
            ),
            "accounts": {},
        }
    except Exception as error:  # the SDK itself failed to load
        return {"available": False, "reason": str(error), "accounts": {}}

    if not wanted:
        return {"available": True, "reason": "", "accounts": {}}

    try:
        result = firebase_auth.get_users(
            [firebase_auth.UidIdentifier(uid) for uid in wanted],
            app=app
        )
    except Exception as error:
        return {
            "available": False,
            "reason": f"Firebase didn't answer: {error}",
            "accounts": {},
        }

    return {
        "available": True,
        "reason": "",
        "accounts": {record.uid: _safe_record(record) for record in result.users},
    }


class LoginNotCreated(Exception):
    """Firebase didn't make the login. The message is safe to show staff."""

    def __init__(self, message: str, status_code: int = 503):
        super().__init__(message)
        self.status_code = status_code


def create_password_login(email: str, name: str) -> str:
    """
    A new email-and-password Firebase login for someone staff are adding
    (a partner), and its uid. The password is random and never shown or
    stored: the person picks their own from the password-reset email the
    admin portal sends next, which also proves they own the address.
    """
    try:
        from firebase_admin import auth as firebase_auth
        from app.firebase_rtdb import FirebaseUnavailable, _firebase_app

        app = _firebase_app()
    except FirebaseUnavailable as error:
        raise LoginNotCreated(
            "Adding a partner needs FIREBASE_SERVICE_ACCOUNT on the server, "
            f"so it can make their login ({error})."
        )
    except Exception as error:  # the SDK itself failed to load
        raise LoginNotCreated(f"Firebase isn't available: {error}")

    try:
        record = firebase_auth.create_user(
            email=email,
            display_name=name,
            password=secrets.token_urlsafe(32),
            email_verified=False,
            app=app,
        )
    except firebase_auth.EmailAlreadyExistsError:
        raise LoginNotCreated(
            "This email already has a GigEzee login. Ask them to log in to "
            "the partner app with it, or use a different email.",
            status_code=409,
        )
    except Exception as error:
        raise LoginNotCreated(f"Firebase didn't make the login: {error}")

    return record.uid


def delete_login(uid: str) -> bool:
    """Undo create_password_login when the rest failed. Best effort."""
    try:
        from firebase_admin import auth as firebase_auth
        from app.firebase_rtdb import _firebase_app

        firebase_auth.delete_user(uid, app=_firebase_app())
        return True
    except Exception as error:
        logger.warning("Couldn't remove the unused Firebase login %s: %s", uid, error)
        return False


def main_provider(providers: list) -> Optional[str]:
    """The method to show when an account has more than one."""
    for preferred in ("google.com", "password", "phone"):
        if preferred in providers:
            return preferred

    return providers[0] if providers else None
