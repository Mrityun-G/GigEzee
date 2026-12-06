"""
Recording suspicious activity (the security_events table).

record() is called wherever the backend refuses something that looks like
an attack or abuse rather than an honest mistake: a forged payment
signature, a webhook with a bad signature, a verification code locked
after too many wrong tries, an admin sign-in refused, a burst of refused
or rate-limited requests. Staff read the events in the admin portal
(GET /admin/security/events), and each one is also written to the server
log, so a log alert can be set on "SECURITY_EVENT".

Rules:
- It never raises. Losing an event must not break a payment or a booking.
- It never stores secrets: keys that look like a token, password, code or
  signature are dropped from `details`, whatever the caller passed.
- It writes at most PER_KEY rows per event type and source per minute,
  so a flood of bad requests can't flood the database too. The rest are
  counted and the count is attached to the next row that is written.
- It never waits for the database on a request's behalf. Without `db`, an
  event goes on a bounded in-memory queue and one background thread saves
  them in batches with a single connection. (The first version wrote each
  event in the request's thread; under a load test that held threads and
  connections a saturated server needed for real work.)

Nothing here bans anyone. Events are for people to review.
"""

import json
import logging
import queue
import re
import threading
import time
from collections import defaultdict, deque
from typing import Any, Optional

from app import database
from app.models.security import SecurityEvent

logger = logging.getLogger("gigezee.security")

INFO = "info"
WARNING = "warning"
CRITICAL = "critical"

WINDOW_SECONDS = 60
PER_KEY = 10

# Across every source: an attack from thousands of addresses still writes
# at most this many rows a minute (the rest go to the log only)
GLOBAL_PER_WINDOW = 120

# Dropped from details before anything is stored or logged
SECRET_KEYS = re.compile(
    r"(password|secret|token|signature|otp|authorization|cookie|cvv|card_number|^code$|_code_value$|mfa_code|^pin$|_pin$)",
    re.I,
)

_recent: dict = defaultdict(deque)
_suppressed: dict = defaultdict(int)
_all_recent: deque = deque()
_lock = threading.Lock()

# Tests point this at their own database
SessionLocal = None

# Off in tests, which read events back straight away
WRITE_IN_BACKGROUND = True

QUEUE_SIZE = 2000
BATCH_SIZE = 100

_queue: "queue.Queue" = queue.Queue(maxsize=QUEUE_SIZE)
_writer = {"thread": None, "dropped": 0, "busy": 0}
_writer_lock = threading.Lock()


def _session():
    return (SessionLocal or database.SessionLocal)()


def _clean(value: Any, depth: int = 0) -> Any:
    if depth > 3:
        return None

    if isinstance(value, dict):
        return {
            str(key)[:60]: _clean(item, depth + 1)
            for key, item in list(value.items())[:30]
            if not SECRET_KEYS.search(str(key))
        }

    if isinstance(value, (list, tuple, set)):
        return [_clean(item, depth + 1) for item in list(value)[:30]]

    if isinstance(value, (int, float, bool)) or value is None:
        return value

    return str(value)[:300]


def _allowed(event_type: str, source: str) -> tuple:
    """(write it?, how many were dropped since the last one written)."""
    now = time.monotonic()
    key = (event_type, source)

    with _lock:
        hits = _recent[key]

        while hits and now - hits[0] >= WINDOW_SECONDS:
            hits.popleft()

        while _all_recent and now - _all_recent[0] >= WINDOW_SECONDS:
            _all_recent.popleft()

        if len(hits) >= PER_KEY or len(_all_recent) >= GLOBAL_PER_WINDOW:
            _suppressed[key] += 1
            return False, 0

        hits.append(now)
        _all_recent.append(now)
        dropped = _suppressed.pop(key, 0)

        # Forget idle sources now and then, so memory can't creep up
        if len(_recent) > 5000:
            for stale in [k for k, v in _recent.items() if not v or now - v[-1] > WINDOW_SECONDS]:
                _recent.pop(stale, None)

        return True, dropped


def request_facts(request) -> dict:
    """Address, method, path and request id of a Starlette request, or {}."""
    if request is None:
        return {}

    from app.rate_limit import client_address

    try:
        state = request.scope.get("state") or {}
        return {
            "ip_address": client_address(request)[:64],
            "method": request.method[:10],
            "path": request.url.path[:300],
            "request_id": (state.get("request_id") if isinstance(state, dict) else None),
        }
    except Exception:
        return {}


def record(
    event_type: str,
    severity: str = WARNING,
    *,
    request=None,
    user=None,
    email: Optional[str] = None,
    summary: Optional[str] = None,
    details: Optional[dict] = None,
    db=None,
    facts: Optional[dict] = None,
) -> bool:
    """
    Record one event. Pass `db` to save it with the caller's own commit (when
    the request goes on to succeed); leave it out on a path that is about to
    refuse the request, and it is saved in its own transaction. Returns
    whether a row was written.
    """
    try:
        info = {**request_facts(request), **(facts or {})}
        user_id = getattr(user, "id", None)
        email = (email or getattr(user, "email", None) or "").strip().lower()[:200] or None
        source = info.get("ip_address") or email or str(user_id or "-")

        write, dropped = _allowed(event_type, source)

        if not write:
            return False

        cleaned = _clean(details or {})

        if dropped:
            cleaned["similar_events_not_stored"] = dropped

        row = SecurityEvent(
            event_type=event_type[:60],
            severity=severity if severity in (INFO, WARNING, CRITICAL) else WARNING,
            ip_address=info.get("ip_address"),
            user_id=user_id,
            email=email,
            method=info.get("method"),
            path=info.get("path"),
            request_id=info.get("request_id"),
            summary=(summary or "")[:500] or None,
            details=cleaned or None,
        )

        log = logger.error if severity == CRITICAL else logger.warning
        log("SECURITY_EVENT %s", json.dumps({
            "type": row.event_type, "severity": row.severity, "ip": row.ip_address,
            "user_id": str(user_id) if user_id else None, "path": row.path,
            "request_id": row.request_id, "summary": row.summary,
        }))

        if db is not None:
            db.add(row)
            return True

        if WRITE_IN_BACKGROUND:
            _start_writer()

            try:
                _queue.put_nowait(row)
            except queue.Full:
                _writer["dropped"] += 1
                return False

            return True

        _save([row])
        return True
    except Exception:
        logger.exception("Couldn't record security event %s", event_type)
        return False


def _save(rows: list) -> None:
    session = _session()

    try:
        session.add_all(rows)
        session.commit()
    finally:
        session.close()


def _drain(block_seconds: float) -> list:
    rows = []

    try:
        rows.append(_queue.get(timeout=block_seconds))
    except queue.Empty:
        return rows

    # Marked before anything else, so flush() never sees an empty queue and
    # an idle writer while this batch is still on its way to the database
    _writer["busy"] = 1

    while len(rows) < BATCH_SIZE:
        try:
            rows.append(_queue.get_nowait())
        except queue.Empty:
            break

    return rows


def _write_loop() -> None:
    while True:
        rows = _drain(1.0)

        if not rows:
            continue

        _writer["busy"] = len(rows)

        try:
            _save(rows)
        except Exception:
            # The database is down or saturated: these are lost, the log
            # lines written by record() are not
            logger.exception("Couldn't save %d security events", len(rows))
        finally:
            _writer["busy"] = 0


def _start_writer() -> None:
    if _writer["thread"] is not None:
        return

    with _writer_lock:
        if _writer["thread"] is None:
            thread = threading.Thread(target=_write_loop, name="security-events", daemon=True)
            thread.start()
            _writer["thread"] = thread


def flush(timeout: float = 5.0) -> None:
    """Save whatever is queued, and wait for a batch being saved (shutdown, tests)."""
    deadline = time.monotonic() + timeout

    while time.monotonic() < deadline:
        try:
            rows = [_queue.get_nowait()]
        except queue.Empty:
            rows = []

        if rows:
            try:
                _save(rows)
            except Exception:
                logger.exception("Couldn't save a security event at shutdown")
            continue

        if not _writer["busy"]:
            return

        time.sleep(0.02)


def reset_throttle() -> None:
    """Tests only: forget what has been written recently."""
    with _lock:
        _recent.clear()
        _suppressed.clear()
        _all_recent.clear()
