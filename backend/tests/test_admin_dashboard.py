"""Tests for the admin dashboard API (app/routers/admin_*.py), the staff
roles and audit trail, and the sign-in records.

Throwaway in-memory SQLite; never connects to Supabase or Firebase (the
Firebase service account is switched off for the whole run).
Run with: npm test (from the project folder)
"""
import io
import json
import sys
import uuid
import zipfile
from datetime import datetime, timedelta
from pathlib import Path
from xml.etree import ElementTree

# Lets "import app..." work wherever the script is started from
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import create_engine, event
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool


@compiles(JSONB, "sqlite")
def _jsonb(type_, compiler, **kw):
    return "JSON"


from app.auth import current_firebase_claims, current_firebase_uid
from app.database import Base, get_db
import app.models.user, app.models.partner, app.models.service  # noqa
import app.models.booking, app.models.booking_detail, app.models.partner_service  # noqa
import app.models.app_config, app.models.review, app.models.payout  # noqa
import app.models.escalation, app.models.photo, app.models.partner_document  # noqa
import app.models.notification, app.models.emergency, app.models.diagnosis  # noqa
import app.models.client_error, app.models.staff  # noqa
import app.app_config as app_config
import app.admin_sessions
# Written before admin portal sessions; tests/test_marketplace.py covers them
app.admin_sessions.REQUIRED = False
import app.authz as authz
import app.firebase_rtdb as firebase_rtdb
from app.models.booking import Booking
from app.models.booking_detail import BookingDetail, BookingExtraCharge, BookingRecipient
from app.models.client_error import ClientError
from app.models.diagnosis import Diagnosis
from app.models.emergency import EmergencyRequest
from app.models.escalation import Complaint, PartnerEscalation
from app.models.notification import Notification
from app.models.partner import Partner
from app.models.partner_document import PartnerDocument
from app.models.partner_service import PartnerService
from app.models.payout import BookingPayout, PartnerWithdrawal
from app.models.photo import Photo
from app.models.review import Review
from app.models.service import Service
from app.models.staff import AdminAuditLog, StaffMember, UserSignIn
from app.models.user import User
from app.service_catalog import sync_service_catalog

engine = create_engine("sqlite://", poolclass=StaticPool,
                       connect_args={"check_same_thread": False})


# Stand-ins for the Postgres-only functions the Partner model uses
@event.listens_for(engine, "connect")
def _pg_funcs(conn, _):
    conn.create_function("greatest", -1, lambda *a: max(x for x in a if x is not None))
    conn.create_function("timezone", 2, lambda tz, ts: ts)
    conn.create_function("make_interval", -1, lambda *a: 0)


Base.metadata.create_all(engine)
TestSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

# Settings are read from this database, never the real one
app_config.SessionLocal = TestSession
import app.security_events as _security_events
_security_events.SessionLocal = TestSession
_security_events.WRITE_IN_BACKGROUND = False


# Firebase is never reached from a test, whatever the .env files say
def _no_firebase():
    raise firebase_rtdb.FirebaseUnavailable("switched off in tests")


firebase_rtdb._firebase_app = _no_firebase

# Owners. "ghost" has no account yet: nobody may claim the address.
# "late" has an account whose email was never verified.
authz.ADMIN_EMAILS = {"owner@gigezee.in", "ghost@gigezee.in", "late@gigezee.in"}

from fastapi import FastAPI
from fastapi.testclient import TestClient
from app.routers import (
    admin_core, admin_insight, admin_money, admin_ops, admin_people,
    app_config as config_r, emergency as emergency_r, escalations as esc_r,
    partner as partner_r, payouts as payouts_r, service as service_r, user as user_r,
)

api = FastAPI()
for r in (admin_core, admin_people, admin_ops, admin_money, admin_insight, esc_r,
          payouts_r, config_r, service_r, emergency_r, partner_r, user_r):
    api.include_router(r.router)


def _db():
    s = TestSession()
    try:
        yield s
    finally:
        s.close()


api.dependency_overrides[get_db] = _db
client = TestClient(api)


def as_user(uid):
    api.dependency_overrides[current_firebase_uid] = lambda: uid


def with_token(uid, email, verified=True, provider="google.com", auth_time=None, name=None):
    """What a Firebase token for this person would say."""
    claims = {
        "sub": uid, "email": email, "email_verified": verified, "name": name,
        "auth_time": auth_time or int(datetime.utcnow().timestamp()),
        "firebase": {"sign_in_provider": provider},
    }
    api.dependency_overrides[current_firebase_claims] = lambda: claims
    as_user(uid)


passed = failed = 0


def check(name, cond, info=""):
    global passed, failed
    if cond:
        passed += 1
        print("PASS", name)
    else:
        failed += 1
        print("FAIL", name, "|", str(info)[:400])


def audit_actions(action):
    with TestSession() as s:
        return s.query(AdminAuditLog).filter(AdminAuditLog.action == action).all()


now = datetime.utcnow()

# ---------- the world ----------
with TestSession() as db:
    app_config.seed_app_config(db)
    sync_service_catalog(db)

    services = db.query(Service).filter(Service.is_active.is_(True)).order_by(Service.sort_order).all()
    child_care = next(s for s in services if s.title == "Child Care")
    plumbing = next(s for s in services if s.title != "Child Care")
    PLUMBING_ID, PLUMBING_TITLE, CHILD_CARE_ID = plumbing.id, plumbing.title, child_care.id
    PLUMBING_PRICE = plumbing.price

    def person(uid, name, email, role="MEMBER", verified=True, provider=None, phone=None):
        u = User(id=uuid.uuid4(), firebase_uid=uid, name=name, email=email, role=role,
                 email_verified=verified, sign_in_provider=provider, phone=phone,
                 created_at=now - timedelta(days=3))
        db.add(u)
        return u

    owner = person("owner-uid", "Olivia Owner", "owner@gigezee.in", provider="google.com")
    viewer = person("viewer-uid", "Vik Viewer", "viewer@gigezee.in", provider="password")
    finance = person("finance-uid", "Fay Finance", "finance@gigezee.in", provider="password")
    support = person("support-uid", "Sam Support", "support@gigezee.in", provider="google.com")
    late = person("late-uid", "Late Owner", "late@gigezee.in", verified=False, provider="password")
    meena = person("meena-uid", "Meena", "meena@example.com", provider="google.com", phone="9876543210")
    arun = person("arun-uid", "Arun", "arun@example.com", verified=False, provider="password")
    caller = person("phone:+919876500001", "Phone customer 0001",
                    "9876500001@phone.gigezee.invalid", phone="+919876500001")
    ravi_u = person("ravi-uid", "Ravi", "ravi@example.com", role="PARTNER", provider="password", phone="9000000001")
    sita_u = person("sita-uid", "Sita", "sita@example.com", role="PARTNER", provider="google.com")
    dev_u = person("dev-uid", "Dev", "dev@example.com", role="PARTNER")
    db.flush()

    db.add_all([
        StaffMember(email="viewer@gigezee.in", role="VIEWER", added_by="owner@gigezee.in"),
        StaffMember(email="finance@gigezee.in", role="FINANCE", added_by="owner@gigezee.in"),
        StaffMember(email="support@gigezee.in", role="SUPPORT", added_by="owner@gigezee.in"),
        # Added as staff before ever signing in: no account row yet
        StaffMember(email="support2@gigezee.in", role="SUPPORT", added_by="owner@gigezee.in"),
    ])

    ravi = Partner(id=uuid.uuid4(), user_id=ravi_u.id, is_online=True, last_seen_at=now,
                   is_verified=True, id_check_status="VERIFIED", police_verification_status="VERIFIED",
                   latitude=13.0850, longitude=80.2101, service_radius_km=10, experience_years=5)
    sita = Partner(id=uuid.uuid4(), user_id=sita_u.id, is_online=False,
                   id_check_status="UNDER_REVIEW", police_verification_status="UNDER_REVIEW")
    dev = Partner(id=uuid.uuid4(), user_id=dev_u.id, deactivated_at=now - timedelta(days=1),
                  deactivation_reason="Test removal")
    db.add_all([ravi, sita, dev])
    db.flush()
    RAVI, SITA, DEV = ravi.id, sita.id, dev.id

    db.add_all([
        PartnerService(partner_id=ravi.id, service_id=plumbing.id, price_override=399, experience_years=5),
        PartnerService(partner_id=ravi.id, service_id=child_care.id, experience_years=2),
        PartnerService(partner_id=sita.id, service_id=plumbing.id),
    ])

    def booking(customer, partner, service, status, total, order, created, step=1, address=None,
                lat=None, lng=None, booking_time=None, pin=None, **detail):
        b = Booking(id=uuid.uuid4(), user_id=customer.id, partner_id=partner.id, service_id=service.id,
                    status=status, total_amount=total, created_at=created,
                    booking_time=booking_time or created, address=address,
                    latitude=lat, longitude=lng, safety_pin=pin)
        db.add(b)
        db.flush()
        db.add(BookingDetail(booking_id=b.id, firebase_order_id=order, current_step=step,
                             base_amount=total, **detail))
        return b

    b1 = booking(meena, ravi, plumbing, "COMPLETED", 469, "ord-b1", now - timedelta(days=2), step=5,
                 address="12 Anna Nagar, Chennai 600040", lat=13.0860, lng=80.2100, pin="4321",
                 extra_amount=50, payment_status="PAID", payment_method="ONLINE", amount_paid=469,
                 razorpay_order_id="order_TEST1", razorpay_payment_id="pay_TEST1",
                 trust_fee=20, commission_amount=39.9, partner_payout=409.1, source="APP",
                 accepted_at=now - timedelta(days=2), completed_at=now - timedelta(days=2),
                 paid_at=now - timedelta(days=2) + timedelta(hours=1))
    b2 = booking(arun, ravi, plumbing, "COMPLETED", 319, "ord-b2", now - timedelta(days=1, hours=8),
                 step=5, address="Mylapore", payment_status="PENDING",
                 completed_at=now - timedelta(days=1))
    b3 = booking(meena, ravi, child_care, "ACCEPTED", 219, "ord-b3", now - timedelta(hours=5), step=3,
                 booking_time=now + timedelta(days=1), payment_status="PENDING")
    b4 = booking(caller, ravi, plumbing, "COMPLETED", 319, "ord-b4", now - timedelta(days=1), step=5,
                 address="Velachery, Chennai 600042", payment_status="PAID", payment_method="CASH",
                 amount_paid=319, trust_fee=20, commission_amount=29.9, partner_payout=269.1,
                 source="PHONE", paid_at=now - timedelta(hours=20))
    b5 = booking(arun, sita, plumbing, "PENDING", 399, "ord-b5", now - timedelta(minutes=30))
    B1, B2, B3, B4, B5 = b1.id, b2.id, b3.id, b4.id, b5.id

    db.add(BookingExtraCharge(booking_id=b1.id, firebase_charge_id="c1", item="Tap washer",
                              amount=50, status="APPROVED", created_at=now - timedelta(days=2),
                              responded_at=now - timedelta(days=2)))
    db.add(BookingRecipient(booking_id=b3.id, relation="CHILD", name="Anu", age=7))
    db.add(Review(booking_id=b1.id, rating=5, feedback="Great", created_at=now - timedelta(days=2)))
    db.add_all([
        BookingPayout(booking_id=b1.id, status="WAITING_FOR_ACCOUNT"),
        BookingPayout(booking_id=b4.id, status="CASH_COLLECTED"),
    ])

    c1 = Complaint(booking_id=b1.id, partner_id=ravi.id, customer_id=meena.id, reason="POOR_WORK",
                   description="Still dripping", status="NEEDS_REVIEW",
                   partner_response="I will come back", created_at=now - timedelta(days=1),
                   respond_by=now + timedelta(hours=1), responded_at=now - timedelta(hours=10))
    c2 = Complaint(booking_id=b2.id, partner_id=ravi.id, customer_id=arun.id, reason="LATE",
                   status="OPEN", created_at=now - timedelta(hours=30),
                   respond_by=now - timedelta(hours=6))
    db.add_all([c1, c2])
    db.flush()
    C1, C2 = c1.id, c2.id

    db.add(PartnerEscalation(partner_id=ravi.id, source="ADMIN", severity="WARNING",
                             reason="Late twice", status="ACTIVE", created_at=now - timedelta(days=1)))

    w1 = PartnerWithdrawal(partner_id=ravi.id, amount=200, method="BANK", account_holder="Ravi",
                           account_number="123456789012", account_last4="9012",
                           ifsc="HDFC0001234", status="REQUESTED", requested_at=now - timedelta(hours=3))
    db.add(w1)
    db.flush()
    W1 = w1.id

    db.add_all([
        Notification(user_id=meena.id, target="member", title="Booking accepted", unread=False,
                     created_at=now - timedelta(days=2)),
        Notification(user_id=meena.id, target="member", title="Payment received", unread=False,
                     created_at=now - timedelta(days=2)),
        Notification(user_id=meena.id, target="member", title="Rate your helper", unread=True,
                     created_at=now - timedelta(days=1)),
        Notification(user_id=ravi_u.id, target="partner", title="New job request", unread=True,
                     created_at=now - timedelta(hours=5)),
    ])

    e1 = EmergencyRequest(user_id=meena.id, service_type=plumbing.title, description="Pipe burst",
                          address="Anna Nagar 600040", latitude=13.0855, longitude=80.2105,
                          status="PENDING", priority="HIGH", created_at=now - timedelta(minutes=40))
    db.add(e1)
    db.flush()
    E1 = e1.id

    d1 = Diagnosis(created_by="meena-uid", photo=b"\x89PNG" + b"0" * 96, photo_type="image/png",
                   photo_size_bytes=100, member_note="Tap leaking", language="en",
                   result={"appliance": "Tap", "confidence": "medium", "photo_problem": "",
                           "service_title": plumbing.title,
                           "likely_causes": [{"cause": "Washer", "why": "Drip", "likelihood": "high"}],
                           "questions_for_member": [], "safety_warning": "", "urgency": "soon",
                           "summary_for_partner": "[DEV FAKE] Check the washer"},
                   service_title=plumbing.title, urgency="soon", has_safety_warning=False,
                   firebase_order_id="ord-b1", created_at=now - timedelta(days=2, hours=1))
    db.add(d1)
    db.flush()
    D1 = d1.id

    db.add(Photo(firebase_order_id="ord-b1", label="repair", content_type="image/jpeg",
                 data=b"jpegdata", size_bytes=8, uploaded_by="ravi-uid"))

    for kind in ("AADHAAR", "PAN", "VOTER_ID", "POLICE_CERTIFICATE"):
        db.add(PartnerDocument(partner_id=sita.id, document_type=kind, file_name=f"{kind.lower()}.pdf",
                               content_type="application/pdf", data=b"%PDF-1.4 test " + kind.encode()))

    db.add(ClientError(fingerprint="abc", message="TypeError: x is undefined", source="render",
                       screen="booking", user_id=meena.id, times_seen=3))

    db.commit()

    MEENA, ARUN, CALLER, RAVI_USER = meena.id, arun.id, caller.id, ravi_u.id


def real_customers():
    with TestSession() as s:
        return s.query(User).filter(
            User.role != "PARTNER", ~User.firebase_uid.startswith("deleted:")
        ).count()


# ---------- Signing in to the dashboard ----------
with_token("owner-uid", "owner@gigezee.in", provider="google.com", auth_time=1700000000)
r = client.post("/admin/session")
body = r.json() if r.status_code == 200 else {}
check("an owner signs in to the dashboard", r.status_code == 200 and body.get("role") == "OWNER", r.text)
check("...with every permission, staff management included", "staff" in body.get("permissions", []), body)

with TestSession() as s:
    rows = s.query(UserSignIn).filter(UserSignIn.user_id == s.query(User.id).filter(User.firebase_uid == "owner-uid").scalar_subquery()).all()
    check("the sign-in is recorded as Google on the admin app",
          len(rows) == 1 and rows[0].provider == "google.com" and rows[0].portal == "admin", [(x.provider, x.portal) for x in rows])

client.post("/admin/session")
with TestSession() as s:
    count = s.query(UserSignIn).join(User, User.id == UserSignIn.user_id).filter(User.firebase_uid == "owner-uid").count()
check("the same sign-in sent twice is recorded once", count == 1, count)
check("signing in is in the audit trail", len(audit_actions("session.start")) >= 1)

with_token("late-uid", "late@gigezee.in", verified=False, provider="password")
r = client.post("/admin/session")
check("an unverified email can't open the dashboard (403)",
      r.status_code == 403 and r.json()["detail"]["code"] == "email_unverified", r.text)

with_token("meena-uid", "meena@example.com")
r = client.post("/admin/session")
check("a customer can't open the dashboard (403)", r.status_code == 403, r.text)

with_token("support2-uid", "support2@gigezee.in", name="Second Support")
r = client.post("/admin/session")
check("staff added before signing up get an account on first sign-in",
      r.status_code == 200 and r.json()["role"] == "SUPPORT", r.text)
with TestSession() as s:
    created = s.query(User).filter(User.firebase_uid == "support2-uid").first()
check("...as a plain member account with the verified email",
      created is not None and created.role == "MEMBER" and created.email_verified, created and created.role)

# ---------- Nobody can claim a staff email ----------
with_token("attacker-uid", "attacker@example.com", provider="password")
r = client.post("/users/sync", json={"firebase_uid": "attacker-uid", "name": "Mallory",
                                     "email": "ghost@gigezee.in", "role": "MEMBER"})
check("sync keeps the email from the token, not the body",
      r.status_code == 200 and r.json()["email"] == "attacker@example.com", r.text)
r = client.get("/admin/overview")
check("...so the attacker is not staff (403)", r.status_code == 403, r.status_code)

with TestSession() as s:
    record = s.query(UserSignIn).join(User, User.id == UserSignIn.user_id).filter(User.firebase_uid == "attacker-uid").first()
check("sync records an email & password sign-in on the member app",
      record is not None and record.provider == "password" and record.portal == "member", record and record.provider)

as_user("late-uid")
r = client.get("/admin/overview")
check("an owner email that was never verified gets no staff access", r.status_code == 403, r.status_code)

r = client.post("/users/sync", json={"firebase_uid": "someone-else", "name": "X",
                                     "email": "x@example.com", "role": "MEMBER"})
check("sync refuses a body uid that isn't the token's", r.status_code == 403, r.text)

# ---------- /admin/me ----------
as_user("finance-uid")
r = client.get("/admin/me")
check("/admin/me names the role and its permissions",
      r.json().get("role") == "FINANCE" and "finance" in r.json().get("permissions", []), r.text)

# ---------- Overview ----------
as_user("viewer-uid")
r = client.get("/admin/overview?days=30")
ov = r.json() if r.status_code == 200 else {}
check("a viewer can read the overview", r.status_code == 200, r.text)
check("customers counted (deleted accounts left out)", ov.get("customers", {}).get("total") == real_customers(), ov.get("customers"))
check("partners: 3 total, 1 verified, 1 online, 1 ID check waiting, 1 deactivated",
      ov["partners"]["total"] == 3 and ov["partners"]["verified"] == 1 and ov["partners"]["online_now"] == 1
      and ov["partners"]["id_checks_waiting"] == 1 and ov["partners"]["deactivated"] == 1, ov.get("partners"))
check("bookings by status", ov["bookings"]["by_status"] == {"COMPLETED": 3, "ACCEPTED": 1, "PENDING": 1},
      ov["bookings"]["by_status"])
money_all = ov["money"]["all_time"]
check("collected = both paid bills (₹788)", money_all["collected"] == 788.0 and money_all["payments"] == 2, money_all)
check("GigEzee revenue = trust fees + commission (₹109.80)", money_all["revenue"] == 109.8, money_all)
check("partners' share (₹678.20)", money_all["partner_share"] == 678.2, money_all)
check("one unpaid bill of ₹319", ov["money"]["unpaid_bills"] == {"count": 1, "amount": 319.0}, ov["money"]["unpaid_bills"])
check("one withdrawal waiting (₹200)", ov["money"]["withdrawals_waiting"] == {"count": 1, "amount": 200.0},
      ov["money"]["withdrawals_waiting"])
check("cash and online payments split", {m["method"] for m in ov["money"]["methods"]} == {"ONLINE", "CASH"},
      ov["money"]["methods"])
check("open complaints 2, 1 waiting for GigEzee", ov["trust"]["open_complaints"] == 2 and ov["trust"]["needs_review"] == 1,
      ov["trust"])
check("one open emergency", ov["trust"]["open_emergencies"] == 1, ov["trust"])
check("daily series covers the whole period", len(ov["series"]) == 30, len(ov["series"]))
check("the series puts the bookings on their days", sum(day["bookings"] for day in ov["series"]) == 5,
      sum(day["bookings"] for day in ov["series"]))
providers = {row["provider"]: row["users"] for row in ov["sign_in_methods"]}
check("sign-in methods: Google, password and phone-call customers",
      providers.get("google.com", 0) >= 3 and providers.get("password", 0) >= 3 and providers.get("ivr") == 1, providers)
activity = ov["activity"]
check("live activity is newest first",
      len(activity) > 5 and all(activity[i]["at"] >= activity[i + 1]["at"] for i in range(len(activity) - 1)),
      [a["at"] for a in activity[:5]])
check("activity links to what it's about", all(item.get("target", {}).get("type") for item in activity), activity[:2])

r = client.get("/admin/activity?limit=10")
check("the activity feed on its own", r.status_code == 200 and len(r.json()["items"]) == 10, r.text[:200])

# ---------- Users ----------
r = client.get("/admin/users?page_size=100")
users = r.json()
check("users list", r.status_code == 200 and users["total"] >= 10, users.get("total"))
r = client.get("/admin/users?q=meena")
check("search users by name", [u["name"] for u in r.json()["items"]] == ["Meena"], r.json()["items"])
r = client.get("/admin/users?provider=ivr")
check("filter: phone-call customers", [u["id"] for u in r.json()["items"]] == [str(CALLER)], r.json()["items"])
r = client.get("/admin/users?provider=google.com&role=MEMBER")
check("filter: Google sign-ins", all(u["sign_in_provider"] == "google.com" for u in r.json()["items"]), r.json()["items"])
meena_row = next(u for u in users["items"] if u["name"] == "Meena")
check("each user has bookings, spend and how they sign in",
      meena_row["bookings"] == 2 and meena_row["spent"] == 469.0 and meena_row["sign_in_label"] == "Google", meena_row)
staff_row = next(u for u in users["items"] if u["email"] == "viewer@gigezee.in")
check("staff are marked with their role", staff_row["staff_role"] == "VIEWER", staff_row)

r = client.get(f"/admin/users/{MEENA}")
detail = r.json()
check("user detail", r.status_code == 200, r.text[:200])
check("...bookings, spend and unpaid bills",
      detail["totals"]["bookings"] == 2 and detail["totals"]["spent"] == 469.0 and detail["totals"]["completed"] == 1,
      detail.get("totals"))
check("...reviews, complaints, notifications and emergencies",
      len(detail["reviews"]) == 1 and len(detail["complaints"]) == 1
      and detail["notifications"]["total"] == 3 and detail["notifications"]["unread"] == 1
      and len(detail["emergencies"]) == 1, (len(detail["reviews"]), detail["notifications"]))
check("...the people they booked for", detail["booked_for"][0]["relation"] == "CHILD", detail["booked_for"])
check("...their AI diagnoses and app errors",
      len(detail["diagnoses"]) == 1 and len(detail["client_errors"]) == 1, (detail["diagnoses"], detail["client_errors"]))
check("...Firebase's record is reported unavailable without the service account",
      detail["firebase"]["available"] is False and detail["firebase"]["reason"], detail["firebase"])
r = client.get(f"/admin/users/{uuid.uuid4()}")
check("unknown user (404)", r.status_code == 404, r.status_code)

r = client.get("/admin/sign-ins")
check("sign-in history", r.status_code == 200 and r.json()["total"] >= 3
      and {"google.com", "password"} <= set(r.json()["counts"]["providers"]), r.text[:300])
r = client.get("/admin/sign-ins?portal=admin")
check("...filtered to the admin app", all(item["portal"] == "admin" for item in r.json()["items"]), r.json()["items"])

r = client.post("/admin/users/sign-in-methods/refresh")
check("a viewer can't refresh sign-ins from Firebase (403)", r.status_code == 403, r.status_code)
as_user("owner-uid")
r = client.post("/admin/users/sign-in-methods/refresh")
check("refreshing from Firebase says why it can't (503)", r.status_code == 503, r.text)
as_user("viewer-uid")

# ---------- Partners ----------
r = client.get("/admin/partners")
partners = r.json()
check("partners list", r.status_code == 200 and partners["total"] == 3, partners.get("total"))
ravi_row = next(p for p in partners["items"] if p["name"] == "Ravi")
check("Ravi: 4 jobs, 3 completed, earnings ₹678.20, online, two services",
      ravi_row["jobs"] == 4 and ravi_row["completed_jobs"] == 3 and ravi_row["earnings"] == 678.2
      and ravi_row["present"] and len(ravi_row["skills"]) == 2, ravi_row)
r = client.get("/admin/partners?verification=UNDER_REVIEW")
check("filter: ID check waiting", [p["name"] for p in r.json()["items"]] == ["Sita"], r.json()["items"])
r = client.get("/admin/partners?status=deactivated")
check("filter: deactivated", [p["name"] for p in r.json()["items"]] == ["Dev"], r.json()["items"])
r = client.get("/admin/partners?status=online")
check("filter: online now", [p["name"] for p in r.json()["items"]] == ["Ravi"], r.json()["items"])
r = client.get(f"/admin/partners?service_id={CHILD_CARE_ID}")
check("filter: by service", [p["name"] for p in r.json()["items"]] == ["Ravi"], r.json()["items"])

r = client.get(f"/admin/partners/{SITA}")
sita_detail = r.json()
check("partner detail lists documents without their contents",
      r.status_code == 200 and len(sita_detail["documents"]) == 4
      and all("data" not in doc and doc["size_bytes"] > 0 for doc in sita_detail["documents"])
      and sita_detail["missing_documents"] == [], sita_detail.get("documents"))
r = client.get(f"/admin/partners/{RAVI_USER}")
ravi_detail = r.json()
check("partner detail by their user id too", r.status_code == 200 and ravi_detail["partner"]["id"] == str(RAVI), r.text[:200])
check("...skills, earnings, jobs, reviews, complaints and strikes",
      len(ravi_detail["skills"]) == 2 and ravi_detail["earnings"]["partner_share"] == 678.2
      and len(ravi_detail["jobs"]) == 4 and len(ravi_detail["reviews"]) == 1
      and len(ravi_detail["complaints"]) == 2 and len(ravi_detail["escalations"]) == 1, ravi_detail.get("earnings"))
check("...withdrawals without the full account number",
      "123456789012" not in json.dumps(ravi_detail) and ravi_detail["withdrawals"][0]["account_last4"] == "9012",
      ravi_detail["withdrawals"])

# ---------- Services ----------
r = client.get("/admin/services")
service_rows = {s["id"]: s for s in r.json()["items"]}
check("services with partners, bookings and money",
      service_rows[str(PLUMBING_ID)]["partners"] == 2 and service_rows[str(PLUMBING_ID)]["bookings"] == 4
      and service_rows[str(PLUMBING_ID)]["collected"] == 788.0 and service_rows[str(PLUMBING_ID)]["average_rating"] == 5.0,
      service_rows.get(str(PLUMBING_ID)))
r = client.patch(f"/services/{PLUMBING_ID}", json={"price": 449})
check("a viewer can't change a price (403)", r.status_code == 403, r.status_code)
as_user("owner-uid")
r = client.patch(f"/services/{PLUMBING_ID}", json={"price": -5})
check("a negative price is refused (422)", r.status_code == 422, r.text)
r = client.patch(f"/services/{PLUMBING_ID}", json={"price": 449})
check("an owner changes a price", r.status_code == 200 and r.json()["price"] == 449, r.text)
changes = audit_actions("service.update")
check("...and the change is in the audit trail with before and after",
      changes and changes[-1].details["before"]["price"] == PLUMBING_PRICE and changes[-1].details["after"]["price"] == 449,
      changes and changes[-1].details)
as_user("viewer-uid")

# ---------- Bookings ----------
r = client.get("/admin/bookings")
check("bookings list", r.status_code == 200 and r.json()["total"] == 5, r.json().get("total"))
r = client.get("/admin/bookings?status=COMPLETED")
check("filter: completed", r.json()["total"] == 3, r.json()["total"])
r = client.get("/admin/bookings?payment_status=UNPAID")
check("filter: unpaid bills", [b["id"] for b in r.json()["items"]] == [str(B2)], r.json()["items"])
r = client.get("/admin/bookings?payment_method=CASH")
check("filter: cash", [b["id"] for b in r.json()["items"]] == [str(B4)], r.json()["items"])
r = client.get("/admin/bookings?source=PHONE")
check("filter: phone bookings", [b["id"] for b in r.json()["items"]] == [str(B4)], r.json()["items"])
r = client.get("/admin/bookings?q=pay_TEST1")
check("search by Razorpay payment ID", [b["id"] for b in r.json()["items"]] == [str(B1)], r.json()["items"])
r = client.get(f"/admin/bookings?partner_id={SITA}")
check("filter: one partner's bookings", [b["id"] for b in r.json()["items"]] == [str(B5)], r.json()["items"])
day = (now - timedelta(days=2)).strftime("%Y-%m-%d")
r = client.get(f"/admin/bookings?from={day}&to={day}")
# B2 is 32 hours old, so before 08:00 UTC it falls on the same day as B1
b2_day = (now - timedelta(days=1, hours=8)).strftime("%Y-%m-%d")
on_day = [str(B2), str(B1)] if b2_day == day else [str(B1)]
check("filter: by date", [b["id"] for b in r.json()["items"]] == on_day, r.json()["items"])
r = client.get("/admin/bookings?from=not-a-date")
check("a bad date is refused (422)", r.status_code == 422, r.status_code)

r = client.get(f"/admin/bookings/{B1}")
b1 = r.json()
check("booking detail links customer, partner, service and payment",
      r.status_code == 200 and b1["customer"]["name"] == "Meena" and b1["partner"]["name"] == "Ravi"
      and b1["payment"]["razorpay_payment_id"] == "pay_TEST1", r.text[:300])
check("...the saved split", b1["payment"]["split_saved"] and b1["payment"]["split"]["partner_payout"] == 409.1,
      b1["payment"]["split"])
check("...payout, extra parts, review, complaint, photos and AI diagnosis",
      b1["payout"]["status"] == "WAITING_FOR_ACCOUNT" and len(b1["extra_charges"]) == 1 and b1["review"]["rating"] == 5
      and b1["complaint"]["status"] == "NEEDS_REVIEW" and len(b1["photos"]) == 1 and b1["diagnosis"]["id"] == str(D1),
      (b1["payout"], b1["photos"], b1["diagnosis"]))
check("...a timeline in order", [e["at"] for e in b1["timeline"]] == sorted(e["at"] for e in b1["timeline"])
      and len(b1["timeline"]) >= 5, b1["timeline"])
def values_in(value):
    if isinstance(value, dict):
        for item in value.values():
            yield from values_in(item)
    elif isinstance(value, list):
        for item in value:
            yield from values_in(item)
    else:
        yield value


check("...but never the safety PIN", b1["booking"]["has_safety_pin"] and "4321" not in set(values_in(b1)), b1["booking"])
r = client.get(f"/admin/bookings/{B3}")
check("a booking for someone else shows who it's for", r.json()["booked_for"]["name"] == "Anu", r.json().get("booked_for"))

r = client.get(f"/admin/bookings/{B1}/chat")
check("a viewer can't read booking chats (403)", r.status_code == 403, r.status_code)
as_user("support-uid")
r = client.get(f"/admin/bookings/{B1}/chat")
check("support reading a chat is told Firebase isn't connected (503)", r.status_code == 503, r.text)
r = client.get(f"/admin/bookings/{B1}/live")
check("the live order needs Firebase too (503)", r.status_code == 503, r.text)
as_user("viewer-uid")

from app.routers.admin_ops import without_secrets
cleaned = without_secrets({"safetyPin": "1234", "completionOtp": "9999", "arrivalCode": "11",
                           "pincode": "600040", "status": "ACCEPTED", "nested": {"pin": "1", "ok": 2}})
check("live orders drop their PINs and codes but keep the pincode",
      cleaned == {"pincode": "600040", "status": "ACCEPTED", "nested": {"ok": 2}}, cleaned)

# ---------- Finance ----------
r = client.get("/admin/finance?days=30")
fin = r.json()
check("finance summary", r.status_code == 200 and fin["all_time"]["collected"] == 788.0, r.text[:300])
check("payouts by status", {p["status"]: p["jobs"] for p in fin["payouts"]} == {"WAITING_FOR_ACCOUNT": 1, "CASH_COLLECTED": 1},
      fin["payouts"])
check("owed to partners works like the partner app's balance (₹409.10 - ₹49.90)",
      fin["balances"]["owed_to_partners"] == 359.2 and fin["balances"]["partners"][0]["name"] == "Ravi", fin["balances"])
check("top partners", fin["top_partners"][0]["name"] == "Ravi" and fin["top_partners"][0]["jobs"] == 2, fin["top_partners"])
check("a viewer sees the numbers but can't manage withdrawals", fin["can_manage_withdrawals"] is False, fin["can_manage_withdrawals"])

r = client.get("/admin/payments")
check("payments: the two paid bills", r.json()["total"] == 2, r.json()["total"])
r = client.get("/admin/payments?status=UNPAID")
check("payments: the unpaid bill", [p["booking_id"] for p in r.json()["items"]] == [str(B2)], r.json()["items"])
r = client.get("/admin/payments?method=CASH")
check("payments: cash", r.json()["total"] == 1 and r.json()["items"][0]["method"] == "CASH", r.json()["items"])
r = client.get("/admin/payouts")
check("payouts list", r.json()["total"] == 2, r.json()["total"])

r = client.get("/payouts/admin/withdrawals")
check("a viewer can't see withdrawals with bank numbers (403)", r.status_code == 403, r.status_code)
as_user("support-uid")
r = client.get("/payouts/admin/withdrawals")
check("support can't either (403)", r.status_code == 403, r.status_code)
as_user("finance-uid")
r = client.get("/payouts/admin/withdrawals")
check("finance can", r.status_code == 200 and r.json()[0]["account_number"] == "123456789012", r.text[:200])
r = client.post(f"/payouts/admin/withdrawals/{W1}/paid", json={"utr": "utr123456"})
check("finance marks a withdrawal paid", r.status_code == 200 and r.json()["status"] == "PAID", r.text)
paid = audit_actions("withdrawal.paid")
check("...recorded with who did it and their role",
      paid and paid[-1].staff_email == "finance@gigezee.in" and paid[-1].staff_role == "FINANCE", paid and paid[-1].staff_email)

# ---------- Trust & safety, support ----------
as_user("viewer-uid")
r = client.get("/admin/complaints?status=open")
check("open complaints, waiting-for-GigEzee first",
      r.json()["total"] == 2 and r.json()["items"][0]["status"] == "NEEDS_REVIEW", r.json()["items"])
r = client.get("/admin/complaints?overdue=true")
check("overdue complaints", [c["id"] for c in r.json()["items"]] == [str(C2)] and r.json()["items"][0]["overdue"],
      r.json()["items"])
r = client.post(f"/admin/complaints/{C1}/decide", json={"decision": "UPHOLD", "note": "Agreed"})
check("a viewer can't decide a complaint (403)", r.status_code == 403, r.status_code)
as_user("finance-uid")
r = client.post(f"/admin/complaints/{C1}/decide", json={"decision": "UPHOLD", "note": "Agreed"})
check("finance can't either (403)", r.status_code == 403, r.status_code)
as_user("support-uid")
r = client.post(f"/admin/complaints/{C1}/decide", json={"decision": "UPHOLD", "note": "Agreed"})
check("support upholds the complaint", r.status_code == 200 and r.json()["status"] == "UPHELD", r.text)
decided = audit_actions("complaint.decide")
check("...in the audit trail", decided and decided[-1].staff_role == "SUPPORT" and decided[-1].target_id == str(C1),
      decided and decided[-1].summary)

r = client.post(f"/admin/partners/{RAVI}/deactivate", json={"reason": "Testing roles"})
check("support can't deactivate a partner (403)", r.status_code == 403, r.status_code)
as_user("owner-uid")
r = client.post(f"/admin/partners/{RAVI}/deactivate", json={"reason": "Testing roles"})
check("an owner deactivates a partner", r.status_code == 200 and r.json()["deactivated"], r.text)
r = client.post(f"/admin/partners/{RAVI}/reactivate")
check("...and reactivates them", r.status_code == 200 and not r.json()["deactivated"], r.text)
check("both are in the audit trail", audit_actions("partner.deactivate") and audit_actions("partner.reactivate"))

as_user("viewer-uid")
r = client.get(f"/partners/{SITA}/id-documents/aadhaar/file")
check("a viewer can't open ID documents (403)", r.status_code == 403, r.status_code)
as_user("owner-uid")
r = client.get(f"/partners/{SITA}/id-documents/aadhaar/file")
check("an owner can", r.status_code == 200 and r.content.startswith(b"%PDF"), r.status_code)
opened = audit_actions("document.view")
check("...and opening it is recorded", opened and opened[-1].target_id == str(SITA), opened and opened[-1].summary)
r = client.post(f"/admin/partners/{SITA}/id-verification", json={"status": "VERIFIED"})
check("an owner approves the ID documents", r.status_code == 200 and r.json()["is_verified"], r.text)

# ---------- AI ----------
as_user("viewer-uid")
r = client.get("/admin/ai")
ai = r.json()
check("AI diagnoses list", r.status_code == 200 and ai["total"] == 1, r.text[:300])
check("...linked to the booking it led to, marked as a canned answer",
      ai["items"][0]["booking"]["id"] == str(B1) and ai["items"][0]["fake"] and ai["items"][0]["member"]["name"] == "Meena",
      ai["items"][0])
check("...never with the photo bytes inline", "photo_path" in ai["items"][0] and "0000000000" not in r.text, ai["items"][0].keys())
check("...with conversion and model status",
      ai["stats"]["conversion_rate"] == 100.0 and ai["stats"]["fake_answers"] == 1 and ai["model"]["name"], ai["stats"])
r = client.get(f"/admin/ai/{D1}")
check("AI diagnosis detail with the full answer", r.status_code == 200 and r.json()["result"]["urgency"] == "soon", r.text[:200])

# ---------- Locations ----------
r = client.get("/admin/locations")
loc = r.json()
check("partners with a location", [p["name"] for p in loc["partners"]] == ["Ravi"], loc["partners"])
check("bookings with a location", [b["id"] for b in loc["bookings"]] == [str(B1)], loc["bookings"])
check("areas from PIN codes in addresses",
      {a["pincode"] for a in loc["areas"]} == {"600040", "600042"}, loc["areas"])
check("coverage", loc["coverage"]["partners_without_location"] == 2 and loc["coverage"]["bookings_outside_every_radius"] == 0,
      loc["coverage"])
check("open emergencies on the map", len(loc["emergencies"]) == 1, loc["emergencies"])

# ---------- Notifications ----------
r = client.get("/admin/notifications")
notes = r.json()
# Four seeded, plus the "Payout sent" the partner got when finance marked
# their withdrawal paid, Ravi's "deactivated" and "active again", and Sita's
# "ID documents are approved" above
check("notifications with read history",
      notes["summary"]["total"] == 8 and notes["summary"]["unread"] == 6 and notes["summary"]["read_rate"] == 25.0,
      notes["summary"])
r = client.get("/admin/notifications?unread=true&target=partner")
check("filter: unread partner notifications", notes and r.json()["total"] == 5, r.json()["total"])
r = client.post("/admin/notifications", json={"audience": "user", "user_id": str(MEENA), "title": "Hello from GigEzee"})
check("a viewer can't send notifications (403)", r.status_code == 403, r.status_code)
as_user("support-uid")
r = client.post("/admin/notifications", json={"audience": "user", "user_id": str(MEENA), "title": "Hello from GigEzee"})
check("support sends one to a customer", r.status_code == 200 and r.json()["sent"] == 1, r.text)
r = client.post("/admin/notifications", json={"audience": "partners", "title": "Festival week"})
check("...and to every partner", r.status_code == 200 and r.json()["sent"] == 3, r.text)
r = client.post("/admin/notifications", json={"audience": "user", "title": "Nobody"})
check("sending to one person needs that person (422)", r.status_code == 422, r.status_code)
with TestSession() as s:
    got = s.query(Notification).filter(Notification.user_id == MEENA, Notification.title == "Hello from GigEzee").count()
check("...it lands in their bell list", got == 1, got)

# ---------- Missing phone numbers ----------
from app import messaging
from app.phone_numbers import mobile_digits

check("mobile numbers are read however they are written",
      [mobile_digits(p) for p in ("+91 98765 43210", "09876543210", "98765-43210")] == ["9876543210"] * 3)
check("...and anything else is not a number",
      [mobile_digits(p) for p in (None, "", "12345", "1234567890", "98765432101")] == [None] * 5)

with TestSession() as s:
    s.query(User).filter(User.firebase_uid == "dev-uid").one().notifications_enabled = False
    s.query(User).filter(User.firebase_uid == "late-uid").one().account_status = "SUSPENDED"
    s.commit()

as_user("viewer-uid")
r = client.get("/admin/notifications/missing-phone")
missing = r.json()
r = client.get("/admin/users?missing_phone=true&page_size=100")
listed = {u["name"] for u in r.json()["items"]}
check("the user list can show only people without a number",
      {"Arun", "Sita", "Dev"} <= listed and not listed & {"Meena", "Ravi", "Phone customer 0001", "Late Owner"}, listed)
check("...and the count agrees with it",
      missing["partners"] == 2 and missing["customers"] + 2 == len(listed) and missing["notifications_off"] == 1,
      (missing, listed))
r = client.post("/admin/notifications/missing-phone")
check("a viewer can't send the phone reminder (403)", r.status_code == 403, r.status_code)

as_user("support-uid")
mails = []
real_email_on, real_sender = messaging.email_on, messaging.email_sender
messaging.email_on = lambda: True
messaging.email_sender = lambda to, subject, body: mails.append(to)
r = client.post("/admin/notifications/missing-phone")
messaging.email_on, messaging.email_sender = real_email_on, real_sender
check("support reminds everyone without a number, except those with notifications off",
      r.status_code == 200 and r.json()["sent"] == len(listed) - 1, r.text)
check("...by email too", len(mails) == len(listed) - 1 and "sita@example.com" in mails
      and not {"dev@example.com", "meena@example.com"} & set(mails), mails)
with TestSession() as s:
    got = {(u.name, n.target, n.screen) for n, u in s.query(Notification, User).join(User, User.id == Notification.user_id)
           .filter(Notification.title == "Please add your phone number")}
check("...it opens Edit Profile in the right app",
      {("Sita", "partner", "editProfile"), ("Arun", "member", "editProfile")} <= got and len(got) == len(listed) - 1, got)

with TestSession() as s:
    s.query(User).filter(User.firebase_uid == "late-uid").one().account_status = "ACTIVE"
    s.commit()

# ---------- Marketing ----------
as_user("viewer-uid")
r = client.get("/admin/marketing")
mk = r.json()
check("marketing: repeat customers and top spenders",
      r.status_code == 200 and mk["top_customers"][0]["name"] == "Meena" and mk["booked_customers"] == 3, mk.get("top_customers"))
check("...book-for-someone-else usage", mk["booked_for"] == [{"relation": "CHILD", "bookings": 1}], mk["booked_for"])
check("...and says plainly that coupons, referrals and rewards aren't built",
      {p["key"] for p in mk["programs"] if not p["built"]} == {"coupons", "referrals", "rewards"}, mk["programs"])

# ---------- Emergencies ----------
r = client.get("/admin/emergencies?status=OPEN")
check("open emergencies", r.json()["total"] == 1 and r.json()["items"][0]["minutes_open"] >= 40, r.json()["items"])
r = client.get(f"/admin/emergencies/{E1}/nearby-partners")
near = r.json()["items"]
# (Ravi went offline when he was deactivated above)
check("nearest partners for an emergency, the ones offering that service first",
      near and near[0]["name"] == "Ravi" and near[0]["matches_service"] and near[0]["distance_km"] < 1
      and near[0]["within_radius"], near[:2])
r = client.post(f"/admin/emergencies/{E1}/status", json={"status": "RESOLVED"})
check("a viewer can't close an emergency (403)", r.status_code == 403, r.status_code)
as_user("support-uid")
r = client.post(f"/admin/emergencies/{E1}/status", json={"status": "ASSIGNED"})
check("ASSIGNED needs a partner first (409)", r.status_code == 409, r.status_code)
r = client.patch(f"/emergency/{E1}/assign/{RAVI}")
check("support assigns a partner", r.status_code == 200 and r.json()["status"] == "ASSIGNED", r.text)
r = client.post(f"/admin/emergencies/{E1}/status", json={"status": "RESOLVED", "note": "Fixed"})
check("support resolves it", r.status_code == 200 and r.json()["status"] == "RESOLVED", r.text)
check("both are in the audit trail", audit_actions("emergency.assign") and audit_actions("emergency.status"))

# ---------- Reports ----------
as_user("viewer-uid")
r = client.get("/admin/reports")
check("report list says what this role may download",
      r.status_code == 200 and not any(item["allowed"] for item in r.json()["items"]), r.json()["items"][:2])
r = client.get("/admin/reports/bookings")
check("a viewer can't download reports (403)", r.status_code == 403, r.status_code)

with TestSession() as s:
    s.query(User).filter(User.id == ARUN).update({User.name: "=HYPERLINK(\"http://x\")"})
    s.commit()

as_user("finance-uid")
r = client.get("/admin/reports/bookings")
text = r.content.decode("utf-8")
check("bookings CSV, UTF-8 for Excel", r.status_code == 200 and text.startswith("﻿Booking ID,"), text[:80])
check("...one line per booking", len([line for line in text.strip().splitlines()]) == 6, len(text.splitlines()))
r = client.get("/admin/reports/users")
check("a name that looks like a formula is made plain text", "'=HYPERLINK" in r.content.decode("utf-8"), r.content[:300])
r = client.get("/admin/reports/payments?format=xlsx")
check("payments as Excel", r.status_code == 200 and r.headers["content-type"].startswith(
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"), r.headers.get("content-type"))
try:
    book = zipfile.ZipFile(io.BytesIO(r.content))
    names = set(book.namelist())
    sheet = ElementTree.fromstring(book.read("xl/worksheets/sheet1.xml"))
    ElementTree.fromstring(book.read("xl/workbook.xml"))
    ElementTree.fromstring(book.read("xl/styles.xml"))
    ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    rows = sheet.findall(".//m:sheetData/m:row", ns)
    first = "".join(t.text or "" for t in rows[0].iter("{http://schemas.openxmlformats.org/spreadsheetml/2006/main}t"))
    ok = {"[Content_Types].xml", "xl/workbook.xml", "xl/worksheets/sheet1.xml"} <= names and len(rows) == 3 and "Paid at" in first
except Exception as error:
    ok, first = False, repr(error)
check("...a well-formed workbook: header plus the two payments", ok, first)
r = client.get("/admin/reports/audit")
check("finance can't export the audit trail (403)", r.status_code == 403, r.status_code)
r = client.get("/admin/reports/nothing")
check("unknown report (404)", r.status_code == 404, r.status_code)
check("downloads are in the audit trail", len(audit_actions("report.export")) == 3, len(audit_actions("report.export")))

# ---------- Database explorer ----------
as_user("viewer-uid")
r = client.get("/admin/db/tables")
check("a viewer can't browse raw tables (403)", r.status_code == 403, r.status_code)
as_user("owner-uid")
r = client.get("/admin/db/tables")
tables = {t["name"]: t for t in r.json()["items"]}
check("every table with its row count",
      tables["bookings"]["rows"] == 5 and tables["partners"]["rows"] == 3 and "admin_audit_log" in tables, list(tables)[:6])
r = client.get("/admin/db/tables/bookings?page_size=10")
rows = r.json()["items"]
check("rows come back, the safety PIN masked",
      len(rows) == 5 and "4321" not in r.text and any(row["safety_pin"] == "••••" for row in rows), rows[:1])
r = client.get("/admin/db/tables/partner_documents")
check("documents show only their size", all(row["data"]["binary"] and row["data"]["bytes"] > 0 for row in r.json()["items"])
      and "%PDF" not in r.text, r.text[:200])
r = client.get("/admin/db/tables/partner_withdrawals")
check("bank numbers show only the last four", "123456789012" not in r.text, r.text[:300])
r = client.get("/admin/db/tables/users?q=meena")
check("search a table", r.json()["total"] == 1, r.json()["total"])
r = client.get("/admin/db/tables/users?sort=name&direction=asc&page_size=3")
check("sort a table", [row["name"] for row in r.json()["items"]] == sorted(row["name"] for row in r.json()["items"]),
      [row["name"] for row in r.json()["items"]])
r = client.get("/admin/db/tables/users;DROP TABLE users")
check("only real table names are accepted (404)", r.status_code == 404, r.status_code)
r = client.get("/admin/db/tables/users")
check("...and the users table is still there", r.status_code == 200 and r.json()["total"] >= 10, r.status_code)
check("browsing tables is recorded", len(audit_actions("database.view")) >= 5, len(audit_actions("database.view")))

# ---------- System ----------
as_user("viewer-uid")
r = client.get("/admin/system")
sysinfo = r.json()
check("system health", r.status_code == 200 and sysinfo["database"]["ok"] and sysinfo["database"]["tables"] >= 20, r.text[:300])
keys = {item["key"]: item["status"] for item in sysinfo["integrations"]}
check("integrations, with the service account reported off", keys.get("firebase_admin") == "off" and "razorpay" in keys, keys)
check("app errors", sysinfo["errors"]["distinct"] == 1 and sysinfo["errors"]["occurrences"] == 3, sysinfo["errors"])
r = client.get("/admin/environment")
env = r.json()
check("environment settings: secrets only say set or not set",
      r.status_code == 200 and all(set(item) == {"name", "set"} for item in env["secrets"])
      and env["pricing"]["trust_fee"] == 20.0, env.get("secrets"))

# ---------- Settings ----------
as_user("finance-uid")
r = client.put("/admin/settings", json={"trust_fee": 25})
check("finance can't change settings (403)", r.status_code == 403, r.status_code)
as_user("owner-uid")
r = client.put("/admin/settings", json={"trust_fee": 25, "gstin": "bad"})
check("a bad GSTIN saves nothing", r.status_code == 400, r.text)
r = client.get("/admin/environment")
check("...not even the valid part of the change", r.json()["pricing"]["trust_fee"] == 20.0, r.json()["pricing"])
r = client.put("/admin/settings", json={"trust_fee": 25})
check("an owner changes the trust fee", r.status_code == 200 and r.json()["trust_fee"] == 25.0, r.text)
setting_changes = audit_actions("settings.update")
check("...recorded with before and after",
      setting_changes and setting_changes[-1].details["before"]["trust_fee"] == 20.0
      and setting_changes[-1].details["after"]["trust_fee"] == 25.0, setting_changes and setting_changes[-1].details)

# ---------- Staff and permissions ----------
as_user("viewer-uid")
r = client.get("/admin/staff")
staff = r.json()
check("anyone on staff sees the staff list",
      r.status_code == 200 and {"owner@gigezee.in", "viewer@gigezee.in"} <= {s["email"] for s in staff["items"]}
      and staff["can_manage"] is False, staff.get("can_manage"))
check("owners from the environment can't be edited here",
      all(not s["can_edit"] for s in staff["items"] if s["source"] == "environment"), staff["items"][:2])
r = client.post("/admin/staff", json={"email": "new@gigezee.in", "role": "ADMIN"})
check("a viewer can't add staff (403)", r.status_code == 403, r.status_code)
r = client.get("/admin/permissions")
check("the role matrix", r.status_code == 200 and {role["role"] for role in r.json()["roles"]} ==
      {"OWNER", "ADMIN", "FINANCE", "OPERATIONS", "SUPPORT", "VIEWER"}, r.text[:200])

as_user("owner-uid")
r = client.post("/admin/staff", json={"email": "New@GigEzee.in", "role": "VIEWER", "name": "Nia"})
check("an owner adds a staff member (email stored lower-case)", r.status_code == 200 and r.json()["email"] == "new@gigezee.in", r.text)
r = client.post("/admin/staff", json={"email": "new@gigezee.in", "role": "ADMIN"})
check("...changes their role", r.status_code == 200 and r.json()["role"] == "ADMIN", r.text)
r = client.post("/admin/staff", json={"email": "ghost@gigezee.in", "role": "VIEWER"})
check("environment owners can't be changed here (409)", r.status_code == 409, r.status_code)
r = client.delete("/admin/staff/owner@gigezee.in")
check("...or removed here (409)", r.status_code == 409, r.status_code)
r = client.post("/admin/staff", json={"email": "someone", "role": "VIEWER"})
check("an email is required (422)", r.status_code == 422, r.status_code)
r = client.delete("/admin/staff/new@gigezee.in")
check("an owner removes a staff member", r.status_code == 200 and r.json()["active"] is False, r.text)
r = client.delete("/admin/staff/new@gigezee.in")
check("removing them twice (404)", r.status_code == 404, r.status_code)
check("staff changes are recorded",
      audit_actions("staff.add") and audit_actions("staff.update") and audit_actions("staff.remove"))

with_token("new-uid", "new@gigezee.in")
r = client.post("/admin/session")
check("removed staff can't sign in (403)", r.status_code == 403, r.status_code)

as_user("support-uid")
r = client.get("/admin/audit")
check("support can't read the audit trail (403)", r.status_code == 403, r.status_code)
as_user("owner-uid")
r = client.get("/admin/audit?page_size=100")
trail = r.json()
check("the audit trail, newest first",
      r.status_code == 200 and trail["total"] >= 20
      and [e["created_at"] for e in trail["items"]] == sorted((e["created_at"] for e in trail["items"]), reverse=True),
      trail.get("total"))
check("...with the actions to filter by", {"partner.deactivate", "report.export", "staff.add"} <= set(trail["actions"]),
      trail["actions"])
r = client.get("/admin/audit?action=withdrawal.paid")
check("...filtered by action", r.json()["total"] == 1 and r.json()["items"][0]["staff_email"] == "finance@gigezee.in",
      r.json()["items"])
r = client.get(f"/admin/audit?target_id={SITA}")
check("...or by what it was done to", r.json()["total"] >= 2, r.json()["total"])

# ---------- Partners are told about checks and account changes ----------
import app.messaging as messaging
from app.escalations import STRIKES_TO_SUSPEND

emails = []
real_configured, real_sender = messaging.email_configured, messaging.email_sender
messaging.email_configured = lambda: True
messaging.email_sender = lambda to, subject, text: emails.append((to, subject, text))

with TestSession() as s:
    RAVI_USER, SITA_USER = s.get(Partner, RAVI).user_id, s.get(Partner, SITA).user_id


def notices(user_id):
    with TestSession() as s:
        return [(n.target, n.title, n.description, n.screen, n.tab) for n in
                s.query(Notification).filter(Notification.user_id == user_id).order_by(Notification.created_at)]


ravi_titles = [n[1] for n in notices(RAVI_USER)]
check("deactivating a partner (above) told them why, in the partner app",
      ("partner", "Your partner account is deactivated",
       "Reason: Testing roles. Customers can't book you until GigEzee reactivates your account; "
       "jobs you already accepted can still be finished.", "partner", "home") in notices(RAVI_USER),
      notices(RAVI_USER))
check("...and reactivating them told them too",
      "Your partner account is active again" in ravi_titles
      and ravi_titles.index("Your partner account is deactivated") < ravi_titles.index("Your partner account is active again"),
      ravi_titles)
check("approving Sita's ID documents (above) told her",
      "Your ID documents are approved" in [n[1] for n in notices(SITA_USER)], notices(SITA_USER))

as_user("owner-uid")
r = client.post(f"/admin/partners/{SITA}/id-verification",
                json={"status": "REJECTED", "reason": "  The PAN photo is blurred. "})
check("rejecting the ID documents tells the partner why, in their app",
      r.status_code == 200 and notices(SITA_USER)[-1] == (
          "partner", "Your ID documents weren't approved",
          "Reason: The PAN photo is blurred. Please upload them again here in Profile.", "partner", "profile"),
      notices(SITA_USER))
check("...and by email", emails and emails[-1][0] == "sita@example.com"
      and emails[-1][1] == "Your ID documents need another look" and "The PAN photo is blurred." in emails[-1][2],
      emails)
r = client.post(f"/admin/partners/{SITA}/id-verification", json={"status": "VERIFIED"})
check("approving them does too",
      r.status_code == 200 and notices(SITA_USER)[-1][1] == "Your ID documents are approved"
      and emails[-1][1] == "Your ID documents are approved", (notices(SITA_USER)[-1], emails[-1]))

r = client.post(f"/admin/partners/{SITA}/police-verification", json={"status": "REJECTED", "reason": "Expired"})
check("a rejected police certificate is in their notifications",
      r.status_code == 200 and notices(SITA_USER)[-1][1:3] == (
          "Your police certificate wasn't approved", "Reason: Expired. Please upload a new one here in Profile."),
      notices(SITA_USER)[-1])
r = client.post(f"/admin/partners/{SITA}/police-verification", json={"status": "VERIFIED"})
check("...and so is an approved one",
      r.status_code == 200 and notices(SITA_USER)[-1][1] == "Your police certificate is approved"
      and emails[-1][1] == "Your police certificate is approved", notices(SITA_USER)[-1])
told = len(notices(SITA_USER))
r = client.post(f"/admin/partners/{SITA}/id-verification", json={"status": "REJECTED"})
check("a rejection without a reason is refused, and nobody is told (422)",
      r.status_code == 422 and len(notices(SITA_USER)) == told, r.text)

strike_ids = []
for number in range(1, STRIKES_TO_SUSPEND + 1):
    r = client.post("/admin/escalations", json={"partner_id": str(SITA), "severity": "STRIKE",
                                                "reason": f"No-show at a booked job ({number})."})
    strike_ids.append(r.json().get("id"))
suspended = [n for n in notices(SITA_USER) if n[1].startswith("You're suspended until ")]
check(f"{STRIKES_TO_SUSPEND} strikes suspend the partner, and they're told until when and why",
      r.status_code == 200 and len(suspended) == 1 and suspended[0][4] == "home"
      and "strikes in the last 30 days, so you won't get new jobs until then. Latest: No-show at a booked job (" in suspended[0][2],
      suspended or notices(SITA_USER)[-3:])
check("...by email too", emails[-1][1] == "You're suspended from new jobs"
      and "Latest: No-show at a booked job (" in emails[-1][2], emails[-1])

r = client.post(f"/admin/escalations/{strike_ids[-1]}/overturn", json={"note": "Customer confirmed the visit"})
check("overturning a strike lifts the suspension, and they're told",
      r.status_code == 200 and notices(SITA_USER)[-1][1:3] == (
          "Your suspension is lifted", "A strike was overturned, so you can get new jobs again. Go online when you're ready.")
      and emails[-1][1] == "Your suspension is lifted", notices(SITA_USER)[-1])

r = client.post(f"/admin/partners/{SITA}/deactivate", json={"reason": "Repeated no-shows."})
check("deactivation is emailed as well",
      r.status_code == 200 and notices(SITA_USER)[-1][1] == "Your partner account is deactivated"
      and emails[-1][1] == "Your partner account is deactivated" and "Reason: Repeated no-shows." in emails[-1][2],
      (notices(SITA_USER)[-1], emails[-1]))
r = client.post(f"/admin/partners/{SITA}/reactivate")
check("...and so is reactivation", r.status_code == 200 and emails[-1][1] == "Your partner account is active again",
      emails[-1])

with TestSession() as s:
    s.query(User).filter(User.id == SITA_USER).update({User.notifications_enabled: False})
    s.commit()
told, sent = len(notices(SITA_USER)), len(emails)
client.post(f"/admin/partners/{SITA}/deactivate", json={"reason": "Testing the switch"})
check("a partner who switched notifications off isn't sent any",
      len(notices(SITA_USER)) == told and len(emails) == sent, (notices(SITA_USER)[-1], emails[-1]))

messaging.email_configured, messaging.email_sender = real_configured, real_sender

# ---------- Staff add a partner ----------
import app.sign_ins as sign_ins

NEW_PARTNER = {
    "name": "  Nina   Kumar ", "email": "Nina.Partner@Example.com", "phone": "+91 98400 12345",
    "experience_years": 4, "service_radius_km": 10,
    "services": [{"service_id": str(PLUMBING_ID), "price_override": 450}],
}


def partner_rows(email):
    with TestSession() as s:
        return s.query(User).filter(User.email == email).count()


as_user("support-uid")
r = client.post("/admin/partners", json=NEW_PARTNER)
check("support can't add a partner (403)", r.status_code == 403, r.status_code)
as_user("viewer-uid")
r = client.post("/admin/partners", json=NEW_PARTNER)
check("nor can a viewer (403)", r.status_code == 403, r.status_code)

as_user("owner-uid")
r = client.post("/admin/partners", json=NEW_PARTNER)
check("adding a partner needs Firebase to make the login (503, nothing saved)",
      r.status_code == 503 and "FIREBASE_SERVICE_ACCOUNT" in r.json()["detail"]
      and partner_rows("nina.partner@example.com") == 0, r.text)

made, removed = [], []
real_create, real_delete = sign_ins.create_password_login, sign_ins.delete_login


def fake_create(email, name):
    made.append((email, name))
    return f"made-uid-{len(made)}"


sign_ins.create_password_login = fake_create
sign_ins.delete_login = lambda uid: removed.append(uid) or True

for label, change in (
    ("a phone number that isn't a mobile", {"phone": "12345"}),
    ("a travel distance the app doesn't offer", {"service_radius_km": 7}),
    ("the same service twice", {"services": NEW_PARTNER["services"] * 2}),
    ("a price of nothing", {"services": [{"service_id": str(PLUMBING_ID), "price_override": 0}]}),
    ("a one-letter name", {"name": " N "}),
):
    r = client.post("/admin/partners", json={**NEW_PARTNER, **change})
    check(f"refuses {label} (422)", r.status_code == 422, r.status_code)

r = client.post("/admin/partners", json={**NEW_PARTNER, "email": "MEENA@example.com"})
check("refuses an email an account already uses, whatever its case (409)",
      r.status_code == 409 and not made, r.text)
with TestSession() as s:
    s.add(StaffMember(email="recruiter@gigezee.in", role="OPERATIONS", added_by="owner@gigezee.in"))
    s.commit()
r = client.post("/admin/partners", json={**NEW_PARTNER, "email": "Recruiter@gigezee.in"})
check("refuses the email of a staff member who has no account yet (409)", r.status_code == 409 and "staff" in r.json()["detail"], r.text)
r = client.post("/admin/partners", json={**NEW_PARTNER, "email": "ghost@gigezee.in"})
check("...even an owner's that has no account yet (409)", r.status_code == 409 and not made, r.text)
r = client.post("/admin/partners", json={**NEW_PARTNER, "services": [{"service_id": str(CHILD_CARE_ID)}]})
check("refuses a police-only service for a partner with no approved certificate (409)",
      r.status_code == 409 and "police" in r.json()["detail"] and not made, r.text)
r = client.post("/admin/partners", json={**NEW_PARTNER, "services": [{"service_id": str(uuid.uuid4())}]})
check("refuses a service that doesn't exist (404)", r.status_code == 404 and not made, r.text)

r = client.post("/admin/partners", json=NEW_PARTNER)
body = r.json()
check("an owner adds a partner", r.status_code == 201 and body["services"] == [PLUMBING_TITLE], r.text)
check("...making one login for the lower-case email and tidied name",
      made == [("nina.partner@example.com", "Nina Kumar")], made)
NINA = body.get("id")

with TestSession() as s:
    nina_u = s.query(User).filter(User.email == "nina.partner@example.com").one()
    nina = s.query(Partner).filter(Partner.user_id == nina_u.id).one()
    offers = s.query(PartnerService).filter(PartnerService.partner_id == nina.id).all()
    check("...as a partner account on that login",
          nina_u.role == "PARTNER" and nina_u.firebase_uid == "made-uid-1" and nina_u.phone == "9840012345"
          and nina_u.sign_in_provider == "password" and not nina_u.email_verified, vars(nina_u))
    check("...with experience and travel distance, and no ticks yet",
          nina.experience_years == 4 and nina.service_radius_km == 10 and not nina.is_verified
          and nina.id_check_status == "NOT_SUBMITTED" and nina.police_verification_status == "NOT_SUBMITTED"
          and not nina.is_online, vars(nina))
    check("...offering plumbing at their own price",
          [(o.service_id, o.price_override, o.experience_years, o.is_active) for o in offers]
          == [(PLUMBING_ID, 450, 4, True)], offers)

added = audit_actions("partner.create")
check("...in the audit trail", added and added[-1].target_id == str(NINA) and added[-1].staff_role == "OWNER"
      and added[-1].details["services"] == [PLUMBING_TITLE], added and added[-1].summary)

r = client.get("/admin/partners?q=nina.partner")
check("...and in the partner list", r.json()["total"] == 1 and r.json()["items"][0]["id"] == NINA, r.text[:300])

r = client.post("/admin/partners", json=NEW_PARTNER)
check("adding them twice (409)", r.status_code == 409 and len(made) == 1, r.text)

r = client.post(f"/partners/{NINA}/id-documents/aadhaar",
                files={"file": ("aadhaar.pdf", b"%PDF-1.4\n" + b"0" * 200, "application/pdf")})
check("staff upload the new partner's documents", r.status_code == 200, r.text)
uploaded = audit_actions("document.upload")
check("...and the upload is recorded", uploaded and uploaded[-1].target_id == str(NINA), uploaded)

with_token("made-uid-1", "nina.partner@example.com", provider="password")
r = client.post("/users/sync", json={"firebase_uid": "made-uid-1", "name": "Nina Kumar",
                                     "email": "nina.partner@example.com", "role": "PARTNER"})
check("the partner's first log-in finds the account staff made",
      r.status_code == 200 and r.json()["id"] == body["user_id"] and r.json()["role"] == "PARTNER", r.text)
with TestSession() as s:
    check("...without making a second partner profile",
          s.query(Partner).filter(Partner.user_id == uuid.UUID(body["user_id"])).count() == 1)
r = client.post(f"/partners/{NINA}/id-documents/pan",
                files={"file": ("pan.pdf", b"%PDF-1.4\n" + b"0" * 200, "application/pdf")})
check("...and their own upload isn't put in the staff audit trail",
      r.status_code == 200 and len(audit_actions("document.upload")) == len(uploaded), r.text)


def racing_create(email, name):
    # Someone signs up with the same email while the login is being made
    with TestSession() as s:
        s.add(User(id=uuid.uuid4(), firebase_uid="racer-uid", name="Racer", email=email, role="MEMBER"))
        s.commit()
    return "made-uid-race"


as_user("owner-uid")
sign_ins.create_password_login = racing_create
r = client.post("/admin/partners", json={**NEW_PARTNER, "email": "race@example.com"})
check("a clash while saving is a 409, and the unused login is removed",
      r.status_code == 409 and removed == ["made-uid-race"], (r.status_code, removed))

sign_ins.create_password_login = lambda email, name: (_ for _ in ()).throw(
    sign_ins.LoginNotCreated("This email already has a GigEzee login.", status_code=409))
r = client.post("/admin/partners", json={**NEW_PARTNER, "email": "has.login@example.com"})
check("an email Firebase already has a login for (409, nothing saved)",
      r.status_code == 409 and "already has" in r.json()["detail"] and partner_rows("has.login@example.com") == 0,
      r.text)

sign_ins.create_password_login, sign_ins.delete_login = real_create, real_delete

print(f"\n{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
