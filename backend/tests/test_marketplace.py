"""End-to-end tests for the marketplace upgrade: the eight workflows in the
brief, run against the real routers.

TEST 1  customer payment          TEST 5  partner payout
TEST 2  partner arrival (OTP)     TEST 6  dispute and refund
TEST 3  service evidence          TEST 7  admin security
TEST 4  job completion (OTP)      TEST 8  data integrity

Throwaway in-memory SQLite. Razorpay, SMS and the live Firebase order are
replaced with fakes that record what was asked of them; nothing leaves
this process. Run with: npm test (from the project folder)
"""
import hashlib
import hmac
import io
import json
import os
import re
import subprocess
import sys
import uuid
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import create_engine, event, inspect as sa_inspect, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool


@compiles(JSONB, "sqlite")
def _jsonb(type_, compiler, **kw):
    return "JSON"


os.environ.update({
    "TWILIO_ACCOUNT_SID": "AC_test", "TWILIO_AUTH_TOKEN": "test", "TWILIO_SMS_FROM": "+15550000000",
    "RAZORPAY_WEBHOOK_SECRET": "whsec_test", "GIGEZEE_SECRET_KEY": "test-secret-key",
})

from app.auth import current_firebase_claims, current_firebase_uid
from app.database import Base, get_db
import app.models  # noqa: F401  (every table)
import app.app_config as app_config
import app.authz as authz
import app.firebase_rtdb as firebase_rtdb
from app import admin_sessions, evidence_store, lifecycle, messaging
from app.models.booking import Booking
from app.models.booking_detail import BookingDetail
from app.models.dispute import DisputeHistory, PartnerComplaint
from app.models.escalation import Complaint
from app.models.evidence import ServiceEvidence
from app.models.finance import LedgerEntry, PaymentTransaction, PaymentWebhookEvent, Refund
from app.models.notification import Notification, NotificationDelivery
from app.models.partner import Partner
from app.models.payout import BookingPayout, PartnerWithdrawal
from app.models.service import Service
from app.models.staff import AdminAuditLog, AdminSession, StaffMember
from app.models.user import User
from app.models.verification import (
    BookingServiceReport, BookingStatusHistory, BookingVerification, VerificationAttempt,
)
from app.service_catalog import sync_service_catalog

# GIGEZEE_TEST_DATABASE_URL runs the same tests on a real, local Postgres
# with the real migration (constraints, the ledger trigger, RLS). Its
# public schema is wiped first, so only a local address is accepted.
PG_URL = os.getenv("GIGEZEE_TEST_DATABASE_URL")

if PG_URL:
    from sqlalchemy.engine import make_url
    from app.schema_upgrade import apply_marketplace_migration, create_original_tables

    if make_url(PG_URL).host not in ("localhost", "127.0.0.1"):
        sys.exit("GIGEZEE_TEST_DATABASE_URL must be a local database: its schema is wiped.")

    engine = create_engine(PG_URL)
    with engine.begin() as conn:
        conn.exec_driver_sql("DROP SCHEMA public CASCADE")
        conn.exec_driver_sql("CREATE SCHEMA public")
    create_original_tables(engine)
    apply_marketplace_migration(engine)
    print("Running on Postgres:", make_url(PG_URL).render_as_string(hide_password=True))
else:
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})

    @event.listens_for(engine, "connect")
    def _pg_funcs(conn, _):
        conn.create_function("greatest", -1, lambda *a: max(x for x in a if x is not None))
        conn.create_function("timezone", 2, lambda tz, ts: ts)
        conn.create_function("make_interval", -1, lambda *a: 0)

    Base.metadata.create_all(engine)
TestSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)
app_config.SessionLocal = TestSession
import app.security_events as _security_events
_security_events.SessionLocal = TestSession
_security_events.WRITE_IN_BACKGROUND = False

# The in-memory database is one shared connection. Loading settings opens a
# session of its own, and closing it would roll back a request's unsaved
# rows on that same connection (Postgres gives each session its own). So
# settings are reloaded straight after every change instead of lazily.
app_config.CACHE_SECONDS = 10 ** 9
_forget = app_config.forget_cached_values


def _forget_and_reload():
    _forget()
    app_config._values()


app_config.forget_cached_values = _forget_and_reload


def _no_firebase():
    raise firebase_rtdb.FirebaseUnavailable("switched off in tests")


firebase_rtdb._firebase_app = _no_firebase
authz.ADMIN_EMAILS = {"owner@gigezee.in"}
evidence_store.USE_SUPABASE = False
admin_sessions.REQUIRED = True

# ---------- fakes ----------
LIVE = {}


def fake_live_write(order_id, fields):
    LIVE.setdefault(order_id, {}).update(fields)
    return True


lifecycle.write_live_order = fake_live_write
SMS = []


def fake_sms(to, body):
    SMS.append((to, body))
    return f"SM{len(SMS)}"


messaging.sms_sender = fake_sms

RAZORPAY = {"payments": {}, "calls": [], "orders": 0, "refund_status": "processed"}


def fake_razorpay(method, path, payload=None, **kwargs):
    RAZORPAY["calls"].append((method, path, payload))
    if method == "POST" and path == "/orders":
        RAZORPAY["orders"] += 1
        return {"id": f"order_T{RAZORPAY['orders']}", "amount": payload["amount"], "currency": "INR"}
    if method == "GET" and path.startswith("/payments/") and path.count("/") == 2:
        return RAZORPAY["payments"][path.split("/")[-1]]
    if method == "POST" and path.endswith("/refund"):
        return {"id": f"rfnd_{len(RAZORPAY['calls'])}", "status": RAZORPAY["refund_status"],
                "amount": payload["amount"], "receipt": payload["receipt"]}
    raise AssertionError(f"unexpected Razorpay call {method} {path}")


from fastapi import FastAPI
from fastapi.testclient import TestClient
from app.routers import (
    admin_core, admin_dashboard, admin_disputes, admin_evidence, admin_finance, admin_jobs,
    admin_money, app_config as config_r, booking_sync, escalations, jobs, payment, payouts, user as user_r,
)

payment.razorpay_request = fake_razorpay
payment.RAZORPAY_KEY_SECRET = "test_secret"
payment.RAZORPAY_KEY_ID = "rzp_test_x"
admin_finance.razorpay_request = fake_razorpay

api = FastAPI()
for r in (admin_core, admin_money, admin_dashboard, admin_disputes, admin_evidence, admin_finance,
          admin_jobs, config_r, booking_sync, escalations, jobs, payment, payouts, user_r):
    api.include_router(r.router)


def _db():
    s = TestSession()
    try:
        yield s
    finally:
        s.close()


api.dependency_overrides[get_db] = _db
client = TestClient(api)

passed = failed = 0


def check(name, cond, info=""):
    global passed, failed
    if cond:
        passed += 1
        print("PASS", name)
    else:
        failed += 1
        print("FAIL", name, "|", str(info)[:500])


def as_user(uid, email=None, verified=True):
    claims = {"sub": uid, "email": email, "email_verified": verified, "name": uid,
              "auth_time": int(datetime.utcnow().timestamp()), "firebase": {"sign_in_provider": "password"}}
    api.dependency_overrides[current_firebase_claims] = lambda: claims
    api.dependency_overrides[current_firebase_uid] = lambda: uid


TOKENS = {}
EMAILS = {}


def staff(uid, email):
    """Sign a staff member in to the portal (a new session) and return their header."""
    as_user(uid, email)
    r = client.post("/admin/session")
    assert r.status_code == 200, r.text
    TOKENS[uid] = r.json()["session_token"]
    EMAILS[uid] = email
    return {"X-Admin-Session": TOKENS[uid]}


def hdr(uid):
    """Act as this staff member, with their latest session."""
    as_user(uid, EMAILS[uid])
    return {"X-Admin-Session": TOKENS[uid]}


JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 200
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 200
MP4 = b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 200


def upload(order, stage, category, data=JPEG, kind="image/jpeg", **form):
    return client.post(f"/jobs/{order}/evidence",
                       data={"stage": stage, "category": category, **form},
                       files={"file": (f"x.{kind.split('/')[1]}", io.BytesIO(data), kind)})


def code_from_sms(body):
    return re.search(r"\b(\d{6})\b", body).group(1)


def sign(order_id, payment_id):
    return hmac.new(b"test_secret", f"{order_id}|{payment_id}".encode(), hashlib.sha256).hexdigest()


def webhook(event, entity_name, entity, event_id=None, secret="whsec_test"):
    body = json.dumps({"event": event, "payload": {entity_name: {"entity": entity}}}).encode()
    signature = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return client.post("/payments/webhook", content=body, headers={
        "X-Razorpay-Signature": signature, "X-Razorpay-Event-Id": event_id or f"evt_{uuid.uuid4().hex[:10]}",
        "Content-Type": "application/json"})


def db_text_dump():
    """Every value in every table, as text - to prove a code is stored nowhere."""
    out = []
    existing = set(sa_inspect(engine).get_table_names())
    with engine.connect() as conn:
        for table in [t for t in Base.metadata.sorted_tables if t.name in existing]:
            for row in conn.execute(table.select()):
                out.extend(str(value) for value in row if value is not None)
    return "\n".join(out)


# ---------- the world ----------
now = datetime.utcnow()

with TestSession() as db:
    app_config.seed_app_config(db)
    app_config.add_new_complaint_reasons(db)
    sync_service_catalog(db)
    service = db.query(Service).filter(Service.is_active.is_(True)).order_by(Service.sort_order).first()
    # The bookings below are made at 300, 400 and 500 rupees; the server
    # refuses a new booking priced below the catalog (QA BUG-02), so the
    # test service costs less than the cheapest of them
    service.price = 250
    SERVICE_ID, SERVICE_TITLE = service.id, service.title

    def person(uid, name, email, role="MEMBER", phone=None):
        u = User(id=uuid.uuid4(), firebase_uid=uid, name=name, email=email, role=role,
                 email_verified=True, phone=phone, created_at=now - timedelta(days=5))
        db.add(u)
        return u

    owner = person("owner-uid", "Olivia Owner", "owner@gigezee.in")
    fin = person("finance-uid", "Fay Finance", "finance@gigezee.in")
    sup = person("support-uid", "Sam Support", "support@gigezee.in")
    ops = person("ops-uid", "Oz Ops", "ops@gigezee.in")
    view = person("viewer-uid", "Vik Viewer", "viewer@gigezee.in")
    cust = person("cust-uid", "Meena", "meena@example.com", phone="9876543210")
    cust2 = person("cust2-uid", "Arun", "arun@example.com", phone="9876500002")
    stranger = person("stranger-uid", "Nosy", "nosy@example.com")
    p_user = person("partner-uid", "Ravi", "ravi@example.com", role="PARTNER", phone="9000000001")
    db.flush()

    db.add_all([
        StaffMember(email="finance@gigezee.in", role="FINANCE", added_by="owner@gigezee.in"),
        StaffMember(email="support@gigezee.in", role="SUPPORT", added_by="owner@gigezee.in"),
        StaffMember(email="ops@gigezee.in", role="OPERATIONS", added_by="owner@gigezee.in"),
        StaffMember(email="viewer@gigezee.in", role="VIEWER", added_by="owner@gigezee.in"),
    ])
    partner = Partner(id=uuid.uuid4(), user_id=p_user.id, is_online=True, is_verified=True,
                      id_check_status="VERIFIED", police_verification_status="VERIFIED")
    db.add(partner)
    db.commit()
    CUST, CUST2, PARTNER, P_USER, OWNER = cust.id, cust2.id, partner.id, p_user.id, owner.id


def sync(order, status, step, uid, mode="SERVER", total=500.0, customer=None, **extra):
    as_user(uid)
    body = {"firebase_order_id": order, "customer_id": str(customer or CUST), "partner_id": str(PARTNER),
            "service_id": str(SERVICE_ID), "booking_status": status, "current_step": step,
            "total_amount": total, "gst_percent": 0, "cgst": 0, "sgst": 0, **extra}
    if mode:
        body["verification_mode"] = mode
    return client.post("/bookings/sync", json=body)


def booking_of(order):
    with TestSession() as s:
        detail = s.query(BookingDetail).filter_by(firebase_order_id=order).one()
        booking = s.get(Booking, detail.booking_id)
        report = s.get(BookingServiceReport, booking.id)
        return booking, detail, report


ORDER = "ord-server-1"

# =========================================================
# Booking confirmation (stage 1)
# =========================================================
r = sync(ORDER, "PENDING", 1, "cust-uid")
check("customer's app records a new booking with server codes", r.status_code == 200, r.text)
r = sync(ORDER, "ACCEPTED", 2, "partner-uid")
b, d, _ = booking_of(ORDER)
check("partner accepts: lifecycle is Partner accepted", d.lifecycle_status == "PARTNER_ACCEPTED" and
      d.verification_mode == "SERVER", (d.lifecycle_status, d.verification_mode))
with TestSession() as s:
    hist = s.query(BookingStatusHistory).filter_by(booking_id=b.id).order_by(BookingStatusHistory.created_at).all()
check("status history records each change with its source",
      [h.to_status for h in hist] == ["PENDING", "PARTNER_ACCEPTED"] and all(h.source == "SYNC" for h in hist),
      [(h.to_status, h.source) for h in hist])
BOOKING = b.id

r = sync(ORDER, "ACCEPTED", 4, "partner-uid")
b, d, _ = booking_of(ORDER)
check("a device can't jump a server-code job into work", b.status == "ACCEPTED", b.status)
r = sync(ORDER, "COMPLETED", 5, "partner-uid")
b, _, _ = booking_of(ORDER)
check("...or into completed", b.status == "ACCEPTED", b.status)

as_user("stranger-uid")
check("a stranger can't see the job", client.get(f"/jobs/{ORDER}/verification").status_code == 403)

# =========================================================
# TEST 2 - partner arrival
# =========================================================
as_user("partner-uid")
r = client.post(f"/jobs/{ORDER}/start", json={"inspection_notes": "Leaking tap"})
check("partner can't start before arrival is verified", r.status_code == 409, r.text)

SMS.clear()
r = client.post(f"/jobs/{ORDER}/arrival/request")
check("partner taps I have arrived", r.status_code == 200 and r.json()["sent_by_sms"] is True, r.text)
check("the arrival code goes by SMS to the customer's registered number",
      len(SMS) == 1 and SMS[0][0] == "+919876543210", SMS)
ARRIVAL_SMS_CODE = code_from_sms(SMS[0][1])
check("live order shows the partner is at the door", LIVE[ORDER].get("serviceStatus") == "at_door", LIVE.get(ORDER))
with TestSession() as s:
    note = s.query(Notification).filter_by(user_id=CUST).order_by(Notification.created_at.desc()).first()
check("customer is notified in the app, without the code",
      note and "arrived" in note.title.lower() and ARRIVAL_SMS_CODE not in (note.description or ""), note and note.description)

as_user("partner-uid")
check("the partner can't fetch the customer's code",
      client.post(f"/jobs/{ORDER}/arrival/code").status_code == 403)
as_user("cust-uid")
r = client.post(f"/jobs/{ORDER}/arrival/code")
SCREEN_CODE = r.json().get("code")
check("the customer's app can show its own code (not cached)",
      r.status_code == 200 and len(SCREEN_CODE) == 6 and r.headers.get("cache-control") == "no-store", r.text)

as_user("partner-uid")
wrong = "000000" if ARRIVAL_SMS_CODE != "000000" and SCREEN_CODE != "000000" else "111111"
r = client.post(f"/jobs/{ORDER}/arrival/verify", json={"code": wrong})
check("a wrong code is refused, with tries left", r.status_code == 400 and "tries left" in r.json()["detail"]["message"], r.text)
r = client.post(f"/jobs/{ORDER}/arrival/verify", json={"code": ARRIVAL_SMS_CODE})
check("the SMS code verifies arrival", r.status_code == 200 and r.json()["arrival"]["verified_at"], r.text)
check("live order marked verified by the server",
      "verified/arrivalAt" in LIVE[ORDER] and LIVE[ORDER]["serviceStatus"] == "arrived", LIVE[ORDER])
b, d, rep = booking_of(ORDER)
check("lifecycle: Partner arrived, recorded with the partner",
      d.lifecycle_status == "PARTNER_ARRIVED" and rep.arrival_verified_by == PARTNER, d.lifecycle_status)
r = client.post(f"/jobs/{ORDER}/arrival/verify", json={"code": SCREEN_CODE})
check("the other live code can't be reused afterwards", r.status_code == 409, r.text)

dump = db_text_dump()
check("no arrival code is stored anywhere in the database",
      ARRIVAL_SMS_CODE not in dump and SCREEN_CODE not in dump)
with TestSession() as s:
    attempts = s.query(VerificationAttempt).filter_by(booking_id=BOOKING, stage="ARRIVAL").all()
    deliveries = s.query(NotificationDelivery).filter_by(template="arrival_otp").all()
check("every issue and attempt is logged",
      sorted(a.outcome for a in attempts) == sorted(["ISSUED", "ISSUED", "WRONG_CODE", "SUCCESS"]),
      [a.outcome for a in attempts])
check("the SMS delivery is logged with a masked number",
      len(deliveries) == 1 and deliveries[0].destination == "******3210" and deliveries[0].status == "SENT",
      [(x.destination, x.status) for x in deliveries])

# =========================================================
# TEST 3 - service evidence
# =========================================================
as_user("partner-uid")
r = client.post(f"/jobs/{ORDER}/start", json={"inspection_notes": "Tap washer worn"})
check("work can't start without before-service photos", r.status_code == 409 and "before-service" in r.text, r.text)

r = upload(ORDER, "BEFORE", "PROBLEM", b"not an image at all", "image/jpeg")
check("a file that isn't a photo or video is refused", r.status_code == 400, r.text)
r = upload(ORDER, "BEFORE", "NOT_A_CATEGORY")
check("an unknown category is refused", r.status_code == 422, r.text)
r = upload(ORDER, "DURING", "REPAIR_PROCESS")
check("during-service photos wait until work starts", r.status_code == 409, r.text)
r = upload(ORDER, "BEFORE", "PROBLEM", notes="Dripping tap", latitude="13.08", longitude="80.21", accuracy="12")
check("partner uploads a before-service photo", r.status_code == 200 and r.json()["evidence"]["stage"] == "BEFORE", r.text)
FIRST_EVIDENCE = r.json()["evidence"]["id"]
r = upload(ORDER, "BEFORE", "VIDEO_EXPLANATION", MP4, "video/mp4")
check("...and an optional video", r.status_code == 200 and r.json()["evidence"]["file_type"] == "VIDEO", r.text)

as_user("cust-uid")
r = upload(ORDER, "DURING", "REPAIR_PROCESS")
check("a customer can't add work photos", r.status_code == 403, r.text)
r = client.post(f"/jobs/{ORDER}/notes", json={"problem_description": "Kitchen tap leaks at night"})
check("customer describes the problem", r.status_code == 200 and r.json()["notes"]["problem_description"], r.text)

as_user("partner-uid")
r = client.post(f"/jobs/{ORDER}/start", json={})
check("work needs inspection notes too", r.status_code == 422, r.text)
r = client.post(f"/jobs/{ORDER}/start", json={"inspection_notes": "Tap washer worn"})
check("partner starts the work", r.status_code == 200 and r.json()["started_at"], r.text)
check("live order moves to work started", LIVE[ORDER].get("currentStep") == 4, LIVE[ORDER])
b, d, _ = booking_of(ORDER)
check("lifecycle: Service in progress", b.status == "IN_PROGRESS" and d.lifecycle_status == "IN_PROGRESS",
      (b.status, d.lifecycle_status))
r = client.post(f"/jobs/{ORDER}/notes", json={"inspection_notes": "changed afterwards"})
check("inspection notes are fixed once work starts", r.status_code == 409, r.text)
r = upload(ORDER, "BEFORE", "PROBLEM")
check("before-service photos are closed once work starts", r.status_code == 409, r.text)
r = upload(ORDER, "DURING", "REPLACED_COMPONENT", PNG, "image/png")
check("during-service photo", r.status_code == 200, r.text)

as_user("cust-uid")
r = client.get(f"/jobs/{ORDER}/evidence")
items = r.json()["items"]
check("the customer sees the job's evidence through signed links",
      r.status_code == 200 and len(items) == 3 and all(i["url"].startswith("/evidence/") for i in items), r.text)
link = items[0]["url"]
r = client.get(link)
check("a signed link serves the file", r.status_code == 200 and r.content == JPEG, r.status_code)
check("a tampered link is refused", client.get(link[:-4] + "0000").status_code == 403)
check("an expired link is refused",
      client.get(re.sub(r"expires=\d+", "expires=1000", link)).status_code == 403)

# =========================================================
# TEST 4 - job completion
# =========================================================
as_user("partner-uid")
r = client.post(f"/jobs/{ORDER}/completion/request", json={"completion_notes": "Replaced washer"})
check("completion needs after-service photos", r.status_code == 409 and "after-service" in r.text, r.text)
r = upload(ORDER, "AFTER", "FINAL_RESULT")
check("after-service photo", r.status_code == 200, r.text)
r = client.post(f"/jobs/{ORDER}/completion/request", json={})
check("completion needs notes", r.status_code == 422, r.text)

as_user("cust-uid")
check("the customer can't get a completion code before it's requested",
      client.post(f"/jobs/{ORDER}/completion/code").status_code == 409)

SMS.clear()
as_user("partner-uid")
r = client.post(f"/jobs/{ORDER}/completion/request", json={"completion_notes": "Replaced washer, tested"})
check("partner requests completion", r.status_code == 200 and r.json()["completion"]["requested_at"], r.text)
COMPLETION_CODE = code_from_sms(SMS[0][1])
check("a separate completion code goes to the customer", COMPLETION_CODE not in (ARRIVAL_SMS_CODE, SCREEN_CODE)
      and "completion code" in SMS[0][1], SMS)
b, d, _ = booking_of(ORDER)
check("lifecycle: Completion requested", d.lifecycle_status == "COMPLETION_REQUESTED", d.lifecycle_status)

r = client.post(f"/jobs/{ORDER}/completion/verify", json={"code": ARRIVAL_SMS_CODE})
check("the arrival code doesn't complete the job", r.status_code == 400, r.text)

# Expire the live code: it must stop working
with TestSession() as s:
    for row in s.query(BookingVerification).filter_by(booking_id=BOOKING, stage="COMPLETION", status="ACTIVE"):
        row.expires_at = datetime.utcnow() - timedelta(seconds=1)
    s.commit()
r = client.post(f"/jobs/{ORDER}/completion/verify", json={"code": COMPLETION_CODE})
check("an expired code is refused", r.status_code == 400 and r.json()["detail"]["code"] == "EXPIRED", r.text)

as_user("cust-uid")
r = client.post(f"/jobs/{ORDER}/completion/code")
NEW_CODE = r.json()["code"]
as_user("partner-uid")
for _ in range(4):
    client.post(f"/jobs/{ORDER}/completion/verify", json={"code": "999999" if NEW_CODE != "999999" else "888888"})
r = client.post(f"/jobs/{ORDER}/completion/verify", json={"code": "999999" if NEW_CODE != "999999" else "888888"})
check("five wrong tries lock the code", "Too many" in r.text, r.text)
r = client.post(f"/jobs/{ORDER}/completion/verify", json={"code": NEW_CODE})
check("a locked code stays locked even when right", r.status_code == 400 and r.json()["detail"]["code"] == "LOCKED", r.text)

as_user("cust-uid")
r = client.post(f"/jobs/{ORDER}/completion/code")
FINAL_CODE = r.json()["code"]
as_user("partner-uid")
r = client.post(f"/jobs/{ORDER}/completion/verify", json={"code": FINAL_CODE})
check("the customer's new code completes the job", r.status_code == 200 and r.json()["completion"]["verified_at"], r.text)
b, d, rep = booking_of(ORDER)
check("booking is Completed, with the customer's confirmation recorded",
      b.status == "COMPLETED" and d.lifecycle_status == "COMPLETED" and rep.customer_confirmed_at, (b.status, d.lifecycle_status))
check("live order: step 5, payment pending",
      LIVE[ORDER]["currentStep"] == 5 and LIVE[ORDER]["paymentStatus"] == "PENDING" and "verified/completionAt" in LIVE[ORDER],
      LIVE[ORDER])
r = client.post(f"/jobs/{ORDER}/completion/verify", json={"code": FINAL_CODE})
check("a used code can't be used again", r.status_code == 409, r.text)
dump = db_text_dump()
check("no completion code is stored anywhere", all(c not in dump for c in (COMPLETION_CODE, NEW_CODE, FINAL_CODE)))

# =========================================================
# TEST 1 - customer payment
# =========================================================
as_user("cust-uid")
r = sync(ORDER, "COMPLETED", 5, "cust-uid", payment_status="PAID", amount_paid=500, razorpay_payment_id="pay_fake")
b, d, _ = booking_of(ORDER)
check("the app can't mark a booking paid on its own", d.payment_status != "PAID", d.payment_status)

as_user("cust-uid")
r = client.post("/payments/create-order", json={"firebase_order_id": ORDER, "amount": 500})
check("customer opens a Razorpay order", r.status_code == 200 and r.json()["razorpay_order_id"] == "order_T1", r.text)
with TestSession() as s:
    txn = s.query(PaymentTransaction).filter_by(razorpay_order_id="order_T1").one()
check("the attempt is recorded as CREATED with the bill split",
      txn.status == "CREATED" and txn.total_amount == 500 and txn.trust_fee > 0, (txn.status, txn.total_amount))

RAZORPAY["payments"]["pay_1"] = {"id": "pay_1", "order_id": "order_T1", "amount": 50000, "currency": "INR",
                                 "status": "captured", "method": "upi"}
r = client.post("/payments/verify", json={"firebase_order_id": ORDER, "razorpay_order_id": "order_T1",
                                          "razorpay_payment_id": "pay_1", "razorpay_signature": "forged"})
check("a forged signature is refused", r.status_code == 400, r.text)
r = client.post("/payments/verify", json={"firebase_order_id": ORDER, "razorpay_order_id": "order_T1",
                                          "razorpay_payment_id": "pay_1", "razorpay_signature": sign("order_T1", "pay_1")})
check("the backend verifies the payment with Razorpay", r.status_code == 200 and r.json()["payment_status"] == "PAID", r.text)
r = client.post("/payments/verify", json={"firebase_order_id": ORDER, "razorpay_order_id": "order_T1",
                                          "razorpay_payment_id": "pay_1", "razorpay_signature": sign("order_T1", "pay_1")})
check("a retried confirmation changes nothing", r.status_code == 200)

with TestSession() as s:
    txn = s.query(PaymentTransaction).filter_by(razorpay_payment_id="pay_1").one()
    lines = s.query(LedgerEntry).filter_by(journal_ref="payment:pay_1").all()
    detail = s.query(BookingDetail).filter_by(firebase_order_id=ORDER).one()
check("payment recorded: captured, by UPI, with its reference",
      txn.status == "CAPTURED" and txn.payment_method == "upi" and txn.transaction_ref.startswith("GZP-"), txn.status)
check("the ledger journal balances",
      round(sum(l.debit for l in lines), 2) == round(sum(l.credit for l in lines), 2) == 500, [(l.account, l.debit, l.credit) for l in lines])
partner_line = next(l for l in lines if l.account == "PARTNER_PAYABLE")
check("the partner's share in the ledger matches the booking's split",
      abs(partner_line.credit - detail.partner_payout) < 0.01, (partner_line.credit, detail.partner_payout))

r = webhook("payment.captured", "payment", RAZORPAY["payments"]["pay_1"], event_id="evt_same")
check("the webhook for the same payment finds it already recorded",
      r.status_code == 200 and r.json()["outcome"] == "already recorded", r.text)
r = webhook("payment.captured", "payment", RAZORPAY["payments"]["pay_1"], event_id="evt_same")
check("a replayed webhook is ignored", r.json() == {"status": "duplicate"}, r.text)
r = webhook("payment.captured", "payment", RAZORPAY["payments"]["pay_1"], secret="wrong")
check("a webhook with a bad signature is refused", r.status_code == 400, r.text)
with TestSession() as s:
    check("only one ledger journal for the payment",
          s.query(LedgerEntry).filter_by(journal_ref="payment:pay_1").count() == len(lines))

# Admin sees the transaction
staff("owner-uid", "owner@gigezee.in")
r = client.get("/admin/transactions", params={"q": "pay_1"}, headers=hdr("owner-uid"))
check("admin sees the transaction", r.status_code == 200 and r.json()["items"][0]["status"] == "CAPTURED", r.text)

# A second order on the same booking, paid after: flagged as a duplicate
as_user("cust-uid")
with TestSession() as s:
    s.add(PaymentTransaction(transaction_ref="GZP-DUP", booking_id=BOOKING, customer_id=CUST, channel="ONLINE",
                             razorpay_order_id="order_OLD", status="CREATED", total_amount=500))
    s.commit()
r = webhook("payment.captured", "payment", {"id": "pay_2", "order_id": "order_OLD", "amount": 50000,
                                             "currency": "INR", "status": "captured", "method": "card"})
check("a second payment for a paid booking is flagged, not applied",
      r.json().get("outcome") == "duplicate payment flagged", r.text)

# Failure on another booking
ORDER2 = "ord-server-2"
sync(ORDER2, "PENDING", 1, "cust2-uid", customer=CUST2, total=300.0)
with TestSession() as s:
    b2 = s.query(BookingDetail).filter_by(firebase_order_id=ORDER2).one()
    s.add(PaymentTransaction(transaction_ref="GZP-FAIL", booking_id=b2.booking_id, customer_id=CUST2, channel="ONLINE",
                             razorpay_order_id="order_FAIL", status="CREATED", total_amount=300, service_title=SERVICE_TITLE))
    s.commit()
as_user("cust2-uid")
r = client.post("/payments/create-order", json={"firebase_order_id": ORDER2, "amount": 300})
check("payment can't open before completion is verified", r.status_code == 409, r.text)
r = webhook("payment.failed", "payment", {"id": "pay_F", "order_id": "order_FAIL", "status": "failed",
                                           "error_code": "BAD_REQUEST_ERROR", "error_description": "Card declined"})
with TestSession() as s:
    failed_txn = s.query(PaymentTransaction).filter_by(transaction_ref="GZP-FAIL").one()
check("a failed payment is recorded with its reason",
      failed_txn.status == "FAILED" and failed_txn.failure_reason == "Card declined", failed_txn.status)

# =========================================================
# TEST 5 - partner payout
# =========================================================
with TestSession() as s:
    app_config.save_value(s, "payout_approval_required", 1, "test")

as_user("partner-uid")
r = client.get(f"/payouts/partners/{PARTNER}")
balance = r.json()["withdrawal"]["available"] if r.status_code == 200 else None
check("partner's balance includes their share of the paid job", balance and abs(balance - detail.partner_payout) < 0.01,
      r.text[:300])
r = client.post(f"/payouts/partners/{PARTNER}/withdrawals",
                json={"method": "BANK", "account_holder": "Ravi Kumar", "account_number": "123456789012", "ifsc": "HDFC0001234"})
check("withdrawal waits for finance approval", r.status_code == 200 and r.json()["status"] == "REQUESTED", r.text)
WITHDRAWAL = r.json().get("id")

staff("viewer-uid", "viewer@gigezee.in")
r = client.get("/admin/withdrawals", headers=hdr("viewer-uid"))
check("non-finance staff see only the last 4 bank digits",
      r.status_code == 200 and r.json()["items"][0]["account_number"] == "••••9012", r.json()["items"][0].get("account_number"))
staff("finance-uid", "finance@gigezee.in")
r = client.get("/admin/withdrawals", params={"status": "OPEN"}, headers=hdr("finance-uid"))
check("finance sees the full number to pay it", r.json()["items"][0]["account_number"] == "123456789012", r.text[:200])
r = client.post(f"/payouts/admin/withdrawals/{WITHDRAWAL}/approve", headers=hdr("finance-uid"))
check("without RazorpayX, approval says to pay by hand", r.status_code == 409, r.text)
r = client.post(f"/payouts/admin/withdrawals/{WITHDRAWAL}/paid", json={"utr": "UTR12345678"}, headers=hdr("finance-uid"))
check("finance marks it paid with the bank reference", r.status_code == 200 and r.json()["status"] == "PAID", r.text)
with TestSession() as s:
    payout_lines = s.query(LedgerEntry).filter_by(journal_ref=f"withdrawal:{WITHDRAWAL}").all()
    owed = sum(l.credit - l.debit for l in s.query(LedgerEntry).filter_by(account="PARTNER_PAYABLE", partner_id=PARTNER))
    sent = s.query(Notification).filter_by(user_id=P_USER, title="Payout sent").count()
check("the payout is in the ledger", len(payout_lines) == 2, payout_lines)
check("after the payout GigEzee owes the partner nothing", abs(owed) < 0.01, owed)
check("the partner is told it was paid", sent == 1, sent)
r = client.get(f"/admin/withdrawals/{WITHDRAWAL}/jobs", headers=hdr("finance-uid"))
check("admin sees which jobs the payout covered", r.status_code == 200 and len(r.json()) == 1, r.text)

# =========================================================
# TEST 6 - dispute, evidence review, refund
# =========================================================
as_user("cust-uid")
r = client.post("/complaints", json={"booking_id": str(BOOKING), "reason": "FAKE_COMPLETION",
                                      "description": "Still leaking after they left"})
check("customer reports a problem with a new reason", r.status_code == 200 and r.json()["category"] == "FAKE_COMPLETION", r.text)
COMPLAINT = r.json().get("id")
r = upload(ORDER, "COMPLAINT", "COMPLAINT", notes="Water on the floor")
check("customer adds a photo to the complaint", r.status_code == 200, r.text)

as_user("partner-uid")
r = client.post(f"/complaints/{COMPLAINT}/respond", json={"response": "I replaced the washer, will check again"})
check("partner replies", r.status_code == 200, r.text)
as_user("cust-uid")
r = client.post(f"/complaints/{COMPLAINT}/escalate")
_, d, _ = booking_of(ORDER)
check("customer escalates: booking is Disputed", r.status_code == 200 and d.lifecycle_status == "DISPUTED", d.lifecycle_status)

staff("support-uid", "support@gigezee.in")
r = client.get("/admin/disputes", headers=hdr("support-uid"))
check("support sees the open dispute", r.status_code == 200 and any(i["id"] == COMPLAINT for i in r.json()["items"]), r.text[:300])
r = client.post(f"/admin/disputes/CUSTOMER/{COMPLAINT}", json={"assigned_to": "me", "priority": "HIGH",
                                                                 "note": "Checking the photos"}, headers=hdr("support-uid"))
check("support assigns it to themselves", r.status_code == 200 and r.json()["assigned_to"] == "support@gigezee.in", r.text)

r = client.get(f"/admin/evidence/bookings/{BOOKING}", headers=hdr("support-uid"))
ev = r.json()
check("evidence page shows all twelve parts of the case",
      r.status_code == 200 and all(k in ev for k in ("booking", "customer", "partner", "report", "evidence",
                                                      "verification", "payment", "payout", "feedback", "complaints"))
      and ev["report"]["problem_description"] and len(ev["evidence"]["BEFORE"]) == 2
      and len(ev["evidence"]["DURING"]) == 1 and len(ev["evidence"]["AFTER"]) == 1
      and ev["verification"]["arrival"] == "VERIFIED" and ev["verification"]["completion"] == "VERIFIED", r.text[:400])
check("staff never see a code in the verification record", all(
    c not in r.text for c in (ARRIVAL_SMS_CODE, SCREEN_CODE, COMPLETION_CODE, FINAL_CODE)))
r = client.post(f"/admin/evidence/{FIRST_EVIDENCE}/review", json={"action": "REJECT"}, headers=hdr("support-uid"))
check("rejecting needs a reason", r.status_code == 422, r.text)
r = client.post(f"/admin/evidence/{FIRST_EVIDENCE}/review", json={"action": "FLAG", "note": "Looks like a stock photo"}, headers=hdr("support-uid"))
check("support flags suspicious evidence", r.status_code == 200 and r.json()["booking_evidence_status"] == "FLAGGED", r.text)
_, d, _ = booking_of(ORDER)
check("reviewing evidence doesn't change the booking or payment",
      d.lifecycle_status == "DISPUTED" and d.payment_status == "PAID", (d.lifecycle_status, d.payment_status))
r = client.post(f"/admin/bookings/{BOOKING}/investigation", json={"open": True, "note": "Possible fake completion"}, headers=hdr("support-uid"))
check("support opens an investigation", r.status_code == 200 and r.json()["under_investigation"], r.text)
r = client.get(f"/admin/bookings/{BOOKING}/timeline", headers=hdr("support-uid"))
kinds = {e["kind"] for e in r.json()["events"]}
check("the timeline has every kind of event", {"status", "verification", "evidence", "payment", "complaint"} <= kinds, kinds)

r = client.post("/admin/refunds", json={"booking_id": str(BOOKING), "amount": 600, "reason": "Fake completion"}, headers=hdr("support-uid"))
check("a refund can't exceed the payment", r.status_code == 409, r.text)
r = client.post("/admin/refunds", json={"booking_id": str(BOOKING), "amount": 500, "reason": "Work not done",
                                         "recover_from_partner": 400}, headers=hdr("support-uid"))
check("support raises a refund", r.status_code == 200 and r.json()["status"] == "REQUESTED", r.text)
REFUND = r.json()["id"]
r = client.post(f"/admin/refunds/{REFUND}/approve", json={}, headers=hdr("support-uid"))
check("support can't send it", r.status_code == 403, r.text)
r = client.post(f"/admin/refunds/{REFUND}/approve", json={"note": "Evidence supports it"}, headers=hdr("finance-uid"))
check("finance approves; Razorpay refunds it", r.status_code == 200 and r.json()["status"] == "PROCESSED", r.text)
_, d, _ = booking_of(ORDER)
with TestSession() as s:
    refund_lines = s.query(LedgerEntry).filter_by(entry_type="REFUND").all()
    txn = s.query(PaymentTransaction).filter_by(razorpay_payment_id="pay_1").one()
check("full refund: booking is Refunded", d.lifecycle_status == "REFUNDED", d.lifecycle_status)
check("refund journal balances and recovers from the partner",
      round(sum(l.debit for l in refund_lines), 2) == round(sum(l.credit for l in refund_lines), 2)
      and any(l.account == "PARTNER_PAYABLE" and l.debit == 400 for l in refund_lines), [(l.account, l.debit, l.credit) for l in refund_lines])
check("the payment shows it was fully refunded", txn.refund_status == "FULL" and txn.amount_refunded == 500, txn.refund_status)
check("Razorpay got our reference as the receipt",
      any(c[1].endswith("/refund") and c[2]["receipt"].startswith("GZR-") for c in RAZORPAY["calls"]))
r = client.post("/admin/refunds", json={"booking_id": str(BOOKING), "amount": 1, "reason": "Again please"}, headers=hdr("finance-uid"))
check("nothing left to refund", r.status_code == 409, r.text)

as_user("partner-uid")
r = client.get(f"/payouts/partners/{PARTNER}")
check("the recovery comes off the partner's balance", abs(r.json()["withdrawal"]["available"] + 400) < 0.01,
      r.json()["withdrawal"]["available"])

staff("owner-uid", "owner@gigezee.in")
r = client.post(f"/admin/complaints/{COMPLAINT}/decide", json={"decision": "UPHOLD", "note": "Refunded", "severity": "WARNING"},
                headers=hdr("owner-uid"))
check("the complaint is decided", r.status_code == 200 and r.json()["status"] == "UPHELD", r.text)
_, d, _ = booking_of(ORDER)
check("a refunded booking stays Refunded", d.lifecycle_status == "REFUNDED", d.lifecycle_status)
with TestSession() as s:
    steps = [h.action for h in s.query(DisputeHistory).filter_by(complaint_id=uuid.UUID(COMPLAINT)).order_by(DisputeHistory.created_at)]
check("the dispute history is complete",
      steps[:2] == ["CREATED", "EVIDENCE"] and {"REPLIED", "STATUS", "ASSIGNED", "PRIORITY", "NOTE", "RESOLVED"} <= set(steps), steps)

# Partner complaint
as_user("partner-uid")
r = client.post(f"/jobs/{ORDER}/partner-complaint", json={"category": "CUSTOMER_MISCONDUCT", "description": "Customer was abusive"})
check("partner reports a problem", r.status_code == 200 and r.json()["status"] == "OPEN", r.text)
PCOMPLAINT = r.json()["id"]
r = client.post(f"/jobs/{ORDER}/partner-complaint", json={"category": "OTHER", "description": "again and again"})
check("one report per job", r.status_code == 409)
r = client.post(f"/admin/disputes/PARTNER/{PCOMPLAINT}", json={"status": "RESOLVED"}, headers=hdr("support-uid"))
check("closing needs a resolution", r.status_code == 422, r.text)
r = client.post(f"/admin/disputes/PARTNER/{PCOMPLAINT}", json={"status": "RESOLVED", "resolution_notes": "Warned the customer"}, headers=hdr("support-uid"))
check("support resolves the partner's report", r.status_code == 200 and r.json()["status"] == "RESOLVED", r.text)

# =========================================================
# TEST 7 - admin security
# =========================================================
as_user("stranger-uid", "nosy@example.com")
r = client.post("/admin/session")
check("someone not on staff can't start a session", r.status_code == 403, r.text)
check("...or read the dashboard", client.get("/admin/dashboard").status_code == 403)
as_user("owner-uid", "owner@gigezee.in")
r = client.get("/admin/dashboard")
check("staff without a session are turned away", r.status_code == 401 and r.json()["detail"]["code"] == "admin_session_required", r.text)
r = client.get("/admin/dashboard", headers={"X-Admin-Session": "made-up"})
check("a made-up session is refused", r.status_code == 401)
r = client.get("/admin/dashboard", headers={"X-Admin-Session": TOKENS["viewer-uid"]})
check("another person's session doesn't work", r.status_code == 401)
staff("owner-uid", "owner@gigezee.in")
check("a live session works", client.get("/admin/dashboard", headers=hdr("owner-uid")).status_code == 200)

r = client.post("/admin/session/end", headers=hdr("owner-uid"))
check("signing out ends the session", r.json() == {"ended": True}, r.text)
check("...at once", client.get("/admin/dashboard", headers=hdr("owner-uid")).status_code == 401)

staff("owner-uid", "owner@gigezee.in")
with TestSession() as s:
    row = s.query(AdminSession).filter_by(token_hash=hashlib.sha256(TOKENS["owner-uid"].encode()).hexdigest()).one()
    row.last_seen_at = datetime.utcnow() - timedelta(minutes=31)
    s.commit()
r = client.get("/admin/dashboard", headers=hdr("owner-uid"))
check("an idle session expires", r.status_code == 401 and r.json()["detail"]["code"] == "admin_session_expired", r.text)
with TestSession() as s:
    check("no session token is stored, only its hash",
          TOKENS["owner-uid"] not in "\n".join(x.token_hash for x in s.query(AdminSession)))

staff("owner-uid", "owner@gigezee.in")
staff("viewer-uid", "viewer@gigezee.in")
r = client.get("/admin/sessions", headers=hdr("owner-uid"))
viewer_session = next(x for x in r.json()["items"] if x["staff_email"] == "viewer@gigezee.in")
check("a Super Admin sees live sessions", r.status_code == 200 and viewer_session["live"], r.text[:200])
check("a viewer can't list sessions", client.get("/admin/sessions", headers=hdr("viewer-uid")).status_code == 403)
for path, body in ((f"/admin/refunds/{REFUND}/approve", {}), (f"/admin/bookings/{BOOKING}/verification/ARRIVAL/override", {"reason": "x" * 12}),
                   ("/admin/platform-settings", None), (f"/admin/users/{CUST2}/suspend", {"reason": "abusive"}),
                   ("/admin/ledger/adjustments", {"debit_account": "GATEWAY", "credit_account": "REFUNDS", "amount": 1, "reason": "testing"})):
    r = client.put(path, json={"values": {}}, headers=hdr("viewer-uid")) if body is None else client.post(path, json=body, headers=hdr("viewer-uid"))
    check(f"a viewer can't {path.split('/')[2]} ({path.rsplit('/', 1)[-1]})", r.status_code == 403, r.status_code)
check("support can't read webhooks", client.get("/admin/webhooks", headers=hdr("support-uid")).status_code == 403)
r = client.post(f"/admin/sessions/{viewer_session['id']}/revoke", json={"reason": "Lost laptop"}, headers=hdr("owner-uid"))
check("a Super Admin ends someone's session", r.status_code == 200 and not r.json()["live"], r.text)
check("...which stops working", client.get("/admin/dashboard", headers=hdr("viewer-uid")).status_code == 401)

# Role permissions can be narrowed by a Super Admin
r = client.put("/admin/permissions/SUPPORT", json={"permissions": ["view", "trust", "staff"]}, headers=hdr("owner-uid"))
check("no role but Super Admin can manage staff", r.status_code == 400, r.text)
r = client.put("/admin/permissions/SUPPORT", json={"permissions": ["view", "trust"]}, headers=hdr("owner-uid"))
check("a Super Admin narrows Support", r.status_code == 200 and "evidence" not in r.json()["permissions"], r.text)
app_config.forget_cached_values()
r = client.post(f"/admin/evidence/{FIRST_EVIDENCE}/review", json={"action": "APPROVE"}, headers=hdr("support-uid"))
check("support loses evidence review at once", r.status_code == 403, r.text)
client.put("/admin/permissions/SUPPORT", json={"permissions": None}, headers=hdr("owner-uid"))
app_config.forget_cached_values()
r = client.post(f"/admin/evidence/{FIRST_EVIDENCE}/review", json={"action": "APPROVE"}, headers=hdr("support-uid"))
check("...and gets it back on reset", r.status_code == 200, r.text)

# Staff never get codes; suspended customers can't act
as_user("owner-uid")
check("staff can't fetch a customer's code", client.post(f"/jobs/{ORDER2}/arrival/code").status_code == 403)
staff("ops-uid", "ops@gigezee.in")
r = client.post(f"/admin/users/{CUST2}/suspend", json={"reason": "Abusive to partners"}, headers=hdr("ops-uid"))
check("operations suspends a customer", r.status_code == 200 and r.json()["account_status"] == "SUSPENDED", r.text)
r = sync(ORDER2, "PENDING", 1, "cust2-uid", customer=CUST2, total=300.0)
check("a suspended customer can't change anything", r.status_code == 403 and r.json()["detail"]["code"] == "account_suspended", r.text)
as_user("cust2-uid")
check("...but can still read their own bills", client.get(f"/bookings/billing/{CUST2}").status_code == 200)
r = client.post(f"/admin/users/{CUST2}/restore", json={"reason": "Apologised"}, headers=hdr("ops-uid"))
check("operations restores them", r.status_code == 200 and r.json()["account_status"] == "ACTIVE", r.text)
r = client.post(f"/admin/users/{OWNER}/suspend", json={"reason": "testing"}, headers=hdr("ops-uid"))
check("staff accounts can't be suspended", r.status_code == 409, r.text)


def latest_notice(user_id):
    with TestSession() as s:
        n = s.query(Notification).filter_by(user_id=user_id).order_by(Notification.created_at.desc()).first()
        return n and (n.target, n.title, n.description, n.screen, n.tab)


check("a customer's suspension notices go to the customer app",
      latest_notice(CUST2)[:2] == ("member", "Your account is restored"), latest_notice(CUST2))
r = client.post(f"/admin/users/{P_USER}/suspend", json={"reason": "Fake documents."}, headers=hdr("ops-uid"))
check("a suspended partner is told in the partner app, where they'll see it",
      r.status_code == 200 and latest_notice(P_USER) == (
          "partner", "Your account is suspended",
          "Reason: Fake documents. You can't take jobs or make changes until GigEzee restores it. "
          "Contact GigEzee support if you think this is a mistake.", "partner", "home"),
      latest_notice(P_USER))
r = client.post(f"/admin/users/{P_USER}/restore", json={"reason": "Documents re-checked"}, headers=hdr("ops-uid"))
check("...and so is the restore",
      r.status_code == 200 and latest_notice(P_USER)[:2] == ("partner", "Your account is restored"),
      latest_notice(P_USER))

# Overrides need the permission and a reason; they're recorded as overrides
sync(ORDER2, "ACCEPTED", 2, "partner-uid", customer=CUST2, total=300.0)
r = client.post(f"/admin/bookings/{ORDER2}/verification/ARRIVAL/override", json={"reason": "short"}, headers=hdr("ops-uid"))
check("an override needs a real reason", r.status_code == 422, r.text)
r = client.post(f"/admin/bookings/{ORDER2}/verification/ARRIVAL/override",
                json={"reason": "Customer's phone was stolen; confirmed by call"}, headers=hdr("ops-uid"))
check("operations overrides arrival in a dispute", r.status_code == 200 and r.json()["arrival"] == "OVERRIDDEN", r.text)
with TestSession() as s:
    o = s.query(VerificationAttempt).filter_by(outcome="OVERRIDE").one()
check("the override is logged with who and why", o.actor_email == "ops@gigezee.in" and "stolen" in o.detail, o.detail)

# =========================================================
# TEST 8 - data integrity
# =========================================================
staff("owner-uid", "owner@gigezee.in")
r = client.get("/admin/integrity", headers=hdr("owner-uid"))
checks = {c["key"]: c for c in r.json()["checks"]}
check("integrity: every paid booking is in the ledger", checks["paid_not_in_ledger"]["ok"], checks["paid_not_in_ledger"])
check("integrity: every journal balances", checks["unbalanced"]["ok"], checks["unbalanced"])
check("integrity: payouts are in the ledger", checks["payouts_not_in_ledger"]["ok"], checks["payouts_not_in_ledger"])
check("integrity: no over-refunds", checks["over_refunded"]["ok"])
check("integrity: the duplicate payment is listed for a refund", checks["duplicates"]["count"] == 1, checks["duplicates"])

with TestSession() as s:
    debit = sum(l.debit for l in s.query(LedgerEntry))
    credit = sum(l.credit for l in s.query(LedgerEntry))
    gateway = sum(l.debit - l.credit for l in s.query(LedgerEntry).filter_by(account="GATEWAY"))
check("trial balance: total debits equal total credits", round(debit, 2) == round(credit, 2), (debit, credit))
check("money held = paid in - paid out - refunded", round(gateway, 2) == round(500 - detail.partner_payout - 500, 2), gateway)

with TestSession() as s:
    B2_ID = s.query(BookingDetail).filter_by(firebase_order_id=ORDER2).one().booking_id
    s.get(Booking, B2_ID).status = "COMPLETED"
    s.commit()
r = client.get("/admin/integrity", headers=hdr("owner-uid"))
checks = {c["key"]: c for c in r.json()["checks"]}
check("integrity spots a completion the backend never verified",
      not checks["completed_unverified"]["ok"] and checks["completed_unverified"]["count"] == 1, checks["completed_unverified"])
with TestSession() as s:
    s.get(Booking, B2_ID).status = "ACCEPTED"
    s.commit()

# Backfill: an old payment from before the ledger existed
with TestSession() as s:
    old = Booking(id=uuid.uuid4(), user_id=CUST, partner_id=PARTNER, service_id=SERVICE_ID, status="COMPLETED",
                  total_amount=320, booking_time=now - timedelta(days=40), created_at=now - timedelta(days=40))
    s.add(old)
    s.flush()
    s.add(BookingDetail(booking_id=old.id, firebase_order_id="ord-old", payment_status="PAID", amount_paid=320,
                        razorpay_payment_id="pay_OLD", razorpay_order_id="order_OLDX", paid_at=now - timedelta(days=40),
                        trust_fee=20, commission_amount=30, partner_payout=270))
    s.commit()
r = client.post("/admin/ledger/backfill", json={"dry_run": True}, headers=hdr("owner-uid"))
check("backfill dry run counts what's missing", r.json()["online_payments"] == 1, r.text)
r = client.post("/admin/ledger/backfill", json={"dry_run": False}, headers=hdr("owner-uid"))
r2 = client.post("/admin/ledger/backfill", json={"dry_run": False}, headers=hdr("owner-uid"))
check("backfill posts it once, however often it runs", r.json()["online_payments"] == 1 and r2.json()["online_payments"] == 0, (r.text, r2.text))
r = client.get("/admin/ledger/summary", headers=hdr("owner-uid"))
check("ledger summary: no unbalanced journals", r.status_code == 200 and r.json()["unbalanced"] == [], r.text[:300])

r = client.post("/admin/ledger/adjustments", json={"debit_account": "PARTNER_PAYABLE", "credit_account": "GATEWAY",
                                                    "amount": 10, "reason": "Correction"}, headers=hdr("owner-uid"))
check("an adjustment touching a partner names the partner", r.status_code == 422, r.text)
r = client.post("/admin/ledger/adjustments", json={"debit_account": "GATEWAY", "credit_account": "PLATFORM_COMMISSION",
                                                    "amount": 10, "reason": "Bank interest credited"}, headers=hdr("owner-uid"))
check("a balanced adjustment is posted", r.status_code == 200 and r.json()["journal_ref"].startswith("adjustment:"), r.text)

# =========================================================
# Dashboard, reports, settings, legacy compatibility
# =========================================================
r = client.get("/admin/dashboard", headers=hdr("owner-uid"))
dash = r.json()
check("dashboard counts people from the database",
      dash["people"]["customers"] >= 3 and dash["people"]["partners"] == 1 and dash["people"]["verified_partners"] == 1,
      dash["people"])
check("dashboard money: payments, refunds, failures",
      dash["money"]["customer_payments"] == 820 and dash["money"]["refunds"] == 500
      and dash["money"]["failed_transactions"] == 1 and dash["money"]["partner_payouts"] == round(detail.partner_payout, 2),
      dash["money"])
check("dashboard revenue = commission + trust fees",
      dash["money"]["revenue"] == round(dash["money"]["commission"] + dash["money"]["trust_fees"], 2), dash["money"])
check("dashboard complaints by side", dash["complaints"]["customer"] == 1 and dash["complaints"]["partner"] == 1, dash["complaints"])
check("dashboard charts", len(dash["revenue"]["daily"]) == 30 and dash["revenue"]["monthly"] and dash["categories"]
      and dash["partner_performance"], list(dash["revenue"]))

for kind in ("transactions", "refunds", "ledger", "verification", "evidence", "disputes", "revenue_daily",
             "revenue_monthly", "revenue_annual", "service_earnings", "partner_performance", "customer_growth", "booking_rates"):
    r = client.get(f"/admin/reports/{kind}", params={"format": "csv"}, headers=hdr("owner-uid"))
    check(f"report: {kind} (CSV)", r.status_code == 200 and int(r.headers["X-Report-Rows"]) >= 1, (r.status_code, r.text[:200]))
r = client.get("/admin/reports/ledger", params={"format": "xlsx"}, headers=hdr("owner-uid"))
check("report: ledger (Excel)", r.status_code == 200 and r.content[:2] == b"PK", r.status_code)
r = client.get("/admin/reports/verification", params={"format": "csv"}, headers=hdr("owner-uid"))
check("the OTP log export holds no code", all(c not in r.text for c in (ARRIVAL_SMS_CODE, COMPLETION_CODE, FINAL_CODE)))

r = client.get("/admin/platform-settings", headers=hdr("owner-uid"))
check("platform settings are grouped", r.status_code == 200 and len(r.json()["groups"]) >= 5, r.text[:200])
r = client.put("/admin/platform-settings", json={"values": {"otp_expiry_minutes": 15, "otp_max_attempts": 99}}, headers=hdr("owner-uid"))
check("an out-of-range value saves nothing", r.status_code == 400 and app_config.setting("otp_expiry_minutes") == 10, r.text)
r = client.put("/admin/platform-settings", json={"values": {"otp_expiry_minutes": 15}}, headers=hdr("owner-uid"))
app_config.forget_cached_values()
check("a valid change is saved and audited", r.status_code == 200 and app_config.setting("otp_expiry_minutes") == 15, r.text[:200])
staff("finance-uid", "finance@gigezee.in")
r = client.put("/admin/platform-settings", json={"values": {"otp_expiry_minutes": 12}}, headers=hdr("finance-uid"))
check("finance can't change platform settings", r.status_code == 403, r.text)

r = client.get("/admin/verification/attempts", headers=hdr("owner-uid"))
check("OTP logs list attempts with outcomes", r.status_code == 200 and r.json()["total"] >= 10
      and r.json()["overrides"] >= 1, r.text[:200])
r = client.get("/admin/partner-verification", params={"stage": "VERIFIED"}, headers=hdr("owner-uid"))
check("partner verification queue", r.status_code == 200 and r.json()["total"] == 1, r.text[:200])
r = client.get("/admin/reviews", headers=hdr("owner-uid"))
check("reviews page", r.status_code == 200, r.text[:200])
r = client.get("/admin/notification-deliveries", params={"channel": "SMS"}, headers=hdr("owner-uid"))
check("SMS deliveries are listed, masked", r.status_code == 200 and all("*" in (i["destination"] or "*") for i in r.json()["items"]), r.text[:200])

with TestSession() as s:
    audit_actions = {a for (a,) in s.query(AdminAuditLog.action).distinct()}
check("staff actions are in the audit trail",
      {"session.start", "session.end", "session.revoke", "evidence.view", "evidence.flag", "refund.request",
       "refund.approve", "booking.investigation", "verification.override", "user.suspend", "user.restore",
       "permissions.update", "ledger.backfill", "ledger.adjust", "settings.platform", "withdrawal.paid"} <= audit_actions,
      sorted(audit_actions))

# Older apps keep working the old way
LEGACY = "ord-legacy-1"
sync(LEGACY, "PENDING", 1, "cust-uid", mode=None, total=400.0)
sync(LEGACY, "ACCEPTED", 4, "partner-uid", mode=None, total=400.0)
b, d, _ = booking_of(LEGACY)
check("legacy bookings: the device still moves the job along", b.status == "IN_PROGRESS" and d.verification_mode is None, b.status)
sync(LEGACY, "COMPLETED", 5, "cust-uid", mode=None, total=400.0)
as_user("cust-uid")
r = client.post("/payments/create-order", json={"firebase_order_id": LEGACY, "amount": 400})
check("legacy bookings: payment opens as before", r.status_code == 200, r.text)
as_user("partner-uid")
check("legacy bookings: server codes aren't used", client.post(f"/jobs/{LEGACY}/arrival/request").status_code == 409)

r = client.get("/config")
check("config tells the app whether server codes are on", "server_otp" in r.json() and "evidence_min_before" in r.json())

# =========================================================
# Saved evidence: the partner sees, relabels and takes back their files
# while the stage is open; staff still see everything
# =========================================================
EDIT = "ord-server-edit"
sync(EDIT, "PENDING", 1, "cust-uid")
sync(EDIT, "ACCEPTED", 2, "partner-uid")
EDIT_BOOKING = booking_of(EDIT)[0].id
as_user("partner-uid")
client.post(f"/jobs/{EDIT}/arrival/request")
as_user("cust-uid")
edit_code = client.post(f"/jobs/{EDIT}/arrival/code").json()["code"]
as_user("partner-uid")
r = client.post(f"/jobs/{EDIT}/arrival/verify", json={"code": edit_code})
check("evidence edits: arrival verified on a fresh job", r.status_code == 200, r.text)

r = upload(EDIT, "BEFORE", "PROBLEM", notes="Blurry one")
WRONG = r.json()["evidence"]["id"]
check("a new file tells the partner they can still change it", r.json()["evidence"]["can_edit"] is True, r.text)
KEEP = upload(EDIT, "BEFORE", "AFFECTED_AREA", PNG, "image/png").json()["evidence"]["id"]

r = client.patch(f"/jobs/{EDIT}/evidence/{WRONG}", json={"category": "DAMAGED_EQUIPMENT", "notes": "  Burnt wire  "})
item = r.json().get("evidence", {})
check("the partner relabels a saved photo and changes its note",
      r.status_code == 200 and item["category"] == "DAMAGED_EQUIPMENT" and item["notes"] == "Burnt wire" and item["edited"],
      r.text)
r = client.patch(f"/jobs/{EDIT}/evidence/{WRONG}", json={"category": "FINAL_RESULT"})
check("a label from another stage is refused", r.status_code == 422, r.text)
r = client.patch(f"/jobs/{EDIT}/evidence/{uuid.uuid4()}", json={"notes": "x"})
check("an unknown file is not found", r.status_code == 404, r.text)

as_user("cust-uid")
check("the customer can't change the partner's file",
      client.patch(f"/jobs/{EDIT}/evidence/{WRONG}", json={"notes": "fake"}).status_code == 403)
check("...or remove it", client.delete(f"/jobs/{EDIT}/evidence/{WRONG}").status_code == 403)
as_user("stranger-uid")
check("a stranger can't remove it", client.delete(f"/jobs/{EDIT}/evidence/{WRONG}").status_code == 403)

as_user("partner-uid")
r = client.delete(f"/jobs/{EDIT}/evidence/{WRONG}")
check("the partner removes a wrong photo, and it stops counting",
      r.status_code == 200 and r.json()["state"]["evidence"]["BEFORE"] == 1, r.text)
r = client.get(f"/jobs/{EDIT}/evidence")
check("...and stops showing in the apps", [i["id"] for i in r.json()["items"]] == [KEEP], r.text[:300])
with TestSession() as s:
    removed = s.get(ServiceEvidence, uuid.UUID(WRONG))
    kept_bytes = evidence_store.read_blob(s, removed)
check("...but the file and its record are kept",
      removed.withdrawn_at is not None and kept_bytes == JPEG and removed.category == "DAMAGED_EQUIPMENT")
check("removing it twice is refused", client.delete(f"/jobs/{EDIT}/evidence/{WRONG}").status_code == 404)
check("a removed file can't be edited",
      client.patch(f"/jobs/{EDIT}/evidence/{WRONG}", json={"notes": "x"}).status_code == 404)

client.delete(f"/jobs/{EDIT}/evidence/{KEEP}")
r = client.post(f"/jobs/{EDIT}/start", json={"inspection_notes": "Wire burnt"})
check("with every before-work photo removed, work can't start", r.status_code == 409, r.text)
NEW_BEFORE = upload(EDIT, "BEFORE", "PROBLEM").json()["evidence"]["id"]
r = client.post(f"/jobs/{EDIT}/start", json={"inspection_notes": "Wire burnt"})
check("a new photo lets work start", r.status_code == 200 and r.json()["started_at"], r.text)
r = client.patch(f"/jobs/{EDIT}/evidence/{NEW_BEFORE}", json={"notes": "changed later"})
check("before-work files are locked once work starts", r.status_code == 409, r.text)
check("...and can't be removed", client.delete(f"/jobs/{EDIT}/evidence/{NEW_BEFORE}").status_code == 409)
r = client.get(f"/jobs/{EDIT}/evidence")
check("the list says which files are locked",
      [i["can_edit"] for i in r.json()["items"] if i["id"] == NEW_BEFORE] == [False], r.text[:300])

REVIEWED = upload(EDIT, "DURING", "REPAIR_PROCESS").json()["evidence"]["id"]
r = client.post(f"/admin/evidence/{REVIEWED}/review", json={"action": "APPROVE"},
                headers=staff("support-uid", "support@gigezee.in"))
check("staff approve a during-work photo", r.status_code == 200, r.text)
as_user("partner-uid")
r = client.patch(f"/jobs/{EDIT}/evidence/{REVIEWED}", json={"notes": "after review"})
check("a file staff have reviewed is locked", r.status_code == 409 and "reviewed" in r.text, r.text)

AFTER_ID = upload(EDIT, "AFTER", "FINAL_RESULT").json()["evidence"]["id"]
r = client.post(f"/jobs/{EDIT}/completion/request", json={"completion_notes": "Rewired the socket"})
check("completion is requested", r.status_code == 200, r.text)
check("after-work files are locked once the completion code is asked for",
      client.delete(f"/jobs/{EDIT}/evidence/{AFTER_ID}").status_code == 409)

r = client.get(f"/admin/evidence/bookings/{EDIT_BOOKING}", headers=hdr("support-uid"))
staff_before = {i["id"]: i for i in r.json()["evidence"]["BEFORE"]} if r.status_code == 200 else {}
check("staff still see removed files, marked as removed and edited",
      len(staff_before) == 3 and staff_before[WRONG]["withdrawn_at"] and staff_before[WRONG]["edited_at"]
      and staff_before[KEEP]["withdrawn_at"] and not staff_before[NEW_BEFORE]["withdrawn_at"], r.text[:400])
r = client.get(f"/admin/bookings/{EDIT_BOOKING}/timeline", headers=hdr("support-uid"))
titles = [e.get("title", "") for e in r.json().get("events", [])]
check("the booking timeline shows the edit and the removals",
      sum("removed by the uploader" in t for t in titles) == 2 and any("note changed" in t for t in titles), titles)
for evidence_id in (NEW_BEFORE, AFTER_ID):
    r = client.post(f"/admin/evidence/{evidence_id}/review", json={"action": "APPROVE"}, headers=hdr("support-uid"))
with TestSession() as s:
    removed_statuses = {s.get(ServiceEvidence, uuid.UUID(i)).status for i in (WRONG, KEEP)}
check("removed files don't hold the booking in review",
      r.status_code == 200 and r.json()["booking_evidence_status"] == "APPROVED"
      and removed_statuses == {"PENDING_REVIEW"}, (r.text[:200], removed_statuses))
r = client.post(f"/admin/evidence/bookings/{EDIT_BOOKING}/review", json={"action": "APPROVE_ALL"},
                headers=hdr("support-uid"))
with TestSession() as s:
    removed_statuses = {s.get(ServiceEvidence, uuid.UUID(i)).status for i in (WRONG, KEEP)}
check("'approve all' leaves removed files alone",
      r.status_code == 200 and r.json()["evidence_status"] == "APPROVED" and removed_statuses == {"PENDING_REVIEW"},
      (r.text[:200], removed_statuses))

# =========================================================
# Files on Google Cloud Storage, and moving them there
# =========================================================
from google.api_core.exceptions import NotFound, PreconditionFailed, ServiceUnavailable
from app import google_storage
from app.models.evidence import EvidenceBlob
from scripts import move_files

GCS, TAGS = {}, {}
GCS_DOWN = {"on": False}
PHOTOS, EVIDENCE = "test-photos", "test-evidence"


class FakeBlob:
    """The parts of google.cloud.storage's Blob the app uses."""
    cache_control = None
    generation = 1

    def __init__(self, bucket, path):
        self.key, self.client = (bucket, path), FakeGoogle

    def upload_from_string(self, data, content_type, if_generation_match, checksum, timeout):
        if GCS_DOWN["on"]:
            raise ServiceUnavailable("down")
        if self.key in GCS and if_generation_match == 0:
            raise PreconditionFailed("exists")
        GCS[self.key] = (data, content_type)

    @property
    def metadata(self):
        return {"upload-id": TAGS.get(self.key)}

    def download_as_bytes(self, timeout, end=None, if_generation_match=None):
        if self.key not in GCS:
            raise NotFound("missing")
        return GCS[self.key][0][:None if end is None else end + 1]

    def delete(self, timeout, if_generation_match=None):
        if GCS_DOWN["on"]:
            raise ServiceUnavailable("down")
        if GCS.pop(self.key, None) is None:
            raise NotFound("missing")

    def generate_signed_url(self, version, expiration, method, headers=None):
        return f"https://signed.test/{self.key[0]}/{self.key[1]}?m={method}&s={int(expiration.total_seconds())}"


class FakeGoogle:
    class _credentials:
        sign_bytes = None

    def bucket(self, name):
        return type("Bucket", (), {
            "blob": staticmethod(lambda path: FakeBlob(name, path)),
            "get_blob": staticmethod(lambda path, timeout: FakeBlob(name, path) if (name, path) in GCS else None)})


google_storage._state["client"] = FakeGoogle()
google_storage.NO_LIVE_SERVICES = False
BIG = "/evidence/upload-link"


def row_of(evidence_id):
    with TestSession() as s:
        return s.get(ServiceEvidence, uuid.UUID(str(evidence_id)))


G = "gcs-order"
sync(G, "PENDING", 1, "cust-uid")
as_user("cust-uid")
r = client.post(f"/jobs/{G}{BIG}", json={"stage": "BEFORE", "content_type": "video/mp4", "size": 35_000_000})
check("without Google storage a big video goes through the API as before", r.json() == {"direct": False}, r.text)

IN_DATABASE = upload(G, "BEFORE", "PROBLEM").json()["evidence"]["id"]
google_storage.PHOTOS_BUCKET, google_storage.EVIDENCE_BUCKET = PHOTOS, EVIDENCE

r = upload(G, "BEFORE", "PROBLEM", PNG, "image/png")
item = r.json()["evidence"]
row = row_of(item["id"])
check("new evidence is stored in the private Google bucket",
      (row.storage_backend, row.bucket) == ("GOOGLE", EVIDENCE) and GCS[(EVIDENCE, row.storage_path)] == (PNG, "image/png"), r.text)
check("...and shown through a five minute link", item["url"].startswith("https://signed.test/") and "s=300" in item["url"], item)
urls = {i["id"]: i["url"] for i in client.get(f"/jobs/{G}/evidence").json()["items"]}
check("files stored earlier still open from where they are", urls[IN_DATABASE].startswith("/evidence/"), urls)

GCS_DOWN["on"] = True
r = upload(G, "BEFORE", "PROBLEM")
GCS_DOWN["on"] = False
with TestSession() as s:
    spare = s.get(EvidenceBlob, uuid.UUID(r.json()["evidence"]["id"]))
check("with Google down the file is kept in the database",
      r.status_code == 200 and row_of(r.json()["evidence"]["id"]).storage_backend == "DATABASE" and spare.data == JPEG, r.text)

# ---- a video too big for Cloud Run ----
r = client.post(f"/jobs/{G}{BIG}", json={"stage": "BEFORE", "content_type": "video/mp4", "size": 35_000_000})
link = r.json()
G_BOOKING = booking_of(G)[0].id
HELD = (EVIDENCE, f"incoming/{G_BOOKING}/{CUST}")
check("a big video gets a link to send it straight to Google",
      link["direct"] and link["method"] == "PUT" and HELD[1] in link["url"]
      and link["headers"] == {"Content-Type": "video/mp4", "x-goog-content-length-range": "0,41943040",
                              "x-goog-meta-upload-id": link["upload_id"]}, r.text)
again = client.post(f"/jobs/{G}{BIG}", json={"stage": "BEFORE", "content_type": "video/mp4", "size": 35_000_000}).json()
check("asking again gives the same place, so uploads can't pile up",
      again["url"] == link["url"] and again["upload_id"] != link["upload_id"], again)
check("a video over 40 MB gets no link", client.post(
    f"/jobs/{G}{BIG}", json={"stage": "BEFORE", "content_type": "video/mp4", "size": 41_943_041}).status_code == 400)
check("only videos get a link", client.post(
    f"/jobs/{G}{BIG}", json={"stage": "BEFORE", "content_type": "text/html", "size": 10}).status_code == 400)
check("no link for a stage that isn't open", client.post(
    f"/jobs/{G}{BIG}", json={"stage": "AFTER", "content_type": "video/mp4", "size": 10}).status_code == 403)
as_user("stranger-uid")
check("a stranger gets no link", client.post(
    f"/jobs/{G}{BIG}", json={"stage": "BEFORE", "content_type": "video/mp4", "size": 10}).status_code in (403, 404))


def claim(upload_id, **files):
    return client.post(f"/jobs/{G}/evidence", data={"stage": "BEFORE", "category": "VIDEO_EXPLANATION",
                                                    "upload_id": upload_id}, **files)


as_user("cust-uid")
check("a video that never arrived isn't added", claim(link["upload_id"]).status_code == 409)
GCS[HELD], TAGS[HELD] = (MP4, "video/mp4"), again["upload_id"]
check("an upload replaced by a later one can't be claimed", claim(link["upload_id"]).status_code == 409)
TAGS[HELD] = link["upload_id"]
sync(G, "ACCEPTED", 2, "partner-uid")
as_user("partner-uid")
check("another person on the job can't claim the upload", claim(link["upload_id"]).status_code in (403, 409))
as_user("cust-uid")
check("a made-up upload ID is refused", claim("../../other").status_code == 422)
r = claim(link["upload_id"])
row = row_of(r.json()["evidence"]["id"]) if r.status_code == 200 else None
check("the arrived video becomes evidence, with its fingerprint",
      row is not None and row.file_type == "VIDEO" and row.sha256 == evidence_store.sha256(MP4)
      and GCS[(EVIDENCE, row.storage_path)][0] == MP4, r.text)
check("...and the holding folder is emptied", HELD not in GCS)
GCS[HELD] = (b"<html>not a video</html>", "video/mp4")
check("something that isn't a video is refused by its bytes", claim(link["upload_id"]).status_code == 400)
del GCS[HELD]
r = client.post(f"/jobs/{G}/evidence", data={"stage": "BEFORE", "category": "PROBLEM"})
check("no file and no upload ID is refused", r.status_code == 422, r.text)

head = staff("support-uid", "support@gigezee.in")
r = client.post(f"/admin/evidence/bookings/{G_BOOKING}/upload-link", json={"content_type": "video/webm", "size": 30_000_000}, headers=head)
check("staff get an upload link too", r.status_code == 200 and r.json()["direct"], r.text)
with TestSession() as s:
    support_id = s.query(User.id).filter(User.firebase_uid == "support-uid").scalar()
STAFF_HELD = (EVIDENCE, f"incoming/{G_BOOKING}/{support_id}")
GCS[STAFF_HELD], TAGS[STAFF_HELD] = (MP4, "video/webm"), r.json()["upload_id"]
r = client.post(f"/admin/evidence/bookings/{G_BOOKING}/upload", headers=head,
                data={"notes": "Sent by email", "upload_id": r.json()["upload_id"]})
check("...and add the video to the case", r.status_code == 200 and r.json()["storage"] == "GOOGLE", r.text)

# ---- profile photo ----
as_user("cust-uid")
r = client.post("/users/me/avatar", files={"file": ("me.png", io.BytesIO(PNG), "image/png")})
prefix = f"https://storage.googleapis.com/{PHOTOS}/"
check("a new profile photo goes to the public Google bucket",
      r.status_code == 200 and r.json()["avatar"].startswith(prefix)
      and GCS[(PHOTOS, r.json()["avatar"][len(prefix):])] == (PNG, "image/png"), r.text)

# ---- copying what is on Supabase ----
SUPA = "https://proj.supabase.test"
OLD = {}


def fake_supabase(url, timeout, headers=None):
    name = url.replace(f"{SUPA}/storage/v1/object/", "")
    # Without the key, only the public bucket answers
    data = OLD.get(name) if headers else OLD.get(name[7:]) if name.startswith("public/profile-photos/") else None
    return type("R", (), {"status_code": 200 if data is not None else 400, "content": data, "text": "not_found"})


move_files.SUPABASE_URL, move_files.SUPABASE_SERVICE_ROLE_KEY = SUPA, "key"
move_files.requests = type("Requests", (), {"get": staticmethod(fake_supabase),
                                            "RequestException": move_files.requests.RequestException})


def on_supabase(data, stored=True, recorded=None, **fields):
    with TestSession() as s:
        path = f"{G_BOOKING}/before-service/{uuid.uuid4()}.jpg"
        row = ServiceEvidence(
            id=uuid.uuid4(), booking_id=G_BOOKING, customer_id=CUST, uploaded_by_user_id=CUST, uploader_role="CUSTOMER",
            stage="BEFORE", category="PROBLEM", storage_backend="SUPABASE", bucket="gigezee-evidence", storage_path=path,
            file_type="IMAGE", content_type="image/jpeg", size_bytes=len(data),
            sha256=evidence_store.sha256(recorded or data), status="PENDING_REVIEW", created_at=now, **fields)
        s.add(row)
        s.commit()
        if stored:
            OLD[f"gigezee-evidence/{path}"] = data
        return row.id


def set_avatar(uid, value):
    with TestSession() as s:
        s.query(User).filter(User.firebase_uid == uid).update({"avatar": value})
        s.commit()


def avatar_of(uid):
    with TestSession() as s:
        return s.query(User.avatar).filter(User.firebase_uid == uid).scalar()


def run_copy():
    with TestSession() as s:
        return move_files.copy(s)


GOOD, PURGED = on_supabase(JPEG), on_supabase(JPEG, stored=False, purged_at=now)
CHANGED, LOST = on_supabase(JPEG, recorded=PNG), on_supabase(JPEG, stored=False)
PUBLIC = f"{SUPA}/storage/v1/object/public/profile-photos/"
OLD["profile-photos/profiles/a%20b/me.png"], OLD["profile-photos/evil.png"] = PNG, b"<script>"
set_avatar("cust2-uid", PUBLIC + "profiles/a%20b/me.png")
set_avatar("stranger-uid", PUBLIC + "evil.png")
SECRET = f"{G_BOOKING}/before-service/{uuid.uuid4()}.jpg"
OLD[f"gigezee-evidence/{SECRET}"] = JPEG
set_avatar("ops-uid", f"{SUPA}/storage/v1/object/public/gigezee-evidence/{SECRET}")
set_avatar("finance-uid", PUBLIC + f"..%2Fgigezee-evidence/{SECRET}")
set_avatar("viewer-uid", "https://lh3.googleusercontent.com/a/photo")

check("the copy says when something couldn't be moved", run_copy() == 1)
row = row_of(GOOD)
check("a stored file is copied to Google and its row follows",
      row.storage_backend == "GOOGLE" and row.bucket == EVIDENCE and GCS[(EVIDENCE, row.storage_path)][0] == JPEG)
check("a file that isn't the one uploaded, or is missing, stays put",
      {row_of(i).storage_backend for i in (CHANGED, LOST, PURGED)} == {"SUPABASE"})
check("a profile photo is copied and its link follows",
      avatar_of("cust2-uid") == prefix + "profiles/a%20b/me.png"
      and GCS[(PHOTOS, "profiles/a b/me.png")] == (PNG, "image/png"), avatar_of("cust2-uid"))
check("a page posing as a photo never reaches the public bucket",
      avatar_of("stranger-uid") == PUBLIC + "evil.png" and (PHOTOS, "evil.png") not in GCS)
check("a photo link that names private evidence never publishes it",
      not [key for key in GCS if key[0] == PHOTOS and SECRET in key[1]] and SUPA in avatar_of("ops-uid"))
check("a Google account photo is left alone", avatar_of("viewer-uid").startswith("https://lh3."))
check("Supabase keeps its copies", len(OLD) == 5)

# The run stopped after storing the file, before its row changed
with TestSession() as s:
    unfinished = s.get(ServiceEvidence, GOOD)
    unfinished.storage_backend, unfinished.bucket = "SUPABASE", "gigezee-evidence"
    s.query(ServiceEvidence).filter(ServiceEvidence.id.in_([CHANGED, LOST])).update({"purged_at": now})
    s.commit()
for uid in ("stranger-uid", "ops-uid", "finance-uid"):
    set_avatar(uid, None)
check("running it again finishes the job", run_copy() == 0 and row_of(GOOD).storage_backend == "GOOGLE")

# On Cloud Run a library crashed while Python was shutting down, after the
# check had passed, and the whole step counted as failed
CRASHES_ON_EXIT = """
import atexit, os, signal, sys
sys.path.insert(0, ".")
os.environ["DATABASE_URL"] = "postgresql://u:p@127.0.0.1:1/none"
atexit.register(lambda: os.kill(os.getpid(), signal.SIGSEGV))
from scripts.move_files import finish
def run():
    print("done")
    {end}
finish(run)
"""


def exit_of(end):
    done = subprocess.run([sys.executable, "-c", CRASHES_ON_EXIT.replace("{end}", end)], capture_output=True, text=True,
                          cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    return done.returncode, done.stdout.strip(), done.stderr


check("a crash while shutting down doesn't fail a step that worked", exit_of("return 0")[:2] == (0, "done"), exit_of("return 0"))
check("...and a step that failed still says so",
      [exit_of(end)[0] for end in ("return 1", "raise ValueError('bad')", "raise SystemExit('why')")] == [1, 1, 1]
      and "bad" in exit_of("raise ValueError('bad')")[2] and "why" in exit_of("raise SystemExit('why')")[2])

with TestSession() as s:
    kept = s.get(ServiceEvidence, GOOD)
    evidence_store.purge_file(s, kept)
    evidence_store.purge_file(s, kept)
    check("the retention purge deletes the Google file, and twice is fine", (EVIDENCE, kept.storage_path) not in GCS)

print(f"\n{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
