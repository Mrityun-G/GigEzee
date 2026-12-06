"""The real GigEzee API, on a LOCAL Postgres, for load tests.

    DATABASE_URL=postgresql://postgres:@127.0.0.1:5432/gigezee_load \
    LOAD_MANIFEST=/tmp/load.json  .venv/Scripts/python tests/load_server.py

What is real: every router, the middleware (request guard, rate limits,
CORS), the startup migrations, the connection pool and the queries.
What is not: Firebase sign-in. A request signs in with
"Authorization: Bearer loadtest-<uid>" instead, so thousands of simulated
users don't need Firebase accounts. Firebase, Razorpay, Supabase Storage,
SMS and email are switched off (GIGEZEE_NO_LIVE_SERVICES).

It refuses to start unless DATABASE_URL points at this machine: a load
test must never run against the live Supabase database.

It seeds LOAD_CUSTOMERS customers (each with one booking) and
LOAD_PARTNERS partners, and writes what the load client needs (users,
order ids, this process's id) to LOAD_MANIFEST.
"""
import hashlib
import json
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

DATABASE_URL = os.environ.get("DATABASE_URL", "")

if urlparse(DATABASE_URL).hostname not in ("127.0.0.1", "localhost", "::1"):
    sys.exit("load_server.py runs only against a local database (DATABASE_URL must be 127.0.0.1/localhost)")

os.environ["GIGEZEE_NO_LIVE_SERVICES"] = "1"
os.environ.setdefault("GIGEZEE_SECRET_KEY", "load-test-secret-key-not-for-production-000000")

import uvicorn
from fastapi import Depends, Header, HTTPException

from app.main import app
from app.auth import current_firebase_claims, current_firebase_uid
from app.database import SessionLocal
from app.models.booking import Booking
from app.models.booking_detail import BookingDetail
from app.models.partner import Partner
from app.models.partner_service import PartnerService
from app.models.service import Service
from app.models.user import User

PREFIX = "Bearer loadtest-"
CUSTOMERS = int(os.getenv("LOAD_CUSTOMERS", "1000"))
PARTNERS = int(os.getenv("LOAD_PARTNERS", "60"))
CENTRE = (12.9716, 77.5946)


def load_claims(authorization: Optional[str] = Header(default=None)) -> dict:
    if not authorization or not authorization.startswith(PREFIX):
        raise HTTPException(status_code=401, detail="Please sign in first")

    uid = authorization[len(PREFIX):]
    return {"sub": uid, "email": f"{uid}@load.test", "email_verified": True,
            "firebase": {"sign_in_provider": "password"}}


app.dependency_overrides[current_firebase_claims] = load_claims
app.dependency_overrides[current_firebase_uid] = lambda claims=Depends(load_claims): claims["sub"]


def customer_uid(i: int) -> str:
    # The rate limiter counts a signed-in caller by the end of their token
    # (a real Firebase token ends in its unique signature), so each test
    # user's token must end differently too
    return f"loadcust{i:05d}-{hashlib.sha256(str(i).encode()).hexdigest()[:24]}"


def seed() -> dict:
    with SessionLocal() as db:
        services = db.query(Service).filter(Service.is_active.is_(True)).all()
        plumbing = min((s for s in services if (s.price or 0) > 100), key=lambda s: s.price)

        partners = db.query(Partner).join(User, User.id == Partner.user_id).filter(
            User.firebase_uid.like("loadpartner%")).all()

        for i in range(len(partners), PARTNERS):
            user = User(firebase_uid=f"loadpartner{i:04d}", name=f"Load Partner {i}", email=f"lp{i}@load.test",
                        role="PARTNER", phone=f"+9188{i:08d}", email_verified=True)
            db.add(user)
            db.flush()
            partner = Partner(user_id=user.id, experience_years=4, hourly_rate=0.0, is_online=True, is_verified=True,
                              id_check_status="VERIFIED", latitude=CENTRE[0] + (i % 10) * 0.004,
                              longitude=CENTRE[1] + (i // 10) * 0.004)
            db.add(partner)
            db.flush()

            for service in services:
                db.add(PartnerService(partner_id=partner.id, service_id=service.id, is_active=True, experience_years=4))

            partners.append(partner)

        # Online with the app open, as partners are when customers look
        # (run with GIGEZEE_PARTNER_PRESENCE_MINUTES long enough for the test)
        for partner in partners:
            partner.is_online = True
            partner.last_seen_at = datetime.utcnow()

        db.commit()

        existing = {uid for (uid,) in db.query(User.firebase_uid).filter(User.firebase_uid.like("loadcust%"))}
        people = []

        for i in range(CUSTOMERS):
            uid = customer_uid(i)
            order_id = f"load-ord-{i:05d}"
            partner = partners[i % len(partners)]

            if uid not in existing:
                user = User(firebase_uid=uid, name=f"Load Customer {i}", email=f"lc{i}@load.test", role="MEMBER",
                            phone=f"+9177{i:08d}", email_verified=True)
                db.add(user)
                db.flush()
                total = float(plumbing.price) + 20
                booking = Booking(user_id=user.id, partner_id=partner.id, service_id=plumbing.id, status="PENDING",
                                  booking_time=datetime.utcnow() + timedelta(days=1),
                                  address=f"{i} Load Street", latitude=CENTRE[0], longitude=CENTRE[1],
                                  total_amount=total)
                db.add(booking)
                db.flush()
                db.add(BookingDetail(booking_id=booking.id, firebase_order_id=order_id, base_amount=total))
            else:
                user = db.query(User).filter(User.firebase_uid == uid).one()

            people.append({"uid": uid, "customer_id": str(user.id), "order_id": order_id,
                           "partner_id": str(partner.id), "service_id": str(plumbing.id),
                           "total": float(plumbing.price) + 20})

            if i % 200 == 199:
                db.commit()

        db.commit()

    return {"pid": os.getpid(), "customers": people, "lat": CENTRE[0], "lng": CENTRE[1]}


if __name__ == "__main__":
    manifest = seed()
    Path(os.environ.get("LOAD_MANIFEST", "load-manifest.json")).write_text(json.dumps(manifest))
    print(f"LOAD_SERVER_READY pid={manifest['pid']} customers={len(manifest['customers'])}", flush=True)
    uvicorn.run(app, host="127.0.0.1", port=int(os.getenv("LOAD_PORT", "8099")), log_level="warning",
                access_log=False)
