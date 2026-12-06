"""
Request limits.

Without these, one script can hammer sign-ups, flood the escalation queue
or walk the booking endpoints as fast as the network allows. The counters
live in this process's memory, which is enough for GigEzee's single Render
instance; move them to Redis before running more than one worker, or each
worker will allow the full quota on its own.

Every request is counted twice:
- against its group (sign-in, payment, code check, upload, other write,
  read), per signed-in caller, or per network address when signed out;
- against a ceiling per network address, whatever token it carries, so
  made-up bearer tokens can't buy a fresh allowance each.

The network address is the one Render's proxy saw (client_address), never
the first X-Forwarded-For entry, which the caller writes themselves.

Every limit is a "requests/seconds" setting, e.g. GIGEZEE_RATE_WRITE=60/60.
"""

import re
import threading
import time
from collections import defaultdict, deque
from typing import Deque, Dict, Optional, Tuple

from starlette.requests import Request
from starlette.responses import JSONResponse

from app.config import _setting


def _limit(name: str, default: str) -> Tuple[int, int]:
    """A "requests/seconds" setting, e.g. GIGEZEE_RATE_WRITE=60/60."""
    # _setting reads both the GIGEZEE_ and the older KOODAM_ prefix, so a
    # deployment configured before the rename keeps its limits.
    raw = _setting(name, default)

    try:
        count, window = raw.split("/")
        return max(int(count), 1), max(int(window), 1)
    except (ValueError, AttributeError):
        count, window = default.split("/")
        return int(count), int(window)


# Anything that creates an account, starts an admin session or sends an
# email: the expensive, abusable paths. Deliberately tight.
AUTH_LIMIT = _limit("GIGEZEE_RATE_AUTH", "10/60")

# Writes: bookings, syncs, complaints, profile edits.
WRITE_LIMIT = _limit("GIGEZEE_RATE_WRITE", "90/60")

# Reads by a signed-in user. The app polls a few of these, so this is generous.
READ_LIMIT = _limit("GIGEZEE_RATE_READ", "300/60")

# Opening, confirming or reporting a payment, and cash confirmations
PAYMENT_LIMIT = _limit("GIGEZEE_RATE_PAYMENT", "20/60")

# Photo, video and document uploads
UPLOAD_LIMIT = _limit("GIGEZEE_RATE_UPLOAD", "30/60")

# Arrival and completion code checks, and staff two-step codes, on top of
# each code's own lock after a few wrong tries
CODE_LIMIT = _limit("GIGEZEE_RATE_CODE", "15/60")

# Razorpay's webhook, by address (Razorpay can send bursts)
WEBHOOK_LIMIT = _limit("GIGEZEE_RATE_WEBHOOK", "300/60")

# Signed-out reads (the landing page's /config, /services), by address.
# Mobile networks put many people behind one address, hence generous.
PUBLIC_LIMIT = _limit("GIGEZEE_RATE_PUBLIC", "600/60")

# Everything from one network address, signed in or not
IP_LIMIT = _limit("GIGEZEE_RATE_IP", "3000/60")

# Paths that never count against anyone - uptime pings and the phone
# provider's webhook, which has its own signature check.
EXEMPT_PREFIXES = ("/health", "/ivr/twilio")

# POSTs that get the strict allowance
AUTH_PREFIXES = ("/users/sync", "/users/", "/client-errors", "/admin/session")

PAYMENT_PATHS = ("/payments/create-order", "/payments/verify", "/payments/failed", "/payments/cash")

WEBHOOK_PATHS = ("/payments/webhook",)

CODE_PATHS = re.compile(r"^/jobs/[^/]+/(arrival|completion)/verify$|^/admin/mfa/")

WRITE_METHODS = ("POST", "PATCH", "PUT", "DELETE")

# Open to anyone, so counted by network address: a made-up bearer token
# would otherwise be a fresh allowance on every request
ADDRESS_COUNTED = ("/client-errors", "/payments/webhook")

# How many proxies in front of the API append to X-Forwarded-For (Render:
# one). The address that many places from the end is the one a proxy saw;
# anything before it was sent by the caller and can be made up.
try:
    TRUSTED_PROXY_HOPS = max(int(_setting("GIGEZEE_TRUSTED_PROXY_HOPS", "1")), 0)
except ValueError:
    TRUSTED_PROXY_HOPS = 1


def _bucket_for(request: Request) -> Optional[Tuple[str, int, int]]:
    path = request.url.path
    method = request.method

    if any(path.startswith(prefix) for prefix in EXEMPT_PREFIXES):
        return None

    if method == "OPTIONS":
        return None

    if method == "POST":
        if path in WEBHOOK_PATHS:
            return "webhook", *WEBHOOK_LIMIT

        if path in AUTH_PREFIXES:
            return "auth", *AUTH_LIMIT

        if path in PAYMENT_PATHS:
            return "payment", *PAYMENT_LIMIT

        if CODE_PATHS.match(path):
            return "code", *CODE_LIMIT

    if method in WRITE_METHODS:
        if request.headers.get("content-type", "").lower().startswith("multipart/form-data"):
            return "upload", *UPLOAD_LIMIT

        return "write", *WRITE_LIMIT

    return "read", *READ_LIMIT


def client_address(request: Request) -> str:
    """
    The caller's address as the nearest trusted proxy saw it. Proxies
    append to X-Forwarded-For, so its first entries are whatever the
    caller chose to send; only the ones the proxies added can be trusted.
    """
    hops = [part.strip() for part in request.headers.get("X-Forwarded-For", "").split(",") if part.strip()]

    if TRUSTED_PROXY_HOPS and len(hops) >= TRUSTED_PROXY_HOPS:
        return hops[-TRUSTED_PROXY_HOPS][:64]

    return request.client.host if request.client else "unknown"


def client_key(request: Request) -> str:
    """
    Who to count against. The signed-in user if we can tell cheaply,
    otherwise the caller's address.
    """
    if request.url.path.startswith(ADDRESS_COUNTED):
        return f"ip:{client_address(request)}"

    auth = request.headers.get("Authorization", "")

    if auth.lower().startswith("bearer ") and len(auth) > 40:
        # The token's own tail, not the uid: verifying the signature here
        # would double the crypto work on every single request. Tokens
        # rotate hourly, which is fine for a per-minute window. A made-up
        # token only reaches routes that then refuse it, and still counts
        # against its address's ceiling.
        return f"t:{auth[-24:]}"

    return f"ip:{client_address(request)}"


class RateLimitMiddleware:
    def __init__(self, app):
        self.app = app
        self._hits: Dict[Tuple[str, str], Deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()
        self._last_sweep = time.monotonic()

    def _sweep(self, now: float) -> None:
        """Drop buckets nobody has touched, so memory can't creep up."""
        if now - self._last_sweep < 300:
            return

        self._last_sweep = now

        for key in list(self._hits):
            if not self._hits[key] or now - self._hits[key][-1] > 3600:
                del self._hits[key]

    def _over_limit(self, key: str, bucket: str, count: int, window: int):
        now = time.monotonic()

        with self._lock:
            self._sweep(now)

            hits = self._hits[(key, bucket)]

            while hits and now - hits[0] >= window:
                hits.popleft()

            if len(hits) >= count:
                return int(window - (now - hits[0])) + 1

            hits.append(now)
            return None

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request = Request(scope)
        limit = _bucket_for(request)

        if limit is None:
            await self.app(scope, receive, send)
            return

        bucket, count, window = limit
        address = client_address(request)
        retry_after = self._over_limit(f"ip:{address}", "ip", *IP_LIMIT)
        refused_bucket = "ip"

        if retry_after is None:
            key = client_key(request)

            if bucket == "read" and key.startswith("ip:"):
                bucket, (count, window) = "public", PUBLIC_LIMIT

            retry_after = self._over_limit(key, bucket, count, window)
            refused_bucket = bucket

        if retry_after is None:
            await self.app(scope, receive, send)
            return

        response = JSONResponse(
            status_code=429,
            content={
                "detail": (
                    "You're doing that too quickly. Please wait a "
                    "moment and try again."
                )
            },
            headers={"Retry-After": str(retry_after)}
        )
        await response(scope, receive, send)

        from app import security_events

        # Queued for the background writer: a refused request never waits
        # on the database
        security_events.record(
            "rate_limit.exceeded", security_events.INFO,
            request=request,
            summary=f"Rate limit reached ({refused_bucket})",
            details={"bucket": refused_bucket, "retry_after": retry_after},
        )
