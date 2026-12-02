"""
The server's own secret, for hashing verification codes and signing
short-lived file links.

Set GIGEZEE_SECRET_KEY to a long random value (python -c "import secrets;
print(secrets.token_urlsafe(48))"). Without it the key is derived from
DATABASE_URL, which is secret and the same on every worker and restart,
so codes keep working; a warning says to set a proper one. Changing the
key only invalidates codes and links that are still live (minutes).
"""

import hashlib
import hmac
import logging
import os

from app.config import DATABASE_URL

logger = logging.getLogger(__name__)

_warned = False


def _master_key() -> bytes:
    global _warned

    value = (os.getenv("GIGEZEE_SECRET_KEY") or "").strip()

    if value:
        return value.encode()

    if not _warned:
        logger.warning(
            "GIGEZEE_SECRET_KEY is not set; deriving the code-hashing key from "
            "DATABASE_URL. Set GIGEZEE_SECRET_KEY to a long random value."
        )
        _warned = True

    return hashlib.sha256(f"gigezee:{DATABASE_URL or 'local'}".encode()).digest()


def derived_key(purpose: str) -> bytes:
    """A separate key for each use, so one leak doesn't expose another."""
    return hmac.new(_master_key(), purpose.encode(), hashlib.sha256).digest()


def keyed_hash(purpose: str, message: str) -> str:
    return hmac.new(derived_key(purpose), message.encode(), hashlib.sha256).hexdigest()


def constant_time_equal(a: str, b: str) -> bool:
    return hmac.compare_digest((a or "").encode(), (b or "").encode())
