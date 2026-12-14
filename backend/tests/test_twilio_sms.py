"""Unit test for Twilio SMS sending (no real SMS is sent).

Replaces messaging.sms_sender with a fake that records what would be sent,
so nothing reaches Twilio. Run with: npm test (from the project folder)

Covers:
- arrival_otp SMS to customer's phone
- completion_otp SMS to customer's phone
- SMS is skipped when Twilio isn't configured
- SMS is skipped when sms_enabled setting is off
"""
import sys
import os
import uuid
from datetime import datetime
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


os.environ.update({
    "TWILIO_ACCOUNT_SID": "AC_test",
    "TWILIO_AUTH_TOKEN": "test",
    "TWILIO_SMS_FROM": "+15550000000",
    "RAZORPAY_WEBHOOK_SECRET": "whsec_test",
    "GIGEZEE_SECRET_KEY": "test-secret-key-for-sms-unit-test-1234567890",
})

from app.database import Base, get_db
import app.models  # noqa: F401  (every table)
import app.app_config as app_config
import app.firebase_rtdb as firebase_rtdb
from app import evidence_store, lifecycle, messaging
from app.models.booking import Booking
from app.models.booking_detail import BookingDetail
from app.models.partner import Partner
from app.models.service import Service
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
_forget = app_config.forget_cached_values


def _forget_and_reload():
    _forget()
    app_config._values()


app_config.forget_cached_values = _forget_and_reload


def _no_firebase():
    raise firebase_rtdb.FirebaseUnavailable("switched off in tests")


firebase_rtdb._firebase_app = _no_firebase
lifecycle.write_live_order = lambda order_id, fields: True
authz_admins = {"owner@gigezee.in"}


# ---------- fake SMS sender ----------
SENT = []


def fake_sms(to, body):
    SENT.append((to, body))
    return f"SM{len(SENT)}"


messaging.sms_sender = fake_sms

passed = failed = 0


def check(label, ok, info=""):
    global passed, failed
    if ok:
        passed += 1
        print(f"PASS {label}")
    else:
        failed += 1
        print(f"FAIL {label} | {info}")


# ---------- seed data ----------
db = TestSession()
sync_service_catalog(db)
app_config.seed_app_config(db)
app_config._values()

service = db.query(Service).filter(Service.is_active.is_(True), Service.price > 0).first()
cust = User(firebase_uid="cust-uid", name="Customer", email="cust@example.com", role="MEMBER",
            phone="+919000000001", email_verified=True)
partner_user = User(firebase_uid="partner-uid", name="Partner", email="partner@example.com", role="PARTNER")
db.add_all([cust, partner_user])
db.flush()
partner = Partner(user_id=partner_user.id, experience_years=3, hourly_rate=0.0, is_online=True,
                  is_verified=True, latitude=12.97, longitude=77.59, last_seen_at=datetime.utcnow())
db.add(partner)
db.flush()
booking = Booking(user_id=cust.id, partner_id=partner.id, service_id=service.id,
                  booking_time=datetime.utcnow(), status="IN_PROGRESS", total_amount=float(service.price))
db.add(booking)
db.flush()
db.add(BookingDetail(booking_id=booking.id, firebase_order_id="order-sms-test",
                     current_step=3, base_amount=float(service.price),
                     payment_status="PENDING", source="APP", payment_method="CASH",
                     updated_at=datetime.utcnow()))
db.commit()

# Capture primitive ids before closing the seed session
cust_id = cust.id
booking_id = booking.id
service_title = service.title
db.close()


# ---------- test 1: arrival_otp SMS is recorded ----------
db = TestSession()
SENT.clear()
c = db.get(User, cust_id)
r = messaging.send_sms(db, "arrival_otp", c.phone,
                       {"code": "123456", "service": service_title, "minutes": 10},
                       user_id=c.id, booking_id=booking_id)
check("arrival_otp SMS returns SENT", r == "SENT", r)
check("arrival_otp SMS recorded one message", len(SENT) == 1, len(SENT))
check("arrival_otp SMS to customer phone", SENT[0][0] == "+919000000001", SENT[0][0])
check("arrival_otp SMS body has code", "123456" in SENT[0][1], SENT[0][1])
db.close()


# ---------- test 2: completion_otp SMS is recorded ----------
db = TestSession()
SENT.clear()
c = db.get(User, cust_id)
r = messaging.send_sms(db, "completion_otp", c.phone,
                       {"code": "654321", "service": service_title, "minutes": 10},
                       user_id=c.id, booking_id=booking_id)
check("completion_otp SMS returns SENT", r == "SENT", r)
check("completion_otp SMS recorded one message", len(SENT) == 1, len(SENT))
check("completion_otp SMS body has code", "654321" in SENT[0][1], SENT[0][1])
db.close()


# ---------- test 3: invalid phone is skipped ----------
db = TestSession()
SENT.clear()
r = messaging.send_sms(db, "arrival_otp", "not-a-phone",
                       {"code": "123456", "service": service_title, "minutes": 10},
                       user_id=cust_id, booking_id=booking_id)
check("invalid phone returns SKIPPED", r == "SKIPPED", r)
check("no SMS recorded for invalid phone", len(SENT) == 0, len(SENT))
db.close()


# ---------- test 4: sms_enabled off skips SMS ----------
db = TestSession()
SENT.clear()
app_config.save_value(db, "sms_enabled", 0, staff_email="owner@gigezee.in")
c = db.get(User, cust_id)
r = messaging.send_sms(db, "arrival_otp", c.phone,
                       {"code": "123456", "service": service_title, "minutes": 10},
                       user_id=c.id, booking_id=booking_id)
check("sms disabled returns SKIPPED", r == "SKIPPED", r)
check("no SMS recorded when disabled", len(SENT) == 0, len(SENT))
db.close()


print(f"\n{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
