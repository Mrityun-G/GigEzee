"""Tests for sending a job to every nearby online partner, first to accept
gets it: who is offered it, that only one can win, what each side can see
before then, and how a request ends when nobody takes it.

Throwaway in-memory SQLite; the live database is a dictionary. Set
GIGEZEE_TEST_DATABASE_URL to a local Postgres to also race real accepts
(its schema is wiped). Run with: npm test (from the project folder)
"""
import json
import logging
import os
import sys
import threading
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


from fastapi import Depends, FastAPI, Header
from fastapi.testclient import TestClient

import app.app_config as app_config
import app.models  # noqa: F401  (every table)
from app import admin_sessions, authz, job_requests, messaging
from app.auth import current_firebase_uid
from app.models.staff import AdminAuditLog
from app.database import Base, get_db
from app.models.booking import Booking
from app.models.booking_detail import BookingDetail, BookingRecipient
from app.models.job_request import JobOffer, JobRequest
from app.models.notification import Notification
from app.models.partner import Partner
from app.models.partner_service import PartnerService
from app.models.service import Service
from app.models.user import User
from app.routers import (
    admin_job_requests as staff_r, booking_sync as sync_r, job_requests as requests_r, me as me_r, user as user_r,
)

PG_URL = os.getenv("GIGEZEE_TEST_DATABASE_URL")

if PG_URL:
    from sqlalchemy.engine import make_url
    from app.schema_upgrade import apply_marketplace_migration, create_original_tables

    if make_url(PG_URL).host not in ("localhost", "127.0.0.1"):
        sys.exit("GIGEZEE_TEST_DATABASE_URL must be a local database: its schema is wiped.")

    engine = create_engine(PG_URL, pool_size=20)
    with engine.begin() as conn:
        conn.exec_driver_sql("DROP SCHEMA public CASCADE")
        conn.exec_driver_sql("CREATE SCHEMA public")
    create_original_tables(engine)
    apply_marketplace_migration(engine)
else:
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})

    @event.listens_for(engine, "connect")
    def _pg_funcs(conn, _):
        conn.create_function("greatest", -1, lambda *a: max(x for x in a if x is not None))
        conn.create_function("timezone", 2, lambda tz, ts: ts)
        conn.create_function("make_interval", -1, lambda *a: 0)

    Base.metadata.create_all(engine)

TestSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

# Settings stay at their defaults unless a test changes one
OVERRIDES = {}


def fake_setting(key):
    return OVERRIDES.get(key, float(app_config.SETTINGS[key]["default"]))


for module in (job_requests, requests_r, sync_r):
    module.setting = fake_setting
app_config.setting = fake_setting

# The live database: a flat {path: value}, written by multi-path updates
logging.disable(logging.CRITICAL)
LIVE = {}
LIVE_DOWN = False


def fake_publish(changes):
    if LIVE_DOWN:
        raise ConnectionError("live database is down")

    for path, value in changes.items():
        parts = path.split("/")
        node = LIVE
        for part in parts[:-1]:
            node = node.setdefault(part, {})
        node[parts[-1]] = json.loads(json.dumps(value))


job_requests.publish = fake_publish
requests_r.live_orders_available = lambda: True

api = FastAPI()
for router in (requests_r.router, sync_r.router, user_r.router, staff_r.router, me_r.router):
    api.include_router(router)


def _db():
    session = TestSession()
    try:
        yield session
    finally:
        session.close()


def _uid(x_uid: str = Header()):
    return x_uid


api.dependency_overrides[get_db] = _db
api.dependency_overrides[current_firebase_uid] = _uid
client = TestClient(api)

passed = failed = 0


def check(name, cond, info=""):
    global passed, failed
    if cond:
        passed += 1
        print("PASS", name)
    else:
        failed += 1
        print("FAIL", name, "|", info)


def post(uid, path, body=None):
    return client.post(path, json=body or {}, headers={"x-uid": uid})


# ---------- the world ----------
HOME = (12.9010, 80.2279)            # Sholinganallur, Chennai
KM = 1 / 111.0                       # one km of latitude


def at(km):
    return (HOME[0] + km * KM, HOME[1])


db = TestSession()

plumbing = Service(id=uuid.uuid4(), title="Plumbing & Repair", description="Taps, leaks and pipes",
                   category="Plumbing & Repair", price=300.0, duration_minutes=60, is_active=True)
childcare = Service(id=uuid.uuid4(), title="Child Care", description="Sitters", category="Child Care",
                    tag="CARE", price=200.0, duration_minutes=60, is_active=True, requires_police_verification=True)
painting = Service(id=uuid.uuid4(), title="Painting", description="Walls", category="Painting",
                   price=900.0, is_active=True)
retired = Service(id=uuid.uuid4(), title="Retired", category="Retired", price=1.0, is_active=False)
db.add_all([plumbing, childcare, painting, retired])
PLUMBING, CHILDCARE, PAINTING, RETIRED = (s.id for s in (plumbing, childcare, painting, retired))


def add_user(uid, name, phone="9876543210", role="MEMBER"):
    user = User(id=uuid.uuid4(), name=name, email=f"{uid}@example.com", phone=phone, firebase_uid=uid, role=role)
    db.add(user)
    db.flush()
    return user


def add_partner(uid, km, services=(PLUMBING,), **fields):
    user = add_user(uid, f"{uid.title()} Partner", phone="9000000001", role="PARTNER")
    lat, lng = at(km)
    values = {"is_online": True, "last_seen_at": datetime.utcnow(), "service_radius_km": 15,
              "latitude": lat, "longitude": lng, "vehicle": "Scooter", **fields}
    partner = Partner(id=uuid.uuid4(), user_id=user.id, **values)
    db.add(partner)
    db.flush()
    for service_id in services:
        db.add(PartnerService(id=uuid.uuid4(), partner_id=partner.id, service_id=service_id, is_active=True,
                              experience_years=2, price_override=999.0))
    return partner.id


customer = add_user("customer", "Asha Kumar")
add_user("other", "Other Customer")
add_user("no-phone", "No Phone", phone=None)
CUSTOMER = customer.id

near = add_partner("near", 0.4)
mid = add_partner("mid", 4.8, services=(PLUMBING, CHILDCARE), police_verification_status="VERIFIED")
far = add_partner("far", 5.3)
short = add_partner("short", 4.0, service_radius_km=3)
offline = add_partner("offline", 0.5, is_online=False)
closed_app = add_partner("closed", 0.5, last_seen_at=datetime.utcnow() - timedelta(minutes=30))
suspended = add_partner("suspended", 0.5, suspended_until=datetime.utcnow() + timedelta(days=1))
painter = add_partner("painter", 0.5, services=(PAINTING,))
no_place = add_partner("noplace", 0.5, latitude=None, longitude=None)
unchecked = add_partner("unchecked", 0.6, services=(CHILDCARE,))
db.commit()

# Tomorrow at 10:00 in India
_india = datetime.utcnow() + timedelta(hours=5, minutes=30)
TEN = (_india + timedelta(days=1)).replace(hour=10, minute=0, second=0, microsecond=0) - timedelta(hours=5, minutes=30)


def ms(value):
    return int((value - datetime(1970, 1, 1)).total_seconds() * 1000)


def body(service=PLUMBING, total=320.0, when=TEN, **extra):
    return {"service_id": str(service), "latitude": HOME[0], "longitude": HOME[1],
            "area": "Sholinganallur, Chennai", "scheduled_at": ms(when),
            "scheduled_label": "Tomorrow, 10:00 AM", "expected_total": total, **extra}


def ask(uid="customer", **kwargs):
    """Send a request that must work; its order id."""
    r = post(uid, "/job-requests", body(**kwargs))
    assert r.status_code == 200, r.text
    return r.json()["order"]["orderId"]


def offered(order_id):
    return {pid for pid, offers in LIVE.get("bookingRequests", {}).items() if order_id in offers}


def offer(partner_id, order_id):
    return LIVE["bookingRequests"][str(partner_id)][order_id]


def row(order_id):
    db.expire_all()
    return db.get(JobRequest, order_id)


def bookings(order_id):
    db.expire_all()
    return (db.query(Booking).join(BookingDetail, BookingDetail.booking_id == Booking.id)
            .filter(BookingDetail.firebase_order_id == order_id).all())


def clear_history():
    """Forget earlier requests and jobs, so limits and clashes start again."""
    db.query(Booking).update({Booking.created_at: datetime.utcnow() - timedelta(days=2), Booking.status: "CANCELLED"})
    db.query(JobRequest).update({JobRequest.created_at: datetime.utcnow() - timedelta(days=2)})
    db.commit()


print("\n--- who is offered the job ---")
r = post("customer", "/job-requests", body())
first = r.json()["order"]["orderId"]
got = offered(first)
check("a request is sent", r.status_code == 200 and r.json()["partners_notified"] == 2, r.text)
check("every online partner within 5 km gets it", {str(near), str(mid)} == got, got)
check("5.3 km away does not, even with a 15 km radius", str(far) not in got)
check("a partner who only travels 3 km is not sent a job 4 km away", str(short) not in got)
check("offline, closed app, suspended, no location, other trades: not sent",
      not got & {str(p) for p in (offline, closed_app, suspended, no_place, painter)})
notes = db.query(Notification).filter(Notification.target == "partner").all()
check("each one gets a notification", len(notes) == 2 and notes[0].title == "New job nearby", [n.title for n in notes])
check("no booking exists until somebody accepts", bookings(first) == [])

print("\n--- what each side sees before anyone accepts ---")
order = LIVE["orders"][first]
card = offer(near, first)
check("the customer's order names no partner", "partnerId" not in order and "helperName" not in order)
check("...and belongs to the customer's sign-in", order["customerUid"] == "customer")
check("it is priced from the catalog, not a partner's own price",
      order["servicePrice"] == 300 and order["totalAmount"] == 320 and card["servicePrice"] == 300)
check("a partner sees the job, distance, area and time",
      card["serviceTitle"] == "Plumbing & Repair" and card["serviceDescription"] == "Taps, leaks and pipes"
      and card["distance"] == "0.4 km" and card["area"] == "Sholinganallur, Chennai"
      and card["scheduledAt"] == ms(TEN), card)
check("...but no phone number, full name or position",
      "9876543210" not in json.dumps(card) and card["customerName"] == "Asha"
      and "customerLat" not in card and str(HOME[0]) not in json.dumps(card), card)

print("\n--- the first to accept gets it ---")
r = post("far", f"/job-requests/{first}/accept")
check("a partner it wasn't sent to can't take it", r.status_code == 404, r.text)
r = post("other", f"/job-requests/{first}/accept")
check("a customer can't take it", r.status_code == 404, r.text)
r = post("mid", f"/job-requests/{first}/accept")
check("the first partner to accept gets the job", r.status_code == 200, r.text)
r = post("near", f"/job-requests/{first}/accept")
check("the second is told somebody was faster", r.status_code == 409 and "Another partner" in r.text, r.text)
r = post("mid", f"/job-requests/{first}/accept")
check("a repeated tap by the winner is fine", r.status_code == 200, r.text)
made = bookings(first)
check("there is exactly one booking, with the winner",
      len(made) == 1 and made[0].partner_id == mid and made[0].user_id == CUSTOMER and made[0].status == "ACCEPTED",
      [(b.partner_id, b.status) for b in made])
check("...at the price and time the customer agreed to",
      made[0].total_amount == 320 and made[0].booking_time == TEN, (made[0].total_amount, made[0].booking_time))
order = LIVE["orders"][first]
check("the customer is linked to the winner",
      order["partnerId"] == str(mid) and order["helperName"] == "Mid Partner" and order["helperPhone"] == "9000000001"
      and order["bookingStatus"] == "ACCEPTED" and order["currentStep"] == 3, order)
check("the winner's offer says accepted, the other says taken",
      offer(mid, first)["status"] == "ACCEPTED" and offer(near, first)["status"] == "TAKEN")
check("the request keeps no copy of the customer's details", row(first).live_order is None)

sync = {"firebase_order_id": first, "customer_id": str(CUSTOMER), "partner_id": str(near),
        "service_id": str(PLUMBING), "booking_status": "ACCEPTED", "current_step": 3, "total_amount": 1}
r = post("customer", "/bookings/sync", sync)
check("the customer's phone can't change the partner or the price afterwards",
      r.status_code == 200 and bookings(first)[0].partner_id == mid and bookings(first)[0].total_amount == 320, r.text)
r = post("near", "/bookings/sync", sync)
check("the partner who lost can't touch the booking", r.status_code == 403, r.text)
r = post("customer", f"/job-requests/{first}/cancel")
check("a request can't be cancelled once accepted", r.status_code == 409, r.text)

print("\n--- busy partners ---")
second = ask()
check("a partner with a job at that hour isn't offered another", offered(second) == {str(near)}, offered(second))
post("customer", f"/job-requests/{second}/cancel")
third = ask(when=TEN + timedelta(hours=2))
check("...but is at a different hour", offered(third) == {str(near), str(mid)}, offered(third))
db.query(Booking).filter(Booking.partner_id == mid).update({Booking.booking_time: TEN + timedelta(hours=2)})
db.commit()
r = post("mid", f"/job-requests/{third}/accept")
check("a clash that appeared meanwhile is caught on accepting", r.status_code == 409 and "already have a job" in r.text, r.text)
check("...and the job is still open for the others", row(third).status == "OPEN")

print("\n--- cancelling, declining, running out of time ---")
r = post("other", f"/job-requests/{third}/cancel")
check("nobody else can cancel it", r.status_code == 404, r.text)
r = post("customer", f"/job-requests/{third}/cancel")
check("the customer can cancel while it is waiting", r.status_code == 200 and r.json()["status"] == "WITHDRAWN", r.text)
check("...which closes every offer",
      offer(near, third)["status"] == "WITHDRAWN" and offer(mid, third)["status"] == "WITHDRAWN"
      and LIVE["orders"][third]["bookingStatus"] == "WITHDRAWN")
r = post("near", f"/job-requests/{third}/accept")
check("a cancelled job can't be accepted", r.status_code == 409 and "cancelled" in r.text, r.text)

clear_history()
fourth = ask()
r = post("near", f"/job-requests/{fourth}/decline")
check("one partner saying no keeps it open for the rest",
      r.status_code == 200 and row(fourth).status == "OPEN" and offer(near, fourth)["status"] == "DECLINED"
      and offer(mid, fourth)["status"] == "PENDING" and LIVE["orders"][fourth]["bookingStatus"] == "PENDING", r.text)
r = post("mid", f"/job-requests/{fourth}/decline")
check("when all have said no it goes to GigEzee staff at once, and the customer keeps waiting",
      row(fourth).status == "ARRANGING" and LIVE["orders"][fourth]["bookingStatus"] == "PENDING"
      and LIVE["orders"][fourth]["arranging"] is True, r.text)
post("customer", f"/job-requests/{fourth}/cancel")
check("...and can still cancel", row(fourth).status == "WITHDRAWN" and row(fourth).live_order is None)

fifth = ask()
r = post("customer", f"/job-requests/{fifth}/expire")
check("a phone with a fast clock can't end it early", r.json()["status"] == "OPEN", r.text)
r = post("customer", "/job-requests", body())
check("a second request waits for the first", r.status_code == 409 and "already have a request" in r.text, r.text)
r = client.request("DELETE", "/users/me", headers={"x-uid": "customer"})
check("an account with a request out can't be deleted", r.status_code == 409, r.text)
db.get(JobRequest, fifth).expires_at = datetime.utcnow() - timedelta(minutes=2)
db.commit()
r = post("near", f"/job-requests/{fifth}/accept")
check("too late to accept", r.status_code == 409 and "expired" in r.text, r.text)
check("...and staff have it instead", row(fifth).status == "ARRANGING" and LIVE["orders"][fifth]["arranging"] is True
      and offer(mid, fifth)["status"] == "EXPIRED")
r = post("near", f"/job-requests/{fifth}/accept")
check("...so a partner can't take it by themselves any more", r.status_code == 409, r.text)
post("customer", f"/job-requests/{fifth}/cancel")

sixth = ask()
db.get(JobRequest, sixth).expires_at = datetime.utcnow() - timedelta(minutes=2)
db.commit()
sweep = TestSession()
check("the server hands over one whose customer left",
      job_requests.close_overdue(sweep) == 1 and row(sixth).status == "ARRANGING")
check("...and leaves it with staff until well after the visit time",
      job_requests.close_overdue(sweep) == 0 and row(sixth).expires_at == TEN + timedelta(hours=2), row(sixth).expires_at)
db.get(JobRequest, sixth).expires_at = datetime.utcnow() - timedelta(minutes=2)
db.commit()
check("...then ends it and tells the customer",
      job_requests.close_overdue(sweep) == 1 and row(sixth).status == "EXPIRED"
      and LIVE["orders"][sixth]["bookingStatus"] == "EXPIRED"
      and db.query(Notification).filter(Notification.title == "No partner available").count() == 1)
sweep.close()

print("\n--- requests that are refused ---")
clear_history()
r = post("customer", "/job-requests", body(total=100.0))
check("a changed or tampered price is refused", r.status_code == 409 and "price" in r.text, r.text)
r = post("no-phone", "/job-requests", body())
check("a customer without a phone number can't book", r.status_code == 409 and "mobile number" in r.text, r.text)
r = post("customer", "/job-requests", body(service=RETIRED, total=21.0))
check("a retired job can't be booked", r.status_code == 404, r.text)
r = post("customer", "/job-requests", body(when=TEN - timedelta(days=3)))
check("nor a time in the past", r.status_code == 422, r.text)
r = post("near", "/job-requests", body())
check("a partner is never offered their own request",
      r.status_code == 200 and offered(r.json()["order"]["orderId"]) == {str(mid)}, r.text)
post("near", f"/job-requests/{r.json()['order']['orderId']}/cancel")
OVERRIDES["max_bookings_per_hour"] = 2
for _ in range(2):
    post("customer", f"/job-requests/{ask()}/cancel")
r = post("customer", "/job-requests", body())
check("cancelled requests count towards the hourly limit", r.status_code == 429, r.text)
OVERRIDES.clear()

print("\n--- child care, booked for a child ---")
clear_history()
child = {"relation": "CHILD", "name": "Meena", "age": 6, "phone": "9123456789",
         "address": "12 Gandhi Street, Adyar", "notes": "Allergic to nuts"}
seventh = ask(service=CHILDCARE, total=620.0, duration_minutes=180, booked_for=child)
card = offer(mid, seventh)
check("only police-verified partners are offered child care", offered(seventh) == {str(mid)}, offered(seventh))
check("hours are priced pro rata", card["servicePrice"] == 600 and LIVE["orders"][seventh]["totalAmount"] == 620)
check("the child's name, address and notes stay hidden until accepted",
      not any(word in json.dumps(card) for word in ("Meena", "Gandhi", "nuts", "9123456789"))
      and card["bookedFor"] == {"relation": "CHILD", "age": 6}, card)
r = post("mid", f"/job-requests/{seventh}/accept")
made = bookings(seventh)[0]
person = db.get(BookingRecipient, made.id)
check("...and are on the booking afterwards",
      r.status_code == 200 and person.name == "Meena" and made.address == "12 Gandhi Street, Adyar"
      and db.get(BookingDetail, made.id).duration_minutes == 180, r.text)
clear_history()
eighth = ask(booked_for=child)
check("any job for a child needs a police-verified partner", offered(eighth) == {str(mid)}, offered(eighth))
post("customer", f"/job-requests/{eighth}/cancel")

print("\n--- working hours ---")
partner = db.get(Partner, near)
partner.working_hours = {day: {"start": "12:00", "end": "18:00"} for day in ("mon", "tue", "wed", "thu", "fri", "sat", "sun")}
db.commit()
ninth = ask()
check("not offered outside their hours", offered(ninth) == {str(mid)}, offered(ninth))
post("customer", f"/job-requests/{ninth}/cancel")
tenth = ask(when=TEN + timedelta(hours=2))
check("offered inside them", str(near) in offered(tenth), offered(tenth))
post("customer", f"/job-requests/{tenth}/cancel")
db.get(Partner, near).days_off = [(_india + timedelta(days=1)).date().isoformat()]
db.commit()
eleventh = ask(when=TEN + timedelta(hours=2))
check("not offered on a day off", str(near) not in offered(eleventh))
post("customer", f"/job-requests/{eleventh}/cancel")
db.query(Partner).filter(Partner.id == near).update({"working_hours": None, "days_off": None})
db.commit()

print("\n--- when the live database is down ---")
clear_history()
LIVE_DOWN = True
r = post("customer", "/job-requests", body())
check("sending fails with a clear message", r.status_code == 503, r.text)
LIVE_DOWN = False
twelfth = ask()
check("...and doesn't block trying again", bool(twelfth))
LIVE_DOWN = True
r = post("near", f"/job-requests/{twelfth}/accept")
check("accepting fails as a whole: no booking, still open",
      r.status_code == 503 and bookings(twelfth) == [] and row(twelfth).status == "OPEN", r.text)
LIVE_DOWN = False
r = post("near", f"/job-requests/{twelfth}/accept")
check("...and works on the next tap", r.status_code == 200 and len(bookings(twelfth)) == 1, r.text)

print("\n--- nobody nearby: GigEzee staff link a partner farther away ---")
clear_history()
authz.ADMIN_EMAILS = {"boss@example.com"}
admin_sessions.REQUIRED = False
boss = add_user("boss", "Boss")
boss.email_verified = True
viewer = add_user("viewer", "Viewer")
wood = Service(id=uuid.uuid4(), title="Carpentry", description="Doors", category="Carpentry", price=400.0,
               duration_minutes=60, is_active=True)
db.add(wood)
db.flush()
WOOD = wood.id
hari = add_partner("hari", 7.0, services=(WOOD,), service_radius_km=5)
away = add_partner("away", 6.0, services=(WOOD,), is_online=False)
busy = add_partner("busy", 6.5, services=(WOOD,))
gone = add_partner("gone", 6.2, services=(WOOD,), deactivated_at=datetime.utcnow())
db.add(Booking(id=uuid.uuid4(), user_id=viewer.id, partner_id=busy, service_id=WOOD, status="ACCEPTED",
               booking_time=TEN, total_amount=1))
db.commit()

ALERTS = []
messaging.email_on = messaging.sms_on = lambda: True
messaging.email_sender = lambda to, subject, text: ALERTS.append((to, text))
messaging.sms_sender = lambda to, text: ALERTS.append((to, text)) or "SM1"


def staff_get(path, uid="boss"):
    return client.get(f"/admin/job-requests{path}", headers={"x-uid": uid})


r = post("customer", "/job-requests", body(service=WOOD, total=420.0))
job = r.json()["order"]["orderId"]
check("a request with nobody within 5 km is kept, not refused",
      r.status_code == 200 and r.json()["partners_notified"] == 0 and r.json()["order"]["arranging"] is True
      and row(job).status == "ARRANGING", r.text)
check("the admin is alerted by email and SMS, without the customer's details",
      {to for to, _ in ALERTS} == {"boss@example.com", "+919876543210"} and "Carpentry" in ALERTS[0][1]
      and "Asha" not in ALERTS[0][1], ALERTS)
r = client.get("/me/open-booking", headers={"x-uid": "customer"})
check("the customer finds it again on another phone", r.json()["firebase_order_id"] == job, r.text)
r = post("customer", f"/job-requests/{job}/expire")
check("the countdown doesn't end it", r.json()["status"] == "ARRANGING", r.text)
check("customers can't open the staff list", staff_get("", "customer").status_code == 403)
r = staff_get("")
check("staff see who is waiting", [i["id"] for i in r.json()["items"]] == [job]
      and r.json()["items"][0]["customer"]["name"] == "Asha Kumar", r.text)
r = staff_get(f"/{job}")
people = r.json()["partners"]
check("...and who is free: online first, busy and deactivated left out",
      [p["id"] for p in people] == [str(hari), str(away)], people)
check("...with the distance and phone number", people[0]["distance_km"] == 7.0 and people[0]["phone"] == "9000000001")
r = post("customer", f"/admin/job-requests/{job}/assign", {"partner_id": str(hari)})
check("a customer can't link anyone", r.status_code == 403, r.text)
r = post("boss", f"/admin/job-requests/{job}/assign", {"partner_id": str(busy)})
check("a busy partner can't be linked", r.status_code == 409 and "isn't free" in r.text, r.text)
r = post("boss", f"/admin/job-requests/{job}/assign", {"partner_id": str(painter)})
check("nor one who doesn't offer the job", r.status_code == 409, r.text)
LIVE_DOWN = True
r = post("boss", f"/admin/job-requests/{job}/assign", {"partner_id": str(hari)})
check("a failure changes nothing", r.status_code == 503 and bookings(job) == [] and row(job).status == "ARRANGING"
      and db.query(AdminAuditLog).count() == 0, r.text)
LIVE_DOWN = False
ALERTS.clear()
r = post("boss", f"/admin/job-requests/{job}/assign", {"partner_id": str(hari)})
made = bookings(job)
check("linking makes an accepted booking at the agreed price",
      r.status_code == 200 and len(made) == 1 and made[0].partner_id == hari and made[0].status == "ACCEPTED"
      and made[0].total_amount == 420, r.text)
order, card = LIVE["orders"][job], offer(hari, job)
check("the customer sees the partner", order["helperName"] == "Hari Partner" and order["bookingStatus"] == "ACCEPTED"
      and order["arranging"] is False and order["arrangedByStaff"] is True, order)
check("the partner gets the job without having to accept",
      card["status"] == "ACCEPTED" and card["arrangedByStaff"] is True and card["distance"] == "7.0 km", card)
titles = {n.title for n in db.query(Notification)}
check("both are told, in the app and by SMS",
      {"We found you a partner", "GigEzee arranged a job for you"} <= titles and len(ALERTS) == 2, ALERTS)
check("it is in the audit log", db.query(AdminAuditLog).filter(AdminAuditLog.action == "job_request.assign").count() == 1)
r = post("boss", f"/admin/job-requests/{job}/assign", {"partner_id": str(away)})
check("a second admin can't link somebody else", r.status_code == 409 and "already has a partner" in r.text, r.text)
check("nobody is left waiting", staff_get("").json()["items"] == [])

clear_history()
job = ask(service=WOOD, total=420.0, booked_for=child)
check("a job for a child lists only police-verified partners", staff_get(f"/{job}").json()["partners"] == [])
r = post("boss", f"/admin/job-requests/{job}/close", {"note": "Nobody free"})
check("staff can close it when nobody can go",
      r.json()["status"] == "EXPIRED" and LIVE["orders"][job]["bookingStatus"] == "EXPIRED"
      and row(job).live_order is None, r.text)

clear_history()
job = ask()
post("near", f"/job-requests/{job}/decline")
ALERTS.clear()
post("mid", f"/job-requests/{job}/decline")
post("mid", f"/job-requests/{job}/decline")
check("staff are alerted once when everyone nearby said no", len(ALERTS) == 2, ALERTS)
people = {p["id"]: p for p in staff_get(f"/{job}").json()["partners"]}
check("...and see who said no", people[str(near)]["answer"] == "DECLINED" and people[str(far)]["answer"] is None, people)
r = post("boss", f"/admin/job-requests/{job}/assign", {"partner_id": str(near)})
check("one who said no can still be linked after a call",
      r.status_code == 200 and offer(near, job)["status"] == "ACCEPTED" and len(bookings(job)) == 1, r.text)

if PG_URL:
    print("\n--- a real race on Postgres ---")
    racers = [f"racer{n}" for n in range(8)]
    for uid in racers:
        add_partner(uid, 1.0)
    db.commit()

    def race(calls):
        gate, answers = threading.Barrier(len(calls)), {}

        def go(uid, path):
            gate.wait()
            answers[uid] = post(uid, path).status_code

        threads = [threading.Thread(target=go, args=call) for call in calls]
        [t.start() for t in threads]
        [t.join() for t in threads]
        return answers

    clean = True
    for n in range(10):
        clear_history()
        job = ask()
        answers = race([(uid, f"/job-requests/{job}/accept") for uid in racers])
        winners = [uid for uid, code in answers.items() if code == 200]
        made = bookings(job)
        clean &= (sorted(answers.values()) == [200] + [409] * 7 and len(made) == 1
                  and LIVE["orders"][job]["partnerId"] == str(made[0].partner_id))
    check("8 partners tapping at once, 10 times: exactly one wins each time", clean, answers)

    clean = True
    for n in range(10):
        clear_history()
        job = ask()
        answers = race([("racer0", f"/job-requests/{job}/accept"), ("customer", f"/job-requests/{job}/cancel")])
        state = LIVE["orders"][job]["bookingStatus"]
        clean &= (sorted(answers.values()) == [200, 409] and len(bookings(job)) == (state == "ACCEPTED"))
    check("accept against cancel: one of them happens, never both", clean, answers)

db.close()
print()
print(f"{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
