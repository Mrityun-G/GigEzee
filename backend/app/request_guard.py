"""
The outer guard every API request passes through (before routing).

1. Body size. A request body larger than the limit is refused with 413
   while it is still arriving, so a single huge upload (or a forged
   webhook of a gigabyte) can't exhaust the server's memory. Uploads
   (multipart/form-data) get GIGEZEE_MAX_UPLOAD_BYTES, everything else
   GIGEZEE_MAX_BODY_BYTES.
2. Security headers on every response: nosniff, no framing, no referrer,
   no caching of signed-in answers, HSTS over https, and a CSP that lets
   a JSON answer do nothing if a browser ever renders it.
3. A request id (X-Request-ID): taken from the caller when it looks sane,
   otherwise made here. It is in the response, the access log, error
   answers and security events, so one report can be traced end to end.
4. One access-log line per request with its status and duration; slow
   requests are logged as warnings.
5. Unexpected errors: logged with the request id, answered with a plain
   500 that names the request id and never a stack trace or driver text.
6. Bursts of refused requests (many 401s or 403s from one address in a
   few minutes) are recorded as security events: that is what probing
   for other people's records looks like.
7. Load shedding. Beyond GIGEZEE_MAX_INFLIGHT requests in progress at once,
   a new request is answered 503 "busy, try again" straight away. Without
   this a traffic spike queued without limit: callers gave up after a
   minute while the server kept working through requests nobody was
   waiting for, and even /health stopped answering (load test, hardening
   pass). Health checks are never shed.

Pure ASGI rather than BaseHTTPMiddleware: it adds almost nothing per
request and can stop a body mid-stream.
"""

import json
import logging
import os
import re
import threading
import time
import uuid
from collections import defaultdict, deque

from starlette.requests import Request

from app import security_events

logger = logging.getLogger("gigezee.access")
error_logger = logging.getLogger("gigezee.errors")


def _int_setting(name: str, default: int) -> int:
    try:
        return max(int(os.getenv(name, str(default))), 1024)
    except ValueError:
        return default


# Evidence videos can be 40 MB; the multipart wrapping adds a little
MAX_UPLOAD_BYTES = _int_setting("GIGEZEE_MAX_UPLOAD_BYTES", 45 * 1024 * 1024)

# JSON bodies are small; a booking sync with an inline photo is the largest
MAX_BODY_BYTES = _int_setting("GIGEZEE_MAX_BODY_BYTES", 2 * 1024 * 1024)

SLOW_REQUEST_MS = 2000

# Requests in progress at once before new ones are turned away with 503.
# Roughly the worker threads (40) plus a short queue behind them.
try:
    MAX_INFLIGHT = max(int(os.getenv("GIGEZEE_MAX_INFLIGHT", "120")), 1)
except ValueError:
    MAX_INFLIGHT = 120

NEVER_SHED = ("/health",)

REQUEST_ID = re.compile(r"^[A-Za-z0-9._-]{8,64}$")

# Refused requests from one address in BURST_SECONDS that count as probing
BURST_COUNT = 20
BURST_SECONDS = 300

SECURITY_HEADERS = (
    (b"x-content-type-options", b"nosniff"),
    (b"x-frame-options", b"DENY"),
    (b"referrer-policy", b"no-referrer"),
    (b"x-permitted-cross-domain-policies", b"none"),
)

JSON_CSP = b"default-src 'none'; frame-ancestors 'none'"

HSTS = b"max-age=63072000; includeSubDomains"


class BodyTooLarge(Exception):
    pass


class _Bursts:
    """Counts refused requests per address and says when one crosses the line."""

    def __init__(self):
        self._hits = defaultdict(deque)
        self._alerted = {}
        self._lock = threading.Lock()

    def add(self, kind: str, source: str) -> int:
        """Returns the count if this hit crossed the threshold (once per window), else 0."""
        now = time.monotonic()
        key = (kind, source)

        with self._lock:
            hits = self._hits[key]
            hits.append(now)

            while hits and now - hits[0] > BURST_SECONDS:
                hits.popleft()

            if len(self._hits) > 10000:
                for stale in [k for k, v in self._hits.items() if not v or now - v[-1] > BURST_SECONDS]:
                    self._hits.pop(stale, None)
                    self._alerted.pop(stale, None)

            if len(hits) >= BURST_COUNT and now - self._alerted.get(key, -BURST_SECONDS * 2) > BURST_SECONDS:
                self._alerted[key] = now
                return len(hits)

        return 0


bursts = _Bursts()


def _header(scope, name: bytes) -> str:
    for key, value in scope.get("headers") or ():
        if key == name:
            return value.decode("latin-1")
    return ""


def _json_response(status: int, body: dict, request_id: str):
    payload = json.dumps(body).encode()
    return [
        {
            "type": "http.response.start",
            "status": status,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(payload)).encode()),
                (b"x-request-id", request_id.encode()),
                *SECURITY_HEADERS,
                (b"content-security-policy", JSON_CSP),
                (b"cache-control", b"no-store"),
            ],
        },
        {"type": "http.response.body", "body": payload},
    ]


class RequestGuard:
    def __init__(self, app, max_body: int = None, max_upload: int = None, max_inflight: int = None):
        self.app = app
        self.max_body = max_body or MAX_BODY_BYTES
        self.max_upload = max_upload or MAX_UPLOAD_BYTES
        self.max_inflight = max_inflight or MAX_INFLIGHT
        self.inflight = 0

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        started = time.perf_counter()
        incoming_id = _header(scope, b"x-request-id")
        request_id = incoming_id if REQUEST_ID.match(incoming_id or "") else uuid.uuid4().hex
        scope.setdefault("state", {})["request_id"] = request_id

        content_type = _header(scope, b"content-type").lower()
        limit = self.max_upload if content_type.startswith("multipart/form-data") else self.max_body
        has_auth = bool(_header(scope, b"authorization"))
        https = scope.get("scheme") == "https" or _header(scope, b"x-forwarded-proto").lower() == "https"

        outcome = {"status": 500, "started": False}

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                outcome["status"] = message["status"]
                outcome["started"] = True
                headers = list(message.get("headers") or [])
                present = {key.lower() for key, _ in headers}

                for key, value in SECURITY_HEADERS:
                    if key not in present:
                        headers.append((key, value))

                headers.append((b"x-request-id", request_id.encode()))

                content = next((value for key, value in headers if key.lower() == b"content-type"), b"")

                if content.startswith(b"application/json") and b"content-security-policy" not in present:
                    headers.append((b"content-security-policy", JSON_CSP))

                # A signed-in answer is somebody's own data: never store it
                if has_auth and b"cache-control" not in present:
                    headers.append((b"cache-control", b"no-store"))

                if https and b"strict-transport-security" not in present:
                    headers.append((b"strict-transport-security", HSTS))

                message = {**message, "headers": headers}

            await send(message)

        async def refuse(status: int, body: dict):
            for message in _json_response(status, body, request_id):
                await send_with_headers(message)

        # Shed load before doing any work for this request
        path = scope.get("path") or ""

        if self.inflight >= self.max_inflight and not path.startswith(NEVER_SHED):
            for message in _json_response(503, {
                "detail": "GigEzee is very busy right now. Please try again in a moment.",
                "request_id": request_id,
            }, request_id):
                if message["type"] == "http.response.start":
                    message["headers"].append((b"retry-after", b"2"))
                await send(message)

            self._log(scope, 503, started, request_id)
            security_events.record(
                "server.overloaded", security_events.WARNING,
                facts={"path": path[:300], "method": scope.get("method"), "request_id": request_id},
                summary=f"Turned a request away: {self.inflight} already in progress (limit {self.max_inflight})",
                details={"in_flight": self.inflight, "limit": self.max_inflight},
            )
            return

        self.inflight += 1

        try:
            await self._guarded(scope, receive, send_with_headers, refuse, request_id, started, limit, outcome)
        finally:
            self.inflight -= 1

    async def _guarded(self, scope, receive, send_with_headers, refuse, request_id, started, limit, outcome):
        declared = _header(scope, b"content-length")

        if declared:
            if not declared.isdigit():
                await refuse(400, {"detail": "Invalid Content-Length.", "request_id": request_id})
                self._log(scope, 400, started, request_id)
                return

            if int(declared) > limit:
                await refuse(413, self._too_large_body(limit, request_id))
                self._log(scope, 413, started, request_id)
                await self._record_large(scope, int(declared), limit)
                return

        received = 0

        async def receive_counted():
            nonlocal received
            message = await receive()

            if message["type"] == "http.request":
                received += len(message.get("body") or b"")

                if received > limit:
                    raise BodyTooLarge()

            return message

        try:
            await self.app(scope, receive_counted, send_with_headers)
        except BodyTooLarge:
            if not outcome["started"]:
                await refuse(413, self._too_large_body(limit, request_id))
            outcome["status"] = 413
            await self._record_large(scope, received, limit)
        except Exception:
            error_logger.exception(
                "Unhandled error on %s %s (request %s)", scope.get("method"), scope.get("path"), request_id
            )

            # Half an answer has gone out: let the server close the connection
            if outcome["started"]:
                raise

            await refuse(500, {
                "detail": "Something went wrong on our side. Please try again.",
                "request_id": request_id,
            })
            outcome["status"] = 500
        finally:
            self._log(scope, outcome["status"], started, request_id)

        if outcome["status"] in (401, 403):
            self._watch_refusals(scope, outcome["status"], request_id)

    @staticmethod
    def _too_large_body(limit: int, request_id: str) -> dict:
        return {
            "detail": f"That request is too large (the limit is {limit // (1024 * 1024) or 1} MB).",
            "request_id": request_id,
        }

    @staticmethod
    def _log(scope, status: int, started: float, request_id: str) -> None:
        elapsed_ms = round((time.perf_counter() - started) * 1000, 1)
        line = json.dumps({
            "method": scope.get("method"),
            # The path only: a query string can carry a signed link
            "path": scope.get("path"),
            "status": status,
            "ms": elapsed_ms,
            "request_id": request_id,
        })

        if elapsed_ms >= SLOW_REQUEST_MS:
            logger.warning("SLOW_REQUEST %s", line)
        else:
            logger.info("REQUEST %s", line)

    @staticmethod
    async def _record_large(scope, size: int, limit: int) -> None:
        # Queued for the background writer; never waits on the database
        security_events.record(
            "request.too_large", security_events.INFO,
            request=Request(scope),
            summary=f"Refused a {size:,}-byte request body (limit {limit:,})",
            details={"bytes": size, "limit": limit},
        )

    @staticmethod
    def _watch_refusals(scope, status: int, request_id: str) -> None:
        request = Request(scope)
        facts = security_events.request_facts(request)
        kind = "auth.rejected_burst" if status == 401 else "access.denied_burst"
        count = bursts.add(kind, facts.get("ip_address") or "unknown")

        if count:
            what = "sign-in tokens refused" if status == 401 else "requests refused as not theirs"
            security_events.record(
                kind, security_events.WARNING,
                request=request,
                summary=f"{count} {what} from one address in {BURST_SECONDS // 60} minutes",
                details={"count": count, "window_seconds": BURST_SECONDS, "last_status": status},
            )
