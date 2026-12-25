"""Security and integrity regression tests from the QA pass (reports/).

Each block names the bug it guards (BUG-xx in reports/BUG_REPORT.md), so a
failure here points at the report entry that explains it.

  1. Route-wide sweeps: every route without a sign-in, every admin route as
     a customer, every admin change as a read-only Viewer, every customer
     and partner route as an unrelated customer and partner.
  2. Booking sync: only the booking's own customer and partner may change
     it, the bill can't be lowered or set below the catalog price, extra
     parts follow who-may-do-what, and reviews come from the customer once.
  3. Photos, profiles, partner phone numbers, sign-up roles.
  4. Rate limits can't be dodged with made-up tokens.

Throwaway in-memory SQLite; Razorpay and Firebase are fakes. Nothing leaves
this process. Run with: npm test (from the project folder)
"""
import io
import os
import sys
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


os.environ.update({"RAZORPAY_WEBHOOK_SECRET": "whsec_test", "GIGEZEE_SECRET_KEY": "test-secret-key"})

from fastapi import FastAPI
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from app.auth import current_firebase_claims, current_firebase_uid
from app.database import Base, get_db
import app.models  # noqa: F401
import app.app_config as app_config
import app.authz as authz
import app.firebase_rtdb as firebase_rtdb
from app import admin_sessions, evidence_store, lifecycle, messaging
from app.models.booking import Booking
from app.models.booking_detail import BookingDetail, BookingExtraCharge
from app.models.partner import Partner
from app.models.partner_service import PartnerService
from app.models.photo import Photo
from app.models.review import Review
from app.models.service import Service
from app.models.staff import StaffMember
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

# Settings come from this database, loaded once and kept warm (one shared
# in-memory connection: see the note in test_marketplace.py)
app_config.SessionLocal = TestSession
import app.security_events as _security_events
_security_events.SessionLocal = TestSession
_security_events.WRITE_IN_BACKGROUND = False
app_config.CACHE_SECONDS = 10 ** 9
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
    admin_job_requests, admin_jobs, admin_money, admin_ops, admin_people, app_config as config_r, booking, booking_sync,
    client_errors, diagnosis, emergency, escalations, ivr, job_requests, jobs, me, partner, partner_service,
    payment, payouts, photo, review, service, speech, user,
)

RAZORPAY_ORDERS = []


def fake_razorpay(method, path, payload=None, **kwargs):
    if method == "POST" and path == "/orders":
        RAZORPAY_ORDERS.append(payload)
        return {"id": f"order_S{len(RAZORPAY_ORDERS)}", "amount": payload["amount"], "currency": "INR"}
    raise AssertionError(f"unexpected Razorpay call {method} {path}")


payment.razorpay_request = fake_razorpay
admin_finance.razorpay_request = fake_razorpay
payment.RAZORPAY_KEY_SECRET = "test_secret"
payment.RAZORPAY_KEY_ID = "rzp_test_x"

ROUTERS = (user, partner, service, partner_service, booking, review, emergency, booking_sync, payment,
           payouts, escalations, ivr, photo, diagnosis, me, config_r, client_errors, speech, jobs,
           admin_core, admin_people, admin_ops, admin_money, admin_insight, admin_jobs, admin_evidence,
           admin_finance, admin_disputes, admin_dashboard, admin_job_requests, job_requests)

api = FastAPI()
for module in ROUTERS:
    api.include_router(module.router)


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


def signed_out():
    api.dependency_overrides.pop(current_firebase_claims, None)
    api.dependency_overrides.pop(current_firebase_uid, None)


# ---------------------------------------------------------------- data
db = TestSession()
sync_service_catalog(db)
app_config.seed_app_config(db)
app_config._values()

plumbing = db.query(Service).filter(Service.is_active.is_(True), Service.price > 100).order_by(Service.price).first()
PRICE = float(plumbing.price)
TRUST_FEE = app_config.setting("trust_fee")
FULL = PRICE + TRUST_FEE


def make_user(uid, name, role="MEMBER", email=None, verified=True):
    u = User(firebase_uid=uid, name=name, email=email or f"{uid}@example.com", role=role,
             phone=f"+9190000{abs(hash(uid)) % 100000:05d}", email_verified=verified)
    db.add(u)
    db.flush()
    return u


def make_partner(uid, name, online=True):
    u = make_user(uid, name, role="PARTNER")
    p = Partner(user_id=u.id, experience_years=3, hourly_rate=0.0, is_online=online, is_verified=True,
                latitude=12.97, longitude=77.59, last_seen_at=datetime.utcnow())
    db.add(p)
    db.flush()
    db.add(PartnerService(partner_id=p.id, service_id=plumbing.id, is_active=True, experience_years=3))
    return u, p


cust_a = make_user("cust-a", "Customer A")
cust_b = make_user("cust-b", "Customer B")
p_user_a, partner_a = make_partner("partner-a", "Partner A")
p_user_b, partner_b = make_partner("partner-b", "Partner B")
p_user_off, partner_off = make_partner("partner-off", "Offline Partner", online=False)
viewer = make_user("viewer", "Viewer Staff", email="viewer@gigezee.in")
db.add(StaffMember(email="viewer@gigezee.in", role="VIEWER", active=True, added_by="owner@gigezee.in"))
db.commit()

IDS = {k: str(v) for k, v in {
    "cust_a": cust_a.id, "cust_b": cust_b.id, "partner_a": partner_a.id, "partner_b": partner_b.id,
    "p_user_a": p_user_a.id, "partner_off": partner_off.id, "service": plumbing.id,
}.items()}


def sync_payload(order_id, customer_id, partner_id, total=FULL, **extra):
    body = {
        "firebase_order_id": order_id, "customer_id": customer_id, "partner_id": partner_id,
        "service_id": IDS["service"], "booking_status": "PENDING", "current_step": 1,
        "address": "1 Test Street", "latitude": 12.97, "longitude": 77.59,
        "total_amount": total, "gst_percent": 0, "cgst": 0, "sgst": 0, "payment_status": "PENDING",
        "extra_charges": [],
    }
    body.update(extra)
    return body


def sync(uid, payload):
    as_user(uid)
    return client.post("/bookings/sync", json=payload)


def booking_of(order_id):
    s = TestSession()
    try:
        detail = s.query(BookingDetail).filter(BookingDetail.firebase_order_id == order_id).first()
        booking = s.get(Booking, detail.booking_id) if detail else None
        charges = {
            c.firebase_charge_id: (c.status, c.amount)
            for c in s.query(BookingExtraCharge).filter(BookingExtraCharge.booking_id == detail.booking_id)
        } if detail else {}
        reviews = s.query(Review).filter(Review.booking_id == detail.booking_id).count() if detail else 0
        return booking, detail, charges, reviews
    finally:
        s.close()


# =============================================================== 2. SYNC
print("\n--- booking sync: who may change a booking (BUG-01) ---")
r = sync("cust-a", sync_payload("ord-A1", IDS["cust_a"], IDS["partner_a"]))
check("customer A records their booking", r.status_code == 200, r.text)
booking_a1, _, _, _ = booking_of("ord-A1")
ORIGINAL_ADDRESS = booking_a1.address if booking_a1 else None

# Customer B knows A's order id and names themselves as the customer
r = sync("cust-b", sync_payload("ord-A1", IDS["cust_b"], IDS["partner_a"], booking_status="CANCELLED",
                                address="Attacker Road"))
after, _, _, _ = booking_of("ord-A1")
check("customer B can't rewrite A's booking by naming themselves", r.status_code == 403, f"{r.status_code} {r.text}")
check("A's booking keeps its status and address",
      after.status == "PENDING" and after.address == ORIGINAL_ADDRESS, f"{after.status} {after.address}")

r = sync("partner-b", sync_payload("ord-A1", IDS["cust_a"], IDS["partner_b"], booking_status="DECLINED"))
check("partner B can't rewrite a booking that isn't theirs", r.status_code == 403, f"{r.status_code} {r.text}")

r = sync("partner-a", sync_payload("ord-A1", IDS["cust_a"], IDS["partner_a"], booking_status="ACCEPTED", current_step=2))
check("the booking's own partner can update it", r.status_code == 200 and booking_of("ord-A1")[0].status == "ACCEPTED", r.text)

print("\n--- booking sync: the bill (BUG-02) ---")
r = sync("cust-a", sync_payload("ord-CHEAP", IDS["cust_a"], IDS["partner_a"], total=1.0))
check("a new booking priced below the catalog is refused", r.status_code == 409, f"{r.status_code} {r.text}")
check("...and isn't recorded", booking_of("ord-CHEAP")[0] is None)

r = sync("cust-a", sync_payload("ord-A1", IDS["cust_a"], IDS["partner_a"], total=1.0, booking_status="ACCEPTED", current_step=2))
check("the customer can't lower the bill of a recorded booking",
      booking_of("ord-A1")[0].total_amount == FULL, f"{r.status_code} total={booking_of('ord-A1')[0].total_amount}")

# Extra parts: the partner adds, the customer answers, answers are final
charge = {"firebase_charge_id": "c1", "item": "Valve", "amount": 500, "status": "PENDING"}
sync("partner-a", sync_payload("ord-A1", IDS["cust_a"], IDS["partner_a"], booking_status="ACCEPTED",
                               current_step=3, extra_charges=[charge]))
_, _, charges, _ = booking_of("ord-A1")
check("the partner adds an extra part", charges.get("c1") == ("PENDING", 500), charges)

sync("partner-a", sync_payload("ord-A1", IDS["cust_a"], IDS["partner_a"], booking_status="ACCEPTED", current_step=3,
                               total=FULL + 500, extra_charges=[{**charge, "status": "APPROVED"}]))
check("the partner can't approve their own extra part", booking_of("ord-A1")[2].get("c1") == ("PENDING", 500),
      booking_of("ord-A1")[2])

sync("cust-a", sync_payload("ord-A1", IDS["cust_a"], IDS["partner_a"], booking_status="ACCEPTED", current_step=3,
                            total=FULL + 5, extra_charges=[{**charge, "amount": 5, "status": "APPROVED"}]))
booking_now, _, charges, _ = booking_of("ord-A1")
check("the customer approves the part at the partner's price, not their own", charges.get("c1") == ("APPROVED", 500), charges)
check("the bill is the booked price plus the approved part", booking_now.total_amount == FULL + 500, booking_now.total_amount)

sync("cust-a", sync_payload("ord-A1", IDS["cust_a"], IDS["partner_a"], booking_status="ACCEPTED", current_step=3,
                            total=FULL, extra_charges=[{**charge, "status": "DECLINED"},
                                                       {"firebase_charge_id": "c-fake", "item": "x", "amount": 1,
                                                        "status": "APPROVED"}]))
booking_now, _, charges, _ = booking_of("ord-A1")
check("an approved part stays approved", charges.get("c1") == ("APPROVED", 500), charges)
check("the customer can't add extra parts", "c-fake" not in charges, charges)
check("the bill still includes the approved part", booking_now.total_amount == FULL + 500, booking_now.total_amount)

# The app's GST arithmetic still holds for a taxed booking
app_config.save_value(db, "gstin", "29ABCDE1234F1Z5", "test")
app_config.save_value(db, "gst_percent", 18, "test")
taxable = FULL
half = int(taxable * 100 * 18 / 200 + 0.5) / 100
r = sync("cust-a", sync_payload("ord-GST", IDS["cust_a"], IDS["partner_a"], total=round(taxable + 2 * half, 2),
                                gst_percent=18, cgst=half, sgst=half))
check("a taxed booking at the catalog price is recorded", r.status_code == 200, r.text)
part = {"firebase_charge_id": "g1", "item": "Pipe", "amount": 100, "status": "PENDING"}
sync("partner-a", sync_payload("ord-GST", IDS["cust_a"], IDS["partner_a"], total=round(taxable + 2 * half, 2),
                               gst_percent=18, cgst=half, sgst=half, booking_status="ACCEPTED", current_step=3,
                               extra_charges=[part]))
half2 = int((taxable + 100) * 100 * 18 / 200 + 0.5) / 100
r = sync("cust-a", sync_payload("ord-GST", IDS["cust_a"], IDS["partner_a"], total=round(taxable + 100 + 2 * half2, 2),
                                gst_percent=18, cgst=half2, sgst=half2, booking_status="ACCEPTED", current_step=3,
                                extra_charges=[{**part, "status": "APPROVED"}]))
gst_booking, gst_detail, _, _ = booking_of("ord-GST")
check("an approved part is taxed at the booking's rate, as the app works it out",
      r.status_code == 200 and abs(gst_booking.total_amount - round(taxable + 100 + 2 * half2, 2)) < 0.005
      and abs((gst_detail.cgst_amount or 0) - half2) < 0.005,
      f"{r.status_code} {gst_booking.total_amount} {gst_detail.cgst_amount}")
app_config.save_value(db, "gstin", "", "test")
app_config.save_value(db, "gst_percent", 0, "test")

print("\n--- payment uses the server's bill (BUG-02) ---")
sync("cust-a", sync_payload("ord-A1", IDS["cust_a"], IDS["partner_a"], booking_status="COMPLETED", current_step=5,
                            total=FULL + 500, extra_charges=[{**charge, "status": "APPROVED"}]))
as_user("cust-a")
r = client.post("/payments/create-order", json={"firebase_order_id": "ord-A1", "amount": 1.0})
check("an order for less than the bill is refused", r.status_code == 409, f"{r.status_code} {r.text}")
r = client.post("/payments/create-order", json={"firebase_order_id": "ord-A1", "amount": FULL + 500})
check("an order for the full bill is opened", r.status_code == 200 and RAZORPAY_ORDERS[-1]["amount"] == int((FULL + 500) * 100),
      f"{r.status_code} {r.text}")

print("\n--- reviews (BUG-03) ---")
r = sync("partner-a", sync_payload("ord-A1", IDS["cust_a"], IDS["partner_a"], booking_status="COMPLETED", current_step=5,
                                   total=FULL + 500, extra_charges=[{**charge, "status": "APPROVED"}], rating=5,
                                   feedback="best partner"))
check("a partner can't rate their own job through sync", booking_of("ord-A1")[3] == 0, booking_of("ord-A1")[3])
r = sync("cust-a", sync_payload("ord-A1", IDS["cust_a"], IDS["partner_a"], booking_status="COMPLETED", current_step=5,
                                total=FULL + 500, extra_charges=[{**charge, "status": "APPROVED"}], rating=4))
check("the customer's rating is recorded once", booking_of("ord-A1")[3] == 1, booking_of("ord-A1")[3])
sync("cust-a", sync_payload("ord-A1", IDS["cust_a"], IDS["partner_a"], booking_status="COMPLETED", current_step=5,
                            total=FULL + 500, extra_charges=[{**charge, "status": "APPROVED"}], rating=4))
as_user("cust-a")
r = client.post("/reviews/", json={"booking_id": str(booking_a1.id), "user_id": IDS["cust_a"],
                                   "partner_id": IDS["partner_a"], "rating": 5, "feedback": "again"})
check("a second review of the same job is refused", r.status_code == 400 and booking_of("ord-A1")[3] == 1,
      f"{r.status_code} reviews={booking_of('ord-A1')[3]}")

# =============================================================== 3. OTHER
print("\n--- job photos (BUG-05) ---")
as_user("cust-b")
r = client.post("/photos", data={"order_id": "ord-A1", "label": "repair"},
                files={"file": ("x.jpg", io.BytesIO(b"\xff\xd8\xff\xe0" + b"\0" * 100), "image/jpeg")})
check("a stranger can't attach a photo to someone else's job", r.status_code == 403, f"{r.status_code} {r.text}")
as_user("partner-a")
r = client.post("/photos", data={"order_id": "ord-A1", "label": "repair"},
                files={"file": ("x.jpg", io.BytesIO(b"\xff\xd8\xff\xe0" + b"\0" * 100), "image/jpeg")})
check("the job's partner can attach a photo", r.status_code == 200, f"{r.status_code} {r.text}")
as_user("partner-a")
r = client.post("/photos", data={"order_id": "ord-A1", "label": "repair"},
                files={"file": ("x.jpg", io.BytesIO(b"<html><script>alert(1)</script>"), "image/jpeg")})
check("a file that isn't really a photo is refused", r.status_code == 400, f"{r.status_code} {r.text}")

print("\n--- profiles and sign-up (BUG-06, BUG-07) ---")
as_user("viewer", "viewer@gigezee.in")
r = client.patch(f"/users/{IDS['cust_a']}", json={"name": "Changed by viewer"})
check("read-only staff can't edit a customer's profile", r.status_code == 403, f"{r.status_code} {r.text}")
as_user("cust-b")
r = client.patch(f"/users/{IDS['cust_a']}", json={"name": "x"})
check("a customer can't edit another customer's profile", r.status_code == 403, r.status_code)
as_user("cust-a")
r = client.patch(f"/users/{IDS['cust_a']}", json={"name": "Customer A"})
check("a customer edits their own profile", r.status_code == 200, r.text)

r = client.patch(f"/users/{IDS['cust_a']}", json={"phone": "+91 98765 43210"})
check("a phone number is saved as its ten digits",
      r.status_code == 200 and r.json()["phone"] == "9876543210", r.text)
for bad in ("", "  ", "12345", "1234567890"):
    r = client.patch(f"/users/{IDS['cust_a']}", json={"phone": bad})
    check(f"a phone number can't be removed or made unusable ({bad!r})", r.status_code == 422, f"{r.status_code} {r.text}")
r = client.patch(f"/users/{IDS['cust_a']}", json={"name": "Customer A"})
check("...and other edits leave it alone", r.json()["phone"] == "9876543210", r.text)

as_user("new-uid", "new@example.com")
r = client.post("/users/sync", json={"firebase_uid": "new-uid", "name": "New", "email": "new@example.com", "role": "ADMIN"})
check("sign-up can't choose a role other than member or partner", r.status_code == 422, f"{r.status_code} {r.text}")
r = client.post("/users/sync", json={"firebase_uid": "new-uid", "name": "N" * 500, "email": "new@example.com"})
check("an over-long name is cut to 100 characters, not stored whole",
      r.status_code == 200 and len(r.json()["name"]) == 100, f"{r.status_code} {r.text[:120]}")
r = client.post("/users/sync", json={"firebase_uid": "new-uid", "name": "New Member", "email": "new@example.com", "role": "member"})
check("a new member signs up", r.status_code == 200 and r.json()["role"] == "MEMBER", r.text)

print("\n--- partner phone numbers (BUG-08) ---")
as_user("cust-b")
r = client.get(f"/partners/{IDS['partner_off']}/contact")
check("a stranger can't read an offline partner's phone number", r.status_code in (403, 404), f"{r.status_code} {r.text}")
r = client.get(f"/partners/{IDS['partner_b']}/contact")
check("a stranger can't read an online partner's phone number either", r.status_code == 403, f"{r.status_code} {r.text}")
CONTACT = f"/partners/{IDS['partner_b']}/contact"
for claimed in ("PENDING", "ACCEPTED", "COMPLETED", "CANCELLED"):
    sync("cust-b", sync_payload("ord-phone", IDS["cust_b"], IDS["partner_b"], booking_status=claimed, current_step=3))
    r = client.get(CONTACT)
    check(f"a booking the customer says is {claimed} doesn't reveal it", r.status_code == 403, f"{r.status_code} {r.text}")
r = sync("cust-b", sync_payload("ord-phone2", IDS["cust_b"], IDS["partner_b"]))
sync("partner-b", sync_payload("ord-phone2", IDS["cust_b"], IDS["partner_b"], booking_status="ACCEPTED", current_step=3))
as_user("cust-b")
r = client.get(CONTACT)
check("once the partner accepts, the customer gets their number", r.status_code == 200 and r.json().get("phone"), f"{r.status_code} {r.text}")
sync("cust-a", sync_payload("ord-A9", IDS["cust_a"], IDS["partner_a"]))
sync("partner-a", sync_payload("ord-A9", IDS["cust_a"], IDS["partner_a"], booking_status="ACCEPTED", current_step=3))
as_user("cust-a")
db.query(Partner).filter(Partner.id == partner_a.id).update({"is_online": False})
db.commit()
r = client.get(f"/partners/{IDS['partner_a']}/contact")
check("a customer with an accepted job keeps their partner's number", r.status_code == 200, f"{r.status_code} {r.text}")
as_user("partner-b")
r = client.get(f"/partners/{IDS['partner_a']}/contact")
check("another partner can't read a partner's phone number", r.status_code in (403, 404), f"{r.status_code} {r.text}")
db.query(Partner).filter(Partner.id == partner_a.id).update({"is_online": True})
db.commit()

print("\n--- care hours are fixed with the price ---")
care = db.query(Service).filter(Service.is_active.is_(True), Service.tag.ilike("care")).first()
db.add(PartnerService(partner_id=partner_b.id, service_id=care.id, is_active=True, experience_years=3))
db.commit()
LIVE_WRITES = []
_write_live = lifecycle.write_live_order
lifecycle.write_live_order = lambda order_id, fields: LIVE_WRITES.append((order_id, fields)) or True
hourly = float(care.price) * 60 / (care.duration_minutes or 60)


def care_payload(order_id, minutes, **extra):
    return sync_payload(order_id, IDS["cust_b"], IDS["partner_b"], total=round(hourly * 2) + TRUST_FEE,
                        service_id=str(care.id), duration_minutes=minutes, **extra)


r = sync("cust-b", care_payload("ord-care0", 480))
check("eight hours at the price of two are refused", r.status_code == 409, f"{r.status_code} {r.text}")
r = sync("cust-b", care_payload("ord-care", 120))
check("two hours at the price of two are booked", r.status_code == 200, f"{r.status_code} {r.text}")
check("...with nothing to correct on the live order", LIVE_WRITES == [], LIVE_WRITES)
for uid, extra in (("cust-b", {}), ("partner-b", {"booking_status": "ACCEPTED", "current_step": 3})):
    LIVE_WRITES.clear()
    r = sync(uid, care_payload("ord-care", 480, **extra))
    check(f"raising the hours later changes nothing ({uid})",
          r.status_code == 200 and booking_of("ord-care")[1].duration_minutes == 120, f"{r.status_code} {r.text}")
    check("...and the live order gets the booked hours back",
          LIVE_WRITES == [("ord-care", {"durationMinutes": 120})], LIVE_WRITES)
sync("cust-b", sync_payload("ord-care2", IDS["cust_b"], IDS["partner_b"], service_id=str(care.id),
                            total=float(care.price) + TRUST_FEE))
sync("cust-b", sync_payload("ord-care2", IDS["cust_b"], IDS["partner_b"], service_id=str(care.id),
                            total=float(care.price) + TRUST_FEE, duration_minutes=720))
check("hours can't be added to a booking made without them",
      booking_of("ord-care2")[1] is not None and booking_of("ord-care2")[1].duration_minutes is None)
lifecycle.write_live_order = _write_live

# =============================================================== 1. SWEEPS
PUBLIC = {
    ("GET", "/config"), ("GET", "/content"), ("GET", "/services/"), ("GET", "/services/{service_id}"),
    ("GET", "/diagnosis/available"), ("GET", "/speech/available"), ("GET", "/complaint-categories"),
    ("POST", "/client-errors"), ("POST", "/payments/webhook"), ("POST", "/ivr/twilio"),
    # Capability links: unguessable ids, or a signature checked inside
    ("GET", "/photos/{photo_id}"), ("GET", "/diagnosis/{diagnosis_id}/photo"), ("GET", "/evidence/{evidence_id}/file"),
}

ROUTES = [(m, r.path, r) for module in ROUTERS for r in module.router.routes if isinstance(r, APIRoute)
          for m in sorted(r.methods)]


def fill(path, values):
    out = path
    for name, value in values.items():
        out = out.replace("{" + name + "}", value)
    return out


print("\n--- sweep: nothing without a sign-in ---")
signed_out()
DUMMY = {name: str(uuid.uuid4()) for name in (
    "identifier", "partner_id", "user_id", "booking_id", "customer_identifier", "partner_identifier",
    "complaint_id", "diagnosis_id", "photo_id", "evidence_id", "request_id", "service_id", "partner_service_id",
    "withdrawal_id", "refund_id", "staff_email", "escalation_id", "session_id", "notification_id", "table", "key",
    "payment_id", "dispute_id", "report_id", "id", "email", "account_id", "uid")}
DUMMY.update({"order_id": "ord-A1", "firebase_uid": "cust-a", "kind": "AADHAAR"})
leaks = []
for method, path, _ in ROUTES:
    if (method, path) in PUBLIC:
        continue
    url = fill(path, DUMMY)
    if "{" in url:
        url = __import__("re").sub(r"\{[^}]+\}", str(uuid.uuid4()), url)
    r = client.request(method, url, json={})
    if r.status_code < 300:
        leaks.append(f"{method} {path} -> {r.status_code}")
check(f"all {sum(1 for m, p, _ in ROUTES if (m, p) not in PUBLIC)} private routes refuse a caller with no sign-in",
      not leaks, leaks)

print("\n--- sweep: the admin API refuses customers and partners ---")
for uid in ("cust-a", "partner-a"):
    as_user(uid)
    leaks = []
    for method, path, _ in ROUTES:
        if not path.startswith("/admin") or path in ("/admin/session", "/admin/session/end", "/admin/me"):
            continue
        url = __import__("re").sub(r"\{[^}]+\}", str(uuid.uuid4()), path)
        r = client.request(method, url, json={})
        if r.status_code < 300:
            leaks.append(f"{method} {path} -> {r.status_code}")
    check(f"{uid}: every admin endpoint refuses (no data, no changes)", not leaks, leaks)

print("\n--- sweep: a Viewer can look but not change ---")
as_user("viewer", "viewer@gigezee.in")
r = client.post("/admin/session")
check("viewer opens a portal session", r.status_code == 200, r.text)
VIEW_HDR = {"X-Admin-Session": r.json().get("session_token", "")}
changes = []
for method, path, _ in ROUTES:
    if method == "GET" or not path.startswith(("/admin", "/payouts/admin", "/services/", "/emergency/", "/ivr/simulate")):
        continue
    # Self-service on the caller's own account: signing out, and setting up
    # their own two-step verification
    if path in ("/admin/session", "/admin/session/end") or path.startswith("/admin/mfa/"):
        continue
    url = __import__("re").sub(r"\{[^}]+\}", str(uuid.uuid4()), path)
    r = client.request(method, url, json={}, headers=VIEW_HDR)
    if r.status_code < 300 or r.status_code in (404, 409, 400):
        # 404/409/400 mean the permission check let it through to the data
        changes.append(f"{method} {path} -> {r.status_code}")
check("every staff change refuses a read-only Viewer before touching data", not changes, changes)
r = client.get("/admin/overview", headers=VIEW_HDR)
check("...while the Viewer can still read the dashboard", r.status_code == 200, f"{r.status_code} {r.text[:200]}")

print("\n--- sweep: customer and partner routes refuse an unrelated account ---")
# A's records: a photo on A's job and the AI diagnosis A attached to it
from app.models.diagnosis import Diagnosis
db.add(Diagnosis(created_by="cust-a", photo=b"\xff\xd8\xff\xe0" + b"\0" * 50, photo_type="image/jpeg",
                 photo_size_bytes=54, language="en", result={"summary": "leak"}, firebase_order_id="ord-A1"))
db.commit()
as_user("cust-a")
r = client.get("/diagnosis/for-order/ord-A1")
check("the customer sees the diagnosis on their own job", r.status_code == 200 and r.json(), f"{r.status_code} {r.text[:200]}")
as_user("partner-a")
r = client.get("/diagnosis/for-order/ord-A1")
check("the job's partner sees it too", r.status_code == 200 and r.json(), f"{r.status_code} {r.text[:200]}")
photo_id = TestSession().query(Photo).first().id
A_VALUES = {
    "identifier": IDS["partner_a"], "partner_id": IDS["partner_a"], "user_id": IDS["cust_a"],
    "booking_id": str(booking_a1.id), "order_id": "ord-A1", "customer_identifier": IDS["cust_a"],
    "partner_identifier": IDS["partner_a"], "firebase_uid": "cust-a", "kind": "AADHAAR",
    "photo_id": str(photo_id), "service_id": IDS["service"],
}
# Deliberately shared with any signed-in user (customers browse partners)
SHARED = {
    ("GET", "/partners/{partner_id}"), ("GET", "/reviews/partner/{partner_id}"),
    ("GET", "/partners/{identifier}/busy-slots"), ("GET", "/partner-services/partner/{partner_id}"),
    ("GET", "/services/{service_id}/partners"), ("GET", "/partners/{identifier}/reliability"),
    ("GET", "/partners/{identifier}/contact"),  # covered above with its own rule
}
for uid, label in (("cust-b", "customer B"), ("partner-b", "partner B")):
    as_user(uid)
    leaks = []
    for method, path, _ in ROUTES:
        if path.startswith(("/admin", "/payouts/admin")) or (method, path) in PUBLIC or (method, path) in SHARED:
            continue
        if "{" not in path:
            continue
        url = fill(path, A_VALUES)
        if "{" in url:
            continue
        r = client.request(method, url, json={})
        if r.status_code < 300:
            leaks.append(f"{method} {path} -> {r.status_code}")
    check(f"{label}: no route returns or changes A's records", not leaks, leaks)

# =============================================================== COMPLAINT PHOTOS
print("\n--- complaint photos from the customer's bill (pending item) ---")
as_user("cust-a")
bills = client.get(f"/bookings/billing/{IDS['cust_a']}").json()
bill = next((b for b in bills if str(b["booking_id"]) == str(booking_a1.id)), None)
check("the customer's bill carries its order id for attachments",
      bill is not None and bill.get("firebase_order_id") == "ord-A1", bill)
r = client.post("/complaints", json={"booking_id": str(booking_a1.id), "reason": "POOR_WORK", "description": "Still leaking"})
check("the customer reports a problem", r.status_code == 200, f"{r.status_code} {r.text}")
r = client.post("/jobs/ord-A1/evidence", data={"stage": "COMPLAINT", "category": "COMPLAINT"},
                files={"file": ("leak.jpg", io.BytesIO(b"\xff\xd8\xff\xe0" + b"\0" * 300), "image/jpeg")})
check("...and attaches a photo to the complaint", r.status_code == 200 and r.json()["evidence"]["stage"] == "COMPLAINT",
      f"{r.status_code} {r.text[:300]}")
as_user("cust-b")
r = client.post("/jobs/ord-A1/evidence", data={"stage": "COMPLAINT", "category": "COMPLAINT"},
                files={"file": ("x.jpg", io.BytesIO(b"\xff\xd8\xff\xe0" + b"\0" * 300), "image/jpeg")})
check("another customer can't add to it", r.status_code == 403, r.status_code)

# =============================================================== FIREBASE
print("\n--- partner ownership for the Firebase rules (BUG-04) ---")
FAKE_RTDB = {}


class FakeRef:
    def __init__(self, path):
        self.path = path

    def get(self):
        return FAKE_RTDB.get(self.path)

    def set(self, value):
        FAKE_RTDB[self.path] = value

    def delete(self):
        FAKE_RTDB.pop(self.path, None)


firebase_rtdb.rtdb = lambda path: FakeRef(path)
as_user("partner-off", "partner-off@example.com")
r = client.post("/users/sync", json={"firebase_uid": "partner-off", "name": "Offline Partner",
                                     "email": "partner-off@example.com", "role": "PARTNER"})
key = f"partnerOwners/{IDS['partner_off']}"
check("a partner's sign-in records which Firebase account owns their partner id",
      r.status_code == 200 and FAKE_RTDB.get(key) == "partner-off", f"{r.status_code} {FAKE_RTDB}")
with TestSession() as s:
    s.query(User).filter(User.firebase_uid == "partner-off").one().phone = None
    s.commit()
r = client.patch(f"/partners/{IDS['partner_off']}/online", json={"is_online": True})
check("a partner without a phone number can't go online", r.status_code == 409, f"{r.status_code} {r.text}")
r = client.post("/users/sync", json={"firebase_uid": "partner-off", "name": "Offline Partner", "phone": "98765 43219",
                                     "email": "partner-off@example.com", "role": "PARTNER"})
r = client.patch(f"/partners/{IDS['partner_off']}/online", json={"is_online": True})
check("...and can once it is added", r.status_code == 200, f"{r.status_code} {r.text}")
r = client.delete("/users/me")
check("deleting the account removes that link", r.status_code == 200 and key not in FAKE_RTDB, f"{r.status_code} {r.text}")

# =============================================================== 4. RATE
print("\n--- rate limits (BUG-09) ---")
from app import rate_limit

limited = FastAPI()
limited.add_middleware(rate_limit.RateLimitMiddleware)


@limited.post("/client-errors")
def _errors():
    return {"ok": True}


lc = TestClient(limited)
count = rate_limit.AUTH_LIMIT[0]
codes = [lc.post("/client-errors", headers={"Authorization": f"Bearer fake-{i:030d}"}).status_code
         for i in range(count + 3)]
check("made-up tokens don't buy a fresh allowance on a public endpoint", 429 in codes, codes)
# Behind Render's proxy the caller's own X-Forwarded-For arrives first and
# the address the proxy saw is appended last
codes = [lc.post("/client-errors", headers={"X-Forwarded-For": f"10.0.0.{i}, 203.0.113.9"}).status_code
         for i in range(count + 3)]
check("a made-up X-Forwarded-For doesn't buy a fresh allowance either", 429 in codes, codes)

print(f"\n{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
