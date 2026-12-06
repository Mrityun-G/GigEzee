"""Security hardening tests (reports/hardening/SECURITY_AUDIT.md).

Each block names the finding it guards (SEC-xx), so a failure points at the
audit entry that explains it.

  SEC-01  forged "accepted" bookings can't get a partner penalised
  SEC-02  cash bills come from the server, not the live order
  SEC-03  request bodies are capped while they arrive
  SEC-04  rate limits: no fresh allowance from made-up tokens or headers
  SEC-05  staff two-step verification
  SEC-06  security events: recorded, scrubbed, throttled, staff-only
  SEC-07  payments: forged signatures and order swaps are events; Pay reuses
          its order; an earlier order of the same booking is accepted
  SEC-08  uploads checked by their bytes; file names cleaned
  SEC-09  audit log address can't be spoofed
  SEC-10  masked database columns can't be searched or sorted
  SEC-11  refunds can need a second approver
  SEC-12  partner bookability, verified-partner rule, booking rate cap
  SEC-13  security headers, request ids, safe 500s
  SEC-14  start-up configuration check names settings, never values

Throwaway in-memory SQLite; Razorpay and Firebase are fakes. Nothing leaves
this process. Run with: npm test (from the project folder)
"""
import hashlib
import hmac
import io
import json
import os
import secrets as pysecrets
import sys
import threading
import time
import uuid
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import create_engine, event
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool


@compiles(JSONB, "sqlite")
def _jsonb(type_, compiler, **kw):
    return "JSON"


os.environ.update({"RAZORPAY_WEBHOOK_SECRET": "whsec_test", "GIGEZEE_SECRET_KEY": "test-secret-key-for-hardening-suite-0123456789"})

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.auth import current_firebase_claims, current_firebase_uid
from app.database import Base, get_db
import app.models  # noqa: F401
import app.app_config as app_config
import app.authz as authz
import app.firebase_rtdb as firebase_rtdb
from app import admin_sessions, escalations, evidence_store, lifecycle, messaging, otp, security_events, staff_mfa
from app.models.verification import ARRIVAL
from app.models.booking import Booking
from app.models.booking_detail import BookingDetail
from app.models.escalation import PartnerEscalation
from app.models.finance import PaymentTransaction
from app.models.partner import Partner
from app.models.partner_document import PartnerDocument
from app.models.partner_service import PartnerService
from app.models.security import SecurityEvent, StaffMfa
from app.models.service import Service
from app.models.staff import AdminAuditLog, AdminSession, StaffMember
from app.models.user import User
from app.service_catalog import sync_service_catalog

engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})


@event.listens_for(engine, "connect")
def _pg_funcs(conn, _):
    conn.create_function("greatest", -1, lambda *a: max(x for x in a if x is not None))
    conn.create_function("timezone", 2, lambda tz, ts: ts)
    conn.create_function("make_interval", -1, lambda *a: 0)


Base.metadata.create_all(engine)
TestSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

app_config.SessionLocal = TestSession
app_config.CACHE_SECONDS = 10 ** 9
security_events.SessionLocal = TestSession
# Written at once, so each check can read its event straight back
security_events.WRITE_IN_BACKGROUND = False
_forget = app_config.forget_cached_values


def _forget_and_reload():
    _forget()
    app_config._values()


app_config.forget_cached_values = _forget_and_reload


def _no_firebase():
    raise firebase_rtdb.FirebaseUnavailable("switched off in tests")


firebase_rtdb._firebase_app = _no_firebase
lifecycle.write_live_order = lambda order_id, fields: True
messaging.sms_sender = lambda to, body: "SM-test"
authz.ADMIN_EMAILS = {"owner@gigezee.in"}
evidence_store.USE_SUPABASE = False
admin_sessions.REQUIRED = True

from app.routers import (
    admin_core, admin_dashboard, admin_disputes, admin_evidence, admin_finance, admin_insight,
    admin_jobs, admin_money, admin_ops, admin_people, app_config as config_r, booking, booking_sync,
    client_errors, diagnosis, emergency, escalations as escalations_r, ivr, jobs, me, partner,
    partner_service, payment, payouts, photo, review, service, speech, user,
)
from app.request_guard import RequestGuard
from app import rate_limit

# ---------------------------------------------------------------- fakes
RAZORPAY_ORDERS = []
RAZORPAY_PAYMENTS = {}


def fake_razorpay(method, path, payload=None, **kwargs):
    if method == "POST" and path == "/orders":
        RAZORPAY_ORDERS.append(payload)
        return {"id": f"order_H{len(RAZORPAY_ORDERS)}", "amount": payload["amount"], "currency": "INR"}
    if method == "GET" and path.startswith("/payments/"):
        return RAZORPAY_PAYMENTS[path.split("/")[2]]
    raise AssertionError(f"unexpected Razorpay call {method} {path}")


payment.razorpay_request = fake_razorpay
admin_finance.razorpay_request = fake_razorpay
payment.RAZORPAY_KEY_SECRET = "test_secret"
payment.RAZORPAY_KEY_ID = "rzp_test_x"

LIVE_ORDERS = {}


class FakeRef:
    def __init__(self, path):
        self.path = path

    def transaction(self, fn):
        key = self.path.split("/", 1)[1]
        LIVE_ORDERS[key] = fn(dict(LIVE_ORDERS.get(key) or {}) or None)
        return LIVE_ORDERS[key]


payment.rtdb = lambda path: FakeRef(path)


def sign(order_id, payment_id):
    return hmac.new(b"test_secret", f"{order_id}|{payment_id}".encode(), hashlib.sha256).hexdigest()


ROUTERS = (user, partner, service, partner_service, booking, review, emergency, booking_sync, payment,
           payouts, escalations_r, ivr, photo, diagnosis, me, config_r, client_errors, speech, jobs,
           admin_core, admin_people, admin_ops, admin_money, admin_insight, admin_jobs, admin_evidence,
           admin_finance, admin_disputes, admin_dashboard)

api = FastAPI()
for module in ROUTERS:
    api.include_router(module.router)


@api.get("/boom")
def _boom():
    raise RuntimeError("database password=hunter2 exploded")


# The request guard as in main.py; rate limits are tested on their own app
# below, since this suite makes far more requests a minute than any person
api.add_middleware(RequestGuard)


def _db():
    s = TestSession()
    try:
        yield s
    finally:
        s.close()


api.dependency_overrides[get_db] = _db
client = TestClient(api, raise_server_exceptions=False)

passed = failed = 0


def check(name, cond, info=""):
    global passed, failed
    if cond:
        passed += 1
        print("PASS", name)
    else:
        failed += 1
        print("FAIL", name, "|", str(info)[:400])


def as_user(uid, email=None, verified=True):
    claims = {"sub": uid, "email": email, "email_verified": verified, "name": uid,
              "auth_time": int(datetime.utcnow().timestamp()), "firebase": {"sign_in_provider": "password"}}
    api.dependency_overrides[current_firebase_claims] = lambda: claims
    api.dependency_overrides[current_firebase_uid] = lambda: uid


def events(event_type):
    with TestSession() as s:
        return s.query(SecurityEvent).filter(SecurityEvent.event_type == event_type).all()


def set_setting(key, value):
    with TestSession() as s:
        app_config.save_value(s, key, value, "test")


# ---------------------------------------------------------------- data
db = TestSession()
sync_service_catalog(db)
app_config.seed_app_config(db)
app_config._values()
set_setting("gstin", "")
set_setting("gst_percent", 0)

plumbing = db.query(Service).filter(Service.is_active.is_(True), Service.price > 100).order_by(Service.price).first()
PRICE = float(plumbing.price)
FULL = PRICE + app_config.setting("trust_fee")


def make_user(uid, name, role="MEMBER", email=None):
    u = User(firebase_uid=uid, name=name, email=email or f"{uid}@example.com", role=role,
             phone=f"+9190000{abs(hash(uid)) % 100000:05d}", email_verified=True)
    db.add(u)
    db.flush()
    return u


def make_partner(uid, name, id_status="VERIFIED", suspended=False):
    u = make_user(uid, name, role="PARTNER")
    p = Partner(user_id=u.id, experience_years=3, hourly_rate=0.0, is_online=True, is_verified=True,
                latitude=12.97, longitude=77.59, last_seen_at=datetime.utcnow(), id_check_status=id_status,
                suspended_until=datetime.utcnow() + timedelta(days=3) if suspended else None)
    db.add(p)
    db.flush()
    db.add(PartnerService(partner_id=p.id, service_id=plumbing.id, is_active=True, experience_years=3))
    return u, p


cust_a = make_user("cust-a", "Customer A")
cust_b = make_user("cust-b", "Customer B")
cust_c = make_user("cust-c", "Customer C")
p_user_a, partner_a = make_partner("partner-a", "Partner A")
_, partner_unverified = make_partner("partner-new", "New Partner", id_status="NOT_SUBMITTED")
_, partner_suspended = make_partner("partner-susp", "Suspended Partner", suspended=True)
make_user("owner", "Owner", email="owner@gigezee.in")
make_user("fin", "Finance Staff", email="fin@gigezee.in")
make_user("viewer", "Viewer Staff", email="viewer@gigezee.in")
db.add(StaffMember(email="fin@gigezee.in", role="FINANCE", active=True, added_by="owner@gigezee.in"))
db.add(StaffMember(email="viewer@gigezee.in", role="VIEWER", active=True, added_by="owner@gigezee.in"))
db.commit()

IDS = {k: str(v) for k, v in {
    "cust_a": cust_a.id, "cust_b": cust_b.id, "cust_c": cust_c.id, "partner_a": partner_a.id,
    "partner_unverified": partner_unverified.id, "partner_suspended": partner_suspended.id, "service": plumbing.id,
}.items()}


def body(order_id, customer, partner_id, **extra):
    data = {
        "firebase_order_id": order_id, "customer_id": IDS[customer], "partner_id": partner_id,
        "service_id": IDS["service"], "booking_status": "PENDING", "current_step": 1,
        "address": "1 Test Street", "latitude": 12.97, "longitude": 77.59,
        "total_amount": FULL, "gst_percent": 0, "cgst": 0, "sgst": 0, "payment_status": "PENDING",
        "extra_charges": [],
    }
    data.update(extra)
    return data


def sync(uid, payload):
    as_user(uid)
    return client.post("/bookings/sync", json=payload)


def booking_of(order_id):
    with TestSession() as s:
        detail = s.query(BookingDetail).filter(BookingDetail.firebase_order_id == order_id).first()
        return (s.get(Booking, detail.booking_id) if detail else None), detail


def staff_headers(uid, email, mfa_code=None, forwarded=None):
    as_user(uid, email)
    headers = {"X-Forwarded-For": forwarded} if forwarded else {}
    r = client.post("/admin/session", json={"mfa_code": mfa_code} if mfa_code else None, headers=headers)
    token = r.json().get("session_token") if r.status_code == 200 else None
    return ({"X-Admin-Session": token} if token else {}), r


# =============================================================== SEC-01
print("\n--- SEC-01: a customer can't plant an 'accepted' job on a partner ---")
long_ago = (datetime.utcnow() - timedelta(hours=6)).isoformat() + "Z"
r = sync("cust-a", body("ord-plant", "cust_a", IDS["partner_a"], booking_status="ACCEPTED",
                        current_step=3, scheduled_at=long_ago))
planted, _ = booking_of("ord-plant")
check("the customer's sync records the booking", r.status_code == 200, r.text)
check("...as a request, not as accepted", planted and planted.status == "PENDING", planted and planted.status)
check("...and not backdated", planted and planted.booking_time >= datetime.utcnow() - timedelta(minutes=31),
      planted and planted.booking_time)

r = sync("cust-a", body("ord-plant", "cust_a", IDS["partner_a"], booking_status="ACCEPTED", current_step=3,
                        scheduled_at=long_ago))
check("a later customer sync can't mark it accepted either", booking_of("ord-plant")[0].status == "PENDING",
      booking_of("ord-plant")[0].status)
check("...or move its time into the past",
      booking_of("ord-plant")[0].booking_time >= datetime.utcnow() - timedelta(minutes=31))

with TestSession() as s:
    escalations.sweep(s)
    strikes = s.query(PartnerEscalation).filter(PartnerEscalation.partner_id == partner_a.id).count()
check("the overdue-job sweep penalises nobody for it", strikes == 0, strikes)

r = sync("partner-a", body("ord-plant", "cust_a", IDS["partner_a"], booking_status="ACCEPTED", current_step=3,
                           scheduled_at=long_ago))
check("the partner's own app records the accept", booking_of("ord-plant")[0].status == "ACCEPTED",
      booking_of("ord-plant")[0].status)
check("...and a backdated time from the live order is still ignored",
      booking_of("ord-plant")[0].booking_time >= datetime.utcnow() - timedelta(minutes=31))
with TestSession() as s:
    escalations.sweep(s)
    strikes = s.query(PartnerEscalation).filter(PartnerEscalation.partner_id == partner_a.id).count()
check("...so accepting it doesn't get the partner a strike", strikes == 0, strikes)

r = sync("cust-a", body("ord-plant", "cust_a", IDS["partner_a"], booking_status="CANCELLED", current_step=3))
check("the customer can still cancel", booking_of("ord-plant")[0].status == "CANCELLED", booking_of("ord-plant")[0].status)

# =============================================================== SEC-12
print("\n--- SEC-12: bookable partners, verified-partner rule, booking rate cap ---")
r = sync("cust-b", body("ord-susp", "cust_b", IDS["partner_suspended"]))
check("a suspended partner can't be booked", r.status_code == 409, f"{r.status_code} {r.text}")

r = sync("cust-b", body("ord-unver-1", "cust_b", IDS["partner_unverified"]))
check("an unverified partner can be booked while the rule is off", r.status_code == 200, r.text)
set_setting("require_verified_partner", 1)
check("with the rule on, can_take_bookings refuses an unverified partner",
      not escalations.can_take_bookings(partner_unverified) and escalations.can_take_bookings(partner_a))
r = sync("cust-b", body("ord-unver-2", "cust_b", IDS["partner_unverified"]))
check("...and a new booking with them is refused", r.status_code == 409, f"{r.status_code} {r.text}")
r = sync("cust-b", body("ord-ver", "cust_b", IDS["partner_a"]))
check("...while an ID-verified partner is booked as usual", r.status_code == 200, r.text)
set_setting("require_verified_partner", 0)

set_setting("max_bookings_per_hour", 3)
codes = [sync("cust-c", body(f"ord-flood-{i}", "cust_c", IDS["partner_a"])).status_code for i in range(5)]
check("bookings past the hourly cap are refused (429)", codes[:3] == [200, 200, 200] and codes[3] == 429, codes)
check("...and recorded as a security event", len(events("booking.rate_exceeded")) >= 1)
r = sync("partner-a", body("ord-flood-0", "cust_c", IDS["partner_a"], booking_status="ACCEPTED", current_step=2))
check("...without stopping updates to bookings already made", r.status_code == 200, r.text)
set_setting("max_bookings_per_hour", 10)

# =============================================================== SEC-02
print("\n--- SEC-02: cash bills come from the server ---")
sync("cust-a", body("ord-cash", "cust_a", IDS["partner_a"]))
sync("partner-a", body("ord-cash", "cust_a", IDS["partner_a"], booking_status="ACCEPTED", current_step=4))
with TestSession() as s:
    d = s.query(BookingDetail).filter_by(firebase_order_id="ord-cash").one()
    d.payment_method = "CASH"
    s.commit()

LIVE_ORDERS["ord-cash"] = {"totalAmount": 1.0, "currentStep": 4, "repairPhotoUrl": "https://x.test/done.jpg"}
as_user("partner-a")
r = client.post("/payments/cash", json={"firebase_order_id": "ord-cash"})
cash_booking, cash_detail = booking_of("ord-cash")
check("a cash confirmation for a lowered live bill is refused", r.status_code == 409, f"{r.status_code} {r.text}")
check("...the server's bill is untouched", cash_booking.total_amount == FULL and cash_detail.payment_status != "PAID",
      (cash_booking.total_amount, cash_detail.payment_status))
check("...and it's recorded as a security event", len(events("payment.cash_bill_mismatch")) == 1)

LIVE_ORDERS["ord-cash"]["totalAmount"] = FULL
r = client.post("/payments/cash", json={"firebase_order_id": "ord-cash"})
cash_booking, cash_detail = booking_of("ord-cash")
expected = payment.calculate_split(FULL, 0, 0)
check("a matching bill is recorded", r.status_code == 200 and cash_detail.payment_status == "PAID", r.text)
check("...at the server's amount, with the server's commission",
      cash_detail.amount_paid == FULL and abs(cash_detail.commission_amount - expected["commission"]) < 0.01,
      (cash_detail.amount_paid, cash_detail.commission_amount, expected))

# =============================================================== SEC-07
print("\n--- SEC-07: payments ---")
sync("cust-b", body("ord-pay", "cust_b", IDS["partner_a"]))
sync("partner-a", body("ord-pay", "cust_b", IDS["partner_a"], booking_status="COMPLETED", current_step=5))
as_user("cust-b")
before = len(RAZORPAY_ORDERS)
r1 = client.post("/payments/create-order", json={"firebase_order_id": "ord-pay", "amount": FULL})
r2 = client.post("/payments/create-order", json={"firebase_order_id": "ord-pay", "amount": FULL})
check("tapping Pay twice opens one Razorpay order",
      r1.status_code == 200 and r2.status_code == 200 and len(RAZORPAY_ORDERS) == before + 1
      and r1.json()["razorpay_order_id"] == r2.json()["razorpay_order_id"], (r1.text, r2.text, len(RAZORPAY_ORDERS) - before))
ORDER_ID = r1.json()["razorpay_order_id"]

r = client.post("/payments/verify", json={"firebase_order_id": "ord-pay", "razorpay_order_id": ORDER_ID,
                                          "razorpay_payment_id": "pay_forged", "razorpay_signature": "0" * 64})
check("a forged signature is refused", r.status_code == 400, r.text)
check("...and recorded as a critical security event",
      any(e.severity == "critical" for e in events("payment.signature_invalid")))

r = client.post("/payments/verify", json={"firebase_order_id": "ord-pay", "razorpay_order_id": "order_someone_else",
                                          "razorpay_payment_id": "pay_x", "razorpay_signature": sign("order_someone_else", "pay_x")})
check("another booking's order is refused", r.status_code == 400, r.text)
check("...and recorded", len(events("payment.order_mismatch")) == 1)

pay_booking, _ = booking_of("ord-pay")
with TestSession() as s:
    s.add(PaymentTransaction(transaction_ref="GZP-EARLIER", booking_id=pay_booking.id, customer_id=cust_b.id,
                             channel="ONLINE", razorpay_order_id="order_EARLIER", status="CREATED", total_amount=FULL))
    s.commit()
RAZORPAY_PAYMENTS["pay_early"] = {"id": "pay_early", "order_id": "order_EARLIER", "amount": int(round(FULL * 100)),
                                  "currency": "INR", "status": "captured", "method": "upi"}
r = client.post("/payments/verify", json={"firebase_order_id": "ord-pay", "razorpay_order_id": "order_EARLIER",
                                          "razorpay_payment_id": "pay_early", "razorpay_signature": sign("order_EARLIER", "pay_early")})
check("a payment on an earlier order of the same booking is accepted",
      r.status_code == 200 and r.json()["payment_status"] == "PAID", r.text)

body_bytes = json.dumps({"event": "payment.captured", "payload": {}}).encode()
r = client.post("/payments/webhook", content=body_bytes, headers={"X-Razorpay-Signature": "bad", "Content-Type": "application/json"})
check("a forged webhook is refused and recorded", r.status_code == 400 and len(events("webhook.signature_invalid")) == 1, r.text)

# =============================================================== SEC-09 / SEC-05
print("\n--- SEC-09: the audit address can't be made up ---")
OWNER_HDR, r = staff_headers("owner", "owner@gigezee.in", forwarded="6.6.6.6, 203.0.113.7")
with TestSession() as s:
    entry = s.query(AdminAuditLog).filter(AdminAuditLog.action == "session.start").order_by(AdminAuditLog.created_at.desc()).first()
    sess = s.query(AdminSession).filter(AdminSession.staff_email == "owner@gigezee.in").first()
check("the owner signs in", r.status_code == 200, r.text)
check("the audit log has the address the proxy saw, not the one the caller sent",
      entry and entry.ip_address == "203.0.113.7" and sess.ip_address == "203.0.113.7",
      entry and (entry.ip_address, sess.ip_address))

as_user("owner", "owner@gigezee.in")
client.post("/admin/session", headers={"X-Forwarded-For": "198.51.100.4"})
check("a sign-in from a new address is a security event", len(events("admin.login_new_address")) == 1,
      len(events("admin.login_new_address")))
OWNER_HDR, _ = staff_headers("owner", "owner@gigezee.in", forwarded="203.0.113.7")

print("\n--- SEC-05: staff two-step verification ---")
as_user("owner", "owner@gigezee.in")
r = client.get("/admin/mfa", headers=OWNER_HDR)
check("two-step is off to begin with", r.status_code == 200 and r.json()["enabled"] is False, r.text)
r = client.post("/admin/mfa/setup", headers=OWNER_HDR)
SECRET = r.json().get("secret", "")
check("set-up hands out a secret and an authenticator link",
      r.status_code == 200 and len(SECRET) >= 32 and r.json()["otpauth_uri"].startswith("otpauth://totp/"), r.text)
with TestSession() as s:
    stored = s.get(StaffMfa, "owner@gigezee.in")
check("the secret is stored encrypted, never in the clear", stored and SECRET not in stored.secret_encrypted)
r = client.post("/admin/mfa/confirm", json={"code": "000000"}, headers=OWNER_HDR)
check("a wrong code doesn't turn it on", r.status_code == 401, r.text)
now = time.time()
r = client.post("/admin/mfa/confirm", json={"code": staff_mfa.current_code(SECRET, now)}, headers=OWNER_HDR)
check("the right code turns it on", r.status_code == 200 and r.json()["enabled"] is True, r.text)

as_user("owner", "owner@gigezee.in")
r = client.post("/admin/session")
check("signing in now asks for the code", r.status_code == 401 and r.json()["detail"]["code"] == "mfa_required", r.text)
r = client.post("/admin/session", json={"mfa_code": "123456" if staff_mfa.current_code(SECRET) != "123456" else "654321"})
check("a wrong code is refused", r.status_code == 401 and r.json()["detail"]["code"] == "mfa_invalid", r.text)
check("...and recorded", len(events("admin.mfa_failed")) >= 1)
r = client.post("/admin/session", json={"mfa_code": staff_mfa.current_code(SECRET, now)})
check("the code already used to turn it on can't be used again (replay)", r.status_code == 401, r.text)
next_code = staff_mfa.current_code(SECRET, now + staff_mfa.STEP_SECONDS)
OWNER_HDR, r = staff_headers("owner", "owner@gigezee.in", mfa_code=next_code, forwarded="203.0.113.7")
check("a fresh code signs in", r.status_code == 200 and r.json()["mfa_enabled"] is True, r.text)
r = client.post("/admin/session", json={"mfa_code": next_code})
check("...and that code can't be replayed", r.status_code == 401, r.text)

for _ in range(staff_mfa.MAX_FAILURES):
    client.post("/admin/session", json={"mfa_code": "999999" if staff_mfa.current_code(SECRET) != "999999" else "888888"})
r = client.post("/admin/session", json={"mfa_code": staff_mfa.current_code(SECRET, now + 2 * staff_mfa.STEP_SECONDS)})
check("five wrong codes lock sign-in, even for a right code", r.status_code == 429 and r.json()["detail"]["code"] == "mfa_locked", r.text)
check("...and the lock is a critical event", any(e.severity == "critical" for e in events("admin.mfa_failed")))
with TestSession() as s:
    row = s.get(StaffMfa, "owner@gigezee.in")
    row.locked_until = None
    row.failed_attempts = 0
    s.commit()

set_setting("admin_mfa_required", 2)
FIN_HDR, r = staff_headers("fin", "fin@gigezee.in")
check("staff without two-step can still start a session when it's required", r.status_code == 200, r.text)
check("...which says set-up is needed", r.json().get("mfa_enrollment_required") is True, r.text)
r = client.get("/admin/transactions", headers=FIN_HDR)
check("...and nothing else opens until it's set up",
      r.status_code == 403 and r.json()["detail"]["code"] == "mfa_enrollment_required", r.text)
r = client.post("/admin/mfa/setup", headers=FIN_HDR)
check("...apart from the set-up itself", r.status_code == 200, r.text)
as_user("owner", "owner@gigezee.in")
r = client.post("/admin/mfa/disable", json={"code": "000000"}, headers=OWNER_HDR)
check("two-step can't be turned off where it's required", r.status_code == 409, r.text)
r = client.post("/admin/staff/fin@gigezee.in/mfa/reset", json={"reason": "lost phone"}, headers=OWNER_HDR)
check("a Super Admin can reset someone's authenticator", r.status_code == 200, r.text)
with TestSession() as s:
    gone = s.get(StaffMfa, "fin@gigezee.in") is None
    audited = s.query(AdminAuditLog).filter(AdminAuditLog.action == "mfa.reset").count() == 1
check("...which is removed and audited", gone and audited, (gone, audited))
r = client.get("/admin/transactions", headers=FIN_HDR)
check("...and their open sessions end with it", r.status_code == 401, r.text)
FIN_HDR, _ = staff_headers("fin", "fin@gigezee.in")
r = client.post("/admin/staff/owner@gigezee.in/mfa/reset", json={"reason": "take over"}, headers=FIN_HDR)
check("a Finance admin can't reset anyone's authenticator", r.status_code == 403, r.text)
set_setting("admin_mfa_required", 0)

# =============================================================== SEC-11
print("\n--- SEC-11: a second person approves refunds ---")
FIN_HDR, _ = staff_headers("fin", "fin@gigezee.in")
as_user("owner", "owner@gigezee.in")
cash_booking, _ = booking_of("ord-cash")
r = client.post("/admin/refunds", json={"booking_id": str(cash_booking.id), "amount": 50, "reason": "Partner was late"},
                headers=OWNER_HDR)
check("the owner raises a refund", r.status_code == 200, r.text)
REFUND_ID = r.json().get("id")
set_setting("refund_second_approver", 1)
r = client.post(f"/admin/refunds/{REFUND_ID}/approve", json={"manual_reference": "UTR123"}, headers=OWNER_HDR)
check("with the rule on, whoever raised it can't approve it", r.status_code == 403, r.text)
as_user("fin", "fin@gigezee.in")
r = client.post(f"/admin/refunds/{REFUND_ID}/approve", json={"manual_reference": "UTR123"}, headers=FIN_HDR)
check("...another finance admin can", r.status_code == 200, r.text)
set_setting("refund_second_approver", 0)

# =============================================================== SEC-10
print("\n--- SEC-10: masked columns can't be searched or sorted ---")
with TestSession() as s:
    b = s.query(Booking).first()
    b.safety_pin = "4821"
    s.commit()
as_user("owner", "owner@gigezee.in")
r = client.get("/admin/db/tables/bookings", params={"q": "4821"}, headers=OWNER_HDR)
check("a search for a safety PIN finds nothing", r.status_code == 200 and r.json()["total"] == 0, r.text[:300])
r = client.get("/admin/db/tables/bookings", params={"sort": "safety_pin"}, headers=OWNER_HDR)
check("...and the PIN column can't be sorted on", r.status_code == 200 and r.json()["sort"] != "safety_pin", r.json().get("sort"))
r = client.get("/admin/db/tables/staff_mfa", headers=OWNER_HDR)
check("encrypted authenticator secrets are masked",
      r.status_code == 200 and all(item["secret_encrypted"] == "••••" for item in r.json()["items"]), r.text[:300])
r = client.get("/admin/db/tables/booking_verifications", headers=OWNER_HDR)
check("code hashes and salts are masked", r.status_code == 200 and all(
    item.get("code_hash") in (None, "••••") and item.get("salt") in (None, "••••") for item in r.json()["items"]), r.text[:300])

print("\n--- BUG-18: a booking id finds its booking ---")
r = client.get("/admin/bookings", params={"q": str(cash_booking.id)}, headers=OWNER_HDR)
check("admin booking search matches the booking id",
      r.status_code == 200 and any(str(item.get("id")) == str(cash_booking.id) for item in r.json()["items"]), r.text[:300])

# =============================================================== SEC-08
print("\n--- SEC-08: uploads are checked by their bytes ---")
as_user("cust-a")
r = client.post("/users/me/avatar", files={"file": ("me.png", b"<html><script>alert(1)</script>", "image/png")})
check("a web page labelled as a PNG avatar is refused", r.status_code == 400, f"{r.status_code} {r.text}")
r = client.post("/users/me/avatar", files={"file": ("me.png", b"\x89PNG\r\n\x1a\n" + b"0" * (5 * 1024 * 1024 + 10), "image/png")})
check("an avatar over 5 MB is refused", r.status_code == 400, f"{r.status_code} {r.text[:200]}")

as_user("partner-a")
r = client.post(f"/partners/{IDS['partner_a']}/id-documents/aadhaar",
                files={"file": ("id.pdf", b"MZ\x90\x00 this is a windows program", "application/pdf")})
check("a program labelled as a PDF ID document is refused", r.status_code == 400, f"{r.status_code} {r.text}")
r = client.post(f"/partners/{IDS['partner_a']}/id-documents/aadhaar",
                files={"file": ("id.pdf", b"\xff\xd8\xff\xe0 a jpeg", "application/pdf")})
check("a photo labelled as a PDF is refused (the label must match)", r.status_code == 400, f"{r.status_code} {r.text}")
r = client.post(f"/partners/{IDS['partner_a']}/id-documents/aadhaar",
                files={"file": ("../../etc/aadhaar.pdf", b"%PDF-1.4\n% real enough\n", "application/pdf")})
with TestSession() as s:
    doc = s.query(PartnerDocument).filter(PartnerDocument.partner_id == partner_a.id).first()
check("a real PDF is accepted", r.status_code == 200, f"{r.status_code} {r.text}")
check("...stored as a PDF, under a name with no folders",
      doc and doc.content_type == "application/pdf" and doc.file_name == "aadhaar.pdf", doc and (doc.content_type, doc.file_name))

# =============================================================== SEC-13 / SEC-03
print("\n--- SEC-13: headers, request ids, safe errors ---")
r = client.get("/services/")
h = r.headers
check("JSON answers carry nosniff, no-framing and no-referrer headers",
      h.get("x-content-type-options") == "nosniff" and h.get("x-frame-options") == "DENY"
      and h.get("referrer-policy") == "no-referrer", dict(h))
check("...a locked-down CSP", "default-src 'none'" in h.get("content-security-policy", ""), h.get("content-security-policy"))
check("...and a request id", len(h.get("x-request-id", "")) >= 8, h.get("x-request-id"))
r = client.get("/services/", headers={"X-Request-ID": "trace-12345678"})
check("a sane incoming request id is kept", r.headers.get("x-request-id") == "trace-12345678", r.headers.get("x-request-id"))
r = client.get("/services/", headers={"X-Request-ID": "<script>"})
check("...a strange one is replaced", r.headers.get("x-request-id") != "<script>", r.headers.get("x-request-id"))
r = client.get("/services/", headers={"Authorization": "Bearer something"})
check("signed-in answers aren't cached", r.headers.get("cache-control") == "no-store", r.headers.get("cache-control"))
r = client.get("/services/", headers={"X-Forwarded-Proto": "https"})
check("over https the API asks for HTTPS only (HSTS)", "max-age" in r.headers.get("strict-transport-security", ""))

r = client.get("/boom")
check("an unexpected error is a plain 500 with a request id",
      r.status_code == 500 and r.json().get("request_id"), r.text)
check("...and never shows the error text or a stack trace",
      "hunter2" not in r.text and "Traceback" not in r.text and "RuntimeError" not in r.text, r.text)

print("\n--- SEC-03: oversized bodies ---")
as_user("cust-a")
r = client.post("/bookings/sync", content=b"{" + b" " * (2 * 1024 * 1024 + 10) + b"}",
                headers={"Content-Type": "application/json"})
check("a JSON body over 2 MB is refused with 413 before the route runs", r.status_code == 413 and r.json().get("request_id"),
      f"{r.status_code} {r.text[:200]}")
check("...and recorded", len(events("request.too_large")) >= 1)
r = client.post("/photos", files={"file": ("p.jpg", b"\xff\xd8\xff" + b"0" * (3 * 1024 * 1024), "image/jpeg")},
                data={"order_id": "nope"})
check("a 3 MB upload isn't stopped by the body cap (uploads get 45 MB)", r.status_code != 413, r.status_code)
r = client.post("/bookings/sync", content=b"{}", headers={"Content-Type": "application/json", "Content-Length": "abc"})
check("a malformed Content-Length is refused", r.status_code in (400, 413), r.status_code)

as_user("cust-b")
for _ in range(25):
    client.get("/admin/overview")
check("a burst of refused admin requests is a security event", len(events("access.denied_burst")) == 1,
      len(events("access.denied_burst")))

# =============================================================== SEC-04
print("\n--- SEC-04: rate limits ---")


def limited_app():
    small = FastAPI()

    @small.get("/me/notifications")
    def _read():
        return {"ok": True}

    @small.get("/services/")
    def _public():
        return {"ok": True}

    @small.post("/payments/verify")
    def _pay():
        return {"ok": True}

    @small.post("/bookings/sync")
    def _write():
        return {"ok": True}

    small.add_middleware(rate_limit.RateLimitMiddleware)
    small.add_middleware(RequestGuard)
    return TestClient(small)


saved = (rate_limit.IP_LIMIT, rate_limit.PUBLIC_LIMIT, rate_limit.PAYMENT_LIMIT)
rate_limit.IP_LIMIT = (8, 60)
lc = limited_app()
codes = [lc.get("/me/notifications", headers={"Authorization": f"Bearer {pysecrets.token_urlsafe(40)}"}).status_code
         for _ in range(12)]
check("made-up tokens don't escape the per-address ceiling", 429 in codes and codes[:8] == [200] * 8, codes)
check("...and a limit reached is recorded", len(events("rate_limit.exceeded")) >= 1)
rate_limit.IP_LIMIT = saved[0]

rate_limit.PUBLIC_LIMIT = (5, 60)
lc = limited_app()
codes = [lc.get("/services/", headers={"X-Forwarded-For": f"10.9.8.{i}, 203.0.113.50"}).status_code for i in range(8)]
check("a made-up X-Forwarded-For doesn't buy signed-out callers more requests", 429 in codes, codes)
rate_limit.PUBLIC_LIMIT = saved[1]

rate_limit.PAYMENT_LIMIT = (3, 60)
lc = limited_app()
token = {"Authorization": f"Bearer {pysecrets.token_urlsafe(40)}"}
codes = [lc.post("/payments/verify", headers=token).status_code for _ in range(5)]
other = lc.post("/bookings/sync", headers=token).status_code
check("payment calls have their own tighter limit", codes[:3] == [200] * 3 and codes[3] == 429, codes)
check("...which doesn't block the same user's other writes", other == 200, other)
r = lc.post("/payments/verify", headers=token)
check("a refusal says when to retry, and carries the guard's headers",
      r.status_code == 429 and r.headers.get("retry-after") and r.headers.get("x-request-id"), dict(r.headers))
rate_limit.PAYMENT_LIMIT = saved[2]

from starlette.requests import Request as _Request


def bucket(method, path, content_type=""):
    scope = {"type": "http", "method": method, "path": path, "headers": [(b"content-type", content_type.encode())],
             "query_string": b""}
    found = rate_limit._bucket_for(_Request(scope))
    return found[0] if found else None


check("code checks, uploads, webhooks and admin sign-in each have their own group",
      bucket("POST", "/jobs/abc/arrival/verify") == "code" and bucket("POST", "/admin/mfa/confirm") == "code"
      and bucket("POST", "/photos", "multipart/form-data; boundary=x") == "upload"
      and bucket("POST", "/payments/webhook") == "webhook" and bucket("POST", "/admin/session") == "auth"
      and bucket("GET", "/health/ready") is None,
      [bucket("POST", "/jobs/abc/arrival/verify"), bucket("POST", "/photos", "multipart/form-data"),
       bucket("POST", "/payments/webhook"), bucket("POST", "/admin/session"), bucket("GET", "/health/ready")])

# =============================================================== SEC-06
print("\n--- SEC-06: security events ---")
security_events.reset_throttle()
security_events.record("test.scrub", details={"token": "tok-123", "password": "pw-123", "mfa_code": "123456",
                                              "status_code": 403, "nested": {"signature": "sig-123", "ok": 1}},
                       facts={"ip_address": "192.0.2.1"})
row = events("test.scrub")[0]
stored = json.dumps(row.details)
check("secrets are dropped from event details",
      all(value not in stored for value in ("tok-123", "pw-123", "123456", "sig-123")), stored)
check("...harmless fields are kept", row.details.get("status_code") == 403 and row.details["nested"].get("ok") == 1, stored)

for _ in range(security_events.PER_KEY + 5):
    security_events.record("test.flood", facts={"ip_address": "192.0.2.99"})
check("one source can't flood the events table", len(events("test.flood")) == security_events.PER_KEY,
      len(events("test.flood")))

# Booking codes: a code locked after wrong guesses is an event
code_booking, _ = booking_of("ord-ver")
with TestSession() as s:
    actor = otp.Actor(user_id=cust_b.id, role="PARTNER", email="partner-a@example.com", ip="192.0.2.7")
    otp.issue(s, code_booking.id, ARRIVAL, actor, delivery=[])
    s.commit()
    for _ in range(int(app_config.setting("otp_max_attempts"))):
        try:
            otp.verify(s, code_booking.id, ARRIVAL, "000000", actor)
        except otp.OtpError:
            pass
        s.commit()
check("a booking code locked by wrong guesses is a security event", len(events("otp.locked")) == 1,
      len(events("otp.locked")))

as_user("cust-a")
r = client.get("/admin/security/events")
check("customers can't read security events", r.status_code in (401, 403), r.status_code)
VIEW_HDR, _ = staff_headers("viewer", "viewer@gigezee.in")
r = client.get("/admin/security/events", headers=VIEW_HDR)
check("...nor can a Viewer", r.status_code == 403, r.status_code)
as_user("owner", "owner@gigezee.in")
r = client.get("/admin/security/events", headers=OWNER_HDR, params={"severity": "critical"})
check("a Super Admin can, with a 24-hour summary",
      r.status_code == 200 and r.json()["total"] >= 2 and isinstance(r.json()["last_24h"], list), r.text[:300])

security_events.reset_throttle()
security_events.WRITE_IN_BACKGROUND = True
# The test database is one SQLite connection shared by every thread, so the
# writer's insert and this test's reads mustn't overlap: one session closing
# rolls back the other's insert. The writer is held until the first check
# has read the table, then released.
real_save = security_events._save
release_writer = threading.Event()


def held_save(rows):
    release_writer.wait(5)
    real_save(rows)


security_events._save = held_save
security_events.record("test.background", facts={"ip_address": "192.0.2.50"})
check("in production an event is only queued: the request never waits for the database",
      len(events("test.background")) == 0, len(events("test.background")))
release_writer.set()
security_events.flush()
security_events._save = real_save
check("...and the background writer saves it", len(events("test.background")) == 1, len(events("test.background")))
security_events.WRITE_IN_BACKGROUND = False

print("\n--- SEC-15: load shedding ---")


async def _tiny(scope, receive, send):
    await send({"type": "http.response.start", "status": 200, "headers": [(b"content-type", b"application/json")]})
    await send({"type": "http.response.body", "body": b"{}"})


guard = RequestGuard(_tiny, max_inflight=2)
shed_client = TestClient(guard)
check("below the limit requests are served", shed_client.get("/services/").status_code == 200)
guard.inflight = 2  # as if two requests were still being worked on
r = shed_client.get("/services/")
check("at the limit a new request is turned away at once with 503 and Retry-After",
      r.status_code == 503 and r.headers.get("retry-after") == "2" and r.json().get("request_id"), (r.status_code, dict(r.headers)))
check("...health checks are never turned away", shed_client.get("/health").status_code == 200)
check("...and the overload is recorded", len(events("server.overloaded")) >= 1)
guard.inflight = 0
check("the count goes back down after each request", shed_client.get("/services/").status_code == 200 and guard.inflight == 0,
      guard.inflight)

# =============================================================== SEC-14
print("\n--- SEC-14: start-up configuration check ---")
import app.config as config

saved_env = {k: os.environ.get(k) for k in ("GIGEZEE_SECRET_KEY", "RAZORPAY_WEBHOOK_SECRET")}
saved_flags = (config.IS_PRODUCTION, config.ALLOWED_ORIGINS, config.RAZORPAY_KEY_ID, config.RAZORPAY_KEY_SECRET)
os.environ["GIGEZEE_SECRET_KEY"] = "short-but-very-secret-value"
os.environ.pop("RAZORPAY_WEBHOOK_SECRET", None)
config.IS_PRODUCTION, config.ALLOWED_ORIGINS = True, []
config.RAZORPAY_KEY_ID, config.RAZORPAY_KEY_SECRET = "rzp_live_x", "live-secret-value-123"
problems = config.configuration_problems()
errors = [message for level, message in problems if level == config.ERROR]
check("production refuses missing essentials",
      any("GIGEZEE_SECRET_KEY" in m for m in errors) and any("RAZORPAY_WEBHOOK_SECRET" in m for m in errors)
      and any("ALLOWED_ORIGINS" in m for m in errors), errors)
check("...naming settings, never their values",
      not any("short-but-very-secret-value" in m or "live-secret-value-123" in m for _, m in problems), problems)
config.IS_PRODUCTION, config.ALLOWED_ORIGINS, config.RAZORPAY_KEY_ID, config.RAZORPAY_KEY_SECRET = saved_flags
for key, value in saved_env.items():
    if value is None:
        os.environ.pop(key, None)
    else:
        os.environ[key] = value
check("outside production the same gaps are warnings, so local work isn't blocked",
      all(level != config.ERROR or "DATABASE_URL" in m or "FIREBASE_PROJECT_ID" in m
          for level, m in config.configuration_problems()))

import inspect
check("the legacy safety PIN comes from the secure random source",
      "secrets.randbelow" in inspect.getsource(booking) and "random.randint" not in inspect.getsource(booking))

print(f"\n{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
