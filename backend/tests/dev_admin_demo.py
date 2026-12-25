"""A local demo of the admin dashboard, with made-up data.

Runs the real admin API on a throwaway SQLite file filled with realistic
GigEzee activity (customers, partners, bookings, payments, complaints, AI
photos, emergencies, sign-ins), signed in as a demo owner. It never
connects to Supabase or Firebase.

    cd backend
    .venv\\Scripts\\python tests\\dev_admin_demo.py          (API on :8011)

    then, in the project folder:
    set VITE_ADMIN_DEMO=1 && set VITE_BACKEND_URL=http://127.0.0.1:8011 && npm run dev
    open http://localhost:5173/admin.html

The demo sign-in only works against this server: the dashboard's demo
switch exists in `npm run dev` only, and the real backend checks every
Firebase token.
"""
import os
import random
import struct
import sys
import tempfile
import uuid
import zlib
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import create_engine, event
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker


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
from app.models.payout import BookingPayout, PartnerPayoutAccount, PartnerWithdrawal
from app.models.photo import Photo
from app.models.review import Review
from app.models.service import Service
from app.models.staff import AdminAuditLog, StaffMember, UserSignIn
from app.models.user import User
from app.service_catalog import sync_service_catalog

# One file per port, so a second demo (e.g. GIGEZEE_DEMO_AS=customer) can run alongside
DB_FILE = Path(tempfile.gettempdir()) / f"gigezee-admin-demo-{os.getenv('GIGEZEE_DEMO_PORT', '8011')}.db"
DB_FILE.unlink(missing_ok=True)

engine = create_engine(f"sqlite:///{DB_FILE}", connect_args={"check_same_thread": False})


@event.listens_for(engine, "connect")
def _pg_funcs(conn, _):
    conn.create_function("greatest", -1, lambda *a: max(x for x in a if x is not None))
    conn.create_function("timezone", 2, lambda tz, ts: ts)
    conn.create_function("make_interval", -1, lambda *a: 0)


Base.metadata.create_all(engine)
Session = sessionmaker(bind=engine, autoflush=False, autocommit=False)

app_config.SessionLocal = Session


def _no_firebase():
    raise firebase_rtdb.FirebaseUnavailable("this is the offline demo")


firebase_rtdb._firebase_app = _no_firebase

OWNER_EMAIL = "owner@gigezee.in"
authz.ADMIN_EMAILS = {OWNER_EMAIL}

rng = random.Random(7)
now = datetime.utcnow().replace(microsecond=0)


def png(rgb, size=64):
    """A plain square PNG, standing in for a photo."""
    raw = b"".join(b"\x00" + bytes(rgb) * size for _ in range(size))

    def chunk(kind, data):
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


FIRST = ["Meena", "Arun", "Priya", "Karthik", "Divya", "Suresh", "Lakshmi", "Vijay", "Anitha", "Ramesh",
         "Kavya", "Prakash", "Sangeetha", "Manoj", "Deepa", "Ganesh", "Revathi", "Ashok", "Nithya", "Bala",
         "Shalini", "Senthil", "Pooja", "Harish", "Gayathri", "Mohan", "Swathi", "Raghav", "Keerthi", "Dinesh"]
LAST = ["Kumar", "Raman", "Iyer", "Natarajan", "Subramanian", "Pillai", "Reddy", "Gowda", "Rao", "Krishnan"]
AREAS = [("Anna Nagar", "600040", 13.0850, 80.2101), ("Adyar", "600020", 13.0012, 80.2565),
         ("T. Nagar", "600017", 13.0418, 80.2341), ("Velachery", "600042", 12.9791, 80.2185),
         ("Mylapore", "600004", 13.0368, 80.2676), ("Tambaram", "600045", 12.9249, 80.1000),
         ("Porur", "600116", 13.0352, 80.1580), ("Perambur", "600011", 13.1186, 80.2337)]


def person(db, uid, name, email, role="MEMBER", provider="google.com", phone=None, days_ago=40, verified=True):
    user = User(id=uuid.uuid4(), firebase_uid=uid, name=name, email=email, role=role, phone=phone,
                email_verified=verified, sign_in_provider=provider,
                created_at=now - timedelta(days=days_ago, hours=rng.randint(0, 20)),
                language=rng.choice(["en", "en", "en", "ta", "kn"]),
                last_sign_in_at=now - timedelta(hours=rng.randint(1, 300)) if provider else None)
    db.add(user)
    return user


with Session() as db:
    app_config.seed_app_config(db)
    sync_service_catalog(db)
    services = db.query(Service).filter(Service.is_active.is_(True)).order_by(Service.sort_order).all()

    owner = person(db, "demo-owner", "Demo Owner", OWNER_EMAIL, days_ago=60)
    db.add_all([
        StaffMember(email="finance@gigezee.in", role="FINANCE", name="Fay Finance", added_by=OWNER_EMAIL),
        StaffMember(email="support@gigezee.in", role="SUPPORT", name="Sam Support", added_by=OWNER_EMAIL),
        StaffMember(email="viewer@gigezee.in", role="VIEWER", name="Vik Viewer", added_by=OWNER_EMAIL),
    ])
    person(db, "finance-uid", "Fay Finance", "finance@gigezee.in", provider="password", days_ago=30)
    person(db, "support-uid", "Sam Support", "support@gigezee.in", days_ago=25)

    customers = []

    for index in range(36):
        name = f"{FIRST[index % len(FIRST)]} {LAST[index % len(LAST)]}"
        provider = "google.com" if index % 3 else "password"
        customers.append(person(
            db, f"cust-{index}", name, f"{name.split()[0].lower()}.{index}@example.com", provider=provider,
            phone=f"98{rng.randint(10000000, 99999999)}", days_ago=rng.randint(0, 44), verified=provider == "google.com" or index % 2 == 0,
        ))

    # Made before a phone number was compulsory
    customers[2].phone = customers[5].phone = None

    for index in range(4):
        last10 = f"9{rng.randint(100000000, 999999999)}"
        customers.append(person(
            db, f"phone:+91{last10}", f"Phone customer {last10[-4:]}", f"{last10}@phone.gigezee.invalid",
            provider=None, phone=f"+91{last10}", days_ago=rng.randint(1, 30),
        ))

    partners = []

    for index in range(12):
        name = f"{FIRST[(index + 7) % len(FIRST)]} {LAST[(index + 3) % len(LAST)]}"
        user = person(db, f"partner-{index}", name, f"partner{index}@example.com", role="PARTNER",
                      provider="password" if index % 2 else "google.com", phone=f"90{rng.randint(10000000, 99999999)}",
                      days_ago=rng.randint(5, 50))
        db.flush()
        area = AREAS[index % len(AREAS)]
        status = ("VERIFIED" if index < 8 else "UNDER_REVIEW" if index < 10 else "NOT_SUBMITTED")
        partner = Partner(
            id=uuid.uuid4(), user_id=user.id, experience_years=rng.randint(1, 15),
            is_online=index % 3 != 0, last_seen_at=now - timedelta(minutes=rng.randint(0, 3) if index % 3 != 0 else 600),
            is_verified=status == "VERIFIED", id_check_status=status,
            police_verification_status="VERIFIED" if index in (1, 4) else "UNDER_REVIEW" if index == 9 else "NOT_SUBMITTED",
            latitude=area[2] + rng.uniform(-0.01, 0.01) if index != 11 else None,
            longitude=area[3] + rng.uniform(-0.01, 0.01) if index != 11 else None,
            service_radius_km=rng.choice([3, 5, 10, 15]),
            working_hours={day: {"start": "09:00", "end": "18:00"} for day in ("mon", "tue", "wed", "thu", "fri", "sat")} if index % 2 else None,
            vehicle="Two-wheeler", vehicle_number=f"TN 0{rng.randint(1, 9)} AB {rng.randint(1000, 9999)}",
        )

        if index == 10:
            partner.deactivated_at = now - timedelta(days=3)
            partner.deactivation_reason = "Repeated no-shows"

        if index == 5:
            partner.suspended_until = now + timedelta(days=4)

        db.add(partner)
        db.flush()
        partners.append((partner, user))

        for service in rng.sample(services[:-1], k=rng.randint(1, 3)):
            db.add(PartnerService(partner_id=partner.id, service_id=service.id, experience_years=rng.randint(1, 10),
                                  price_override=service.price + rng.choice([0, 0, 50, 100])))

        if index < 8:
            db.add(PartnerPayoutAccount(partner_id=partner.id, status="ACTIVATED" if index % 2 else "UNDER_REVIEW",
                                        bank_last4=f"{rng.randint(1000, 9999)}", ifsc="HDFC0001234", beneficiary_name=name))

        if status == "UNDER_REVIEW" or index == 9:
            for kind in ("AADHAAR", "PAN", "VOTER_ID") + (("POLICE_CERTIFICATE",) if index == 9 else ()):
                db.add(PartnerDocument(partner_id=partner.id, document_type=kind, file_name=f"{kind.lower()}.png",
                                       content_type="image/png", data=png((200, 210, 230), 32)))

    db.flush()

    reasons = ["NO_SHOW", "LATE", "POOR_WORK", "OVERCHARGED"]
    active_partners = [pair for pair in partners if pair[0].deactivated_at is None]
    bookings = []

    for index in range(180):
        customer = rng.choice(customers)
        partner, partner_user = rng.choice(active_partners)
        service = rng.choice(services)
        # More bookings recently, as a growing business would have
        created = now - timedelta(days=44 * rng.random() ** 1.4, hours=rng.uniform(0, 8))
        area = rng.choice(AREAS)
        status = rng.choices(["COMPLETED", "ACCEPTED", "IN_PROGRESS", "PENDING", "CANCELLED", "DECLINED"],
                             weights=[62, 6, 4, 6, 12, 10])[0]
        if created < now - timedelta(days=2) and status in ("ACCEPTED", "IN_PROGRESS", "PENDING"):
            status = "COMPLETED"

        extra = rng.choice([0, 0, 0, 0, 80, 150]) if status == "COMPLETED" else 0
        total = service.price + 20 + extra
        is_phone = (customer.firebase_uid or "").startswith("phone:")
        paid = status == "COMPLETED" and rng.random() < 0.9
        cash = is_phone or (paid and rng.random() < 0.15)

        booking_time = created + timedelta(hours=rng.randint(2, 30))

        # A finished job was booked for a time that has already passed
        if status == "COMPLETED":
            booking_time = min(booking_time, now - timedelta(hours=2))

        booking = Booking(
            id=uuid.uuid4(), user_id=customer.id, partner_id=partner.id, service_id=service.id,
            status=status, total_amount=total, created_at=created, booking_time=booking_time,
            address=f"{rng.randint(1, 120)}, {rng.choice(['2nd Street', 'Main Road', 'Cross Street'])}, {area[0]}, Chennai {area[1]}",
            latitude=area[2] + rng.uniform(-0.02, 0.02), longitude=area[3] + rng.uniform(-0.02, 0.02),
            safety_pin=f"{rng.randint(1000, 9999)}",
        )
        db.add(booking)
        db.flush()

        commission = round(service.price * 0.10, 2)
        detail = BookingDetail(
            booking_id=booking.id, firebase_order_id=f"demo-order-{index}", current_step=5 if status == "COMPLETED" else 3 if status in ("ACCEPTED", "IN_PROGRESS") else 1,
            base_amount=total - extra, extra_amount=extra, payment_status="PAID" if paid else "PENDING",
            payment_method="CASH" if cash else "ONLINE", source="PHONE" if is_phone else "APP",
            accepted_at=created + timedelta(minutes=rng.randint(2, 40)) if status not in ("PENDING", "DECLINED") else None,
            completed_at=booking.booking_time + timedelta(hours=1) if status == "COMPLETED" else None,
        )

        if paid:
            detail.amount_paid = total
            detail.paid_at = min(booking.booking_time + timedelta(hours=1, minutes=rng.randint(5, 90)), now)
            detail.trust_fee = 20
            detail.commission_amount = commission
            detail.partner_payout = round(service.price - commission + extra, 2)
            detail.razorpay_order_id = None if cash else f"order_DEMO{index:04d}"
            detail.razorpay_payment_id = None if cash else f"pay_DEMO{index:04d}"
            db.add(BookingPayout(booking_id=booking.id, status="CASH_COLLECTED" if cash else rng.choice(
                ["WAITING_FOR_ACCOUNT", "SETTLED", "SETTLED", "SENT"]), utr=None if cash else f"UTR{rng.randint(10**9, 10**10)}"))

        db.add(detail)

        if extra:
            db.add(BookingExtraCharge(booking_id=booking.id, firebase_charge_id=f"c{index}", item=rng.choice(["Tap washer", "MCB switch", "Hinge set"]),
                                      amount=extra, status="APPROVED", created_at=created + timedelta(hours=3), responded_at=created + timedelta(hours=3, minutes=5)))

        if rng.random() < 0.08:
            db.add(BookingRecipient(booking_id=booking.id, relation=rng.choice(["CHILD", "RELATIVE", "RELATIVE", "GUEST"]),
                                    name=rng.choice(["Anu", "Amma", "Appa", "Ravi uncle"]), age=7 if rng.random() < 0.3 else None))

        if paid and rng.random() < 0.7:
            db.add(Review(booking_id=booking.id, rating=rng.choices([5, 4, 3, 2, 1], weights=[55, 25, 10, 6, 4])[0],
                          feedback=rng.choice(["Great work", "On time and polite", "", "Did a neat job", "Came late"]) or None,
                          created_at=(detail.paid_at or now) + timedelta(minutes=10)))

        if status == "COMPLETED" and rng.random() < 0.07:
            state = rng.choice(["OPEN", "RESPONDED", "NEEDS_REVIEW", "RESOLVED", "UPHELD"])
            raised = created + timedelta(hours=6)
            db.add(Complaint(booking_id=booking.id, partner_id=partner.id, customer_id=customer.id,
                             reason=rng.choice(reasons), description="The work wasn't finished properly.",
                             status=state, created_at=raised, respond_by=raised + timedelta(hours=24),
                             partner_response="I will come back tomorrow to fix it." if state != "OPEN" else None,
                             closed_at=raised + timedelta(days=1) if state in ("RESOLVED", "UPHELD") else None))

        bookings.append((booking, detail, customer))

    for partner, user in partners[:6]:
        if rng.random() < 0.6:
            db.add(PartnerEscalation(partner_id=partner.id, source=rng.choice(["ADMIN", "JOB_NOT_STARTED", "COMPLAINT_UNANSWERED"]),
                                     severity=rng.choice(["WARNING", "STRIKE"]), reason="Late for an accepted job",
                                     created_at=now - timedelta(days=rng.randint(1, 20))))

    for partner, user in partners[:4]:
        db.add(PartnerWithdrawal(partner_id=partner.id, amount=rng.choice([500, 1200, 2400]), method=rng.choice(["UPI", "BANK"]),
                                 upi_id=f"{user.name.split()[0].lower()}@okaxis", account_holder=user.name,
                                 account_number="50100123456789", account_last4="6789", ifsc="HDFC0001234",
                                 status=rng.choice(["REQUESTED", "REQUESTED", "PAID"]), requested_at=now - timedelta(hours=rng.randint(2, 90))))

    titles = ["Your helper accepted the job", "Payment received", "Rate your helper", "New job request", "Withdrawal paid"]

    for user in customers[:30] + [user for _, user in partners]:
        for _ in range(rng.randint(1, 5)):
            db.add(Notification(user_id=user.id, target="partner" if user.role == "PARTNER" else "member",
                                title=rng.choice(titles), unread=rng.random() < 0.35,
                                created_at=now - timedelta(days=rng.uniform(0, 13))))

    for index in range(6):
        area = rng.choice(AREAS)
        db.add(EmergencyRequest(user_id=rng.choice(customers).id, service_type=rng.choice(services).title,
                                description=rng.choice(["Water pipe burst in the kitchen", "No power in the house", "Gas smell near the stove"]),
                                address=f"{area[0]}, Chennai {area[1]}", latitude=area[2], longitude=area[3],
                                status=["PENDING", "ASSIGNED", "RESOLVED", "RESOLVED", "CANCELLED", "PENDING"][index],
                                priority="HIGH", created_at=now - timedelta(minutes=rng.randint(15, 4000))))

    colors = [(78, 128, 204), (206, 120, 72), (90, 170, 120), (180, 180, 190)]

    for index in range(28):
        booking, detail, customer = rng.choice(bookings)
        service = rng.choice(services)
        booked = rng.random() < 0.55
        db.add(Diagnosis(
            created_by=customer.firebase_uid, photo=png(rng.choice(colors)), photo_type="image/png", photo_size_bytes=4000,
            member_note=rng.choice(["Tap is leaking", "Fan makes noise", "Switch sparks", "Wall paint peeling", ""]) or None,
            language=customer.language,
            result={"appliance": rng.choice(["Kitchen tap", "Ceiling fan", "Switch board", "Wall"]), "confidence": rng.choice(["high", "medium", "low"]),
                    "photo_problem": "", "service_title": service.title,
                    "likely_causes": [{"cause": "Worn washer", "why": "Drips from the spout", "likelihood": "high"},
                                      {"cause": "Loose fitting", "why": "Water at the base", "likelihood": "medium"}],
                    "questions_for_member": ["Does it drip when fully closed?"], "safety_warning": "" if index % 6 else "Switch off the mains before touching it.",
                    "urgency": rng.choice(["routine", "soon", "urgent"]), "summary_for_partner": "Check the washer and the spindle."},
            service_title=service.title, urgency=rng.choice(["routine", "soon", "urgent"]), has_safety_warning=index % 6 == 0,
            firebase_order_id=detail.firebase_order_id if booked else None,
            created_at=now - timedelta(days=rng.uniform(0, 29)),
        ))

    for booking, detail, customer in bookings[:12]:
        if detail.payment_status == "PAID":
            db.add(Photo(firebase_order_id=detail.firebase_order_id, label="repair", content_type="image/png",
                         data=png((120, 160, 120)), size_bytes=4000, uploaded_by="demo"))

    for user in customers[:20] + [user for _, user in partners]:
        for _ in range(rng.randint(1, 3)):
            when = now - timedelta(hours=rng.uniform(0, 300))
            db.add(UserSignIn(user_id=user.id, provider=user.sign_in_provider, portal="partner" if user.role == "PARTNER" else "member",
                              email_verified=user.email_verified, auth_time=when, created_at=when,
                              user_agent=rng.choice(["Mozilla/5.0 (Linux; Android 14; wv) AppleWebKit Chrome/131",
                                                     "Mozilla/5.0 (Windows NT 10.0; Win64) Chrome/131", "Mozilla/5.0 (iPhone) Safari"])))

    db.add_all([
        ClientError(fingerprint="f1", message="TypeError: Cannot read properties of undefined (reading 'orderId')", source="render",
                    screen="tracking", times_seen=14, stack="TypeError: ...\n    at LiveTrackingScreen (LiveTrackingScreen.jsx:120)",
                    first_seen=now - timedelta(days=6), last_seen=now - timedelta(hours=3)),
        ClientError(fingerprint="f2", message="Network request failed", source="promise", screen="booking", times_seen=5,
                    first_seen=now - timedelta(days=2), last_seen=now - timedelta(minutes=50)),
    ])

    db.add(AdminAuditLog(staff_email="finance@gigezee.in", staff_role="FINANCE", action="withdrawal.paid", target_type="withdrawal",
                         summary="Marked ₹1,200.00 paid (UTR 300112233445)", created_at=now - timedelta(hours=20), ip_address="49.37.10.2"))
    db.commit()

# ---------- marketplace records: lifecycle, money, evidence, codes ----------
from app import evidence_store, lifecycle as lifecycle_mod, ledger as ledger_mod
from app.models.dispute import DisputeHistory, PartnerComplaint
from app.models.evidence import EvidenceBlob, ServiceEvidence
from app.models.finance import PaymentTransaction, Refund
from app.models.verification import BookingServiceReport, BookingVerification, VerificationAttempt
from app.routers.admin_finance import backfill

evidence_store.USE_SUPABASE = False
lifecycle_mod.write_live_order = lambda order_id, fields: True

# "Add partner" makes a Firebase login; the demo has no Firebase
import app.sign_ins as sign_ins_mod
sign_ins_mod.create_password_login = lambda email, name: f"demo-partner-{uuid.uuid4().hex[:12]}"
sign_ins_mod.delete_login = lambda uid: True

with Session() as db:
    for booking in db.query(Booking).all():
        lifecycle_mod.refresh(db, booking, None, "SYNC", reason="Demo history")
    db.flush()

    backfill(db, dry_run=False)

    done = (
        db.query(Booking, BookingDetail)
        .join(BookingDetail, BookingDetail.booking_id == Booking.id)
        .filter(Booking.status == "COMPLETED")
        .order_by(Booking.created_at.desc())
        .limit(6)
        .all()
    )

    for index, (booking, detail) in enumerate(done):
        detail.verification_mode = "SERVER"
        report = lifecycle_mod.report_for(db, booking.id)
        start = booking.booking_time or now
        report.problem_description = rng.choice(["Kitchen tap drips all night", "Fan makes a grinding noise", "No power in the bedroom sockets"])
        report.inspection_notes = rng.choice(["Washer worn out", "Bearing dry, blade loose", "Tripped MCB and a burnt socket"])
        report.completion_notes = rng.choice(["Replaced washer, tested for 10 min", "Greased bearing, tightened blade", "Replaced socket, reset MCB"])
        report.arrival_requested_at = start
        report.arrival_verified_at = start + timedelta(minutes=2)
        report.arrival_verified_by = booking.partner_id
        report.started_at = start + timedelta(minutes=10)
        report.completion_requested_at = start + timedelta(minutes=70)
        report.completion_verified_at = start + timedelta(minutes=74)
        report.customer_confirmed_at = report.completion_verified_at
        report.evidence_status = ["PENDING_REVIEW", "APPROVED", "FLAGGED", "PENDING_REVIEW", "MORE_REQUESTED", "APPROVED"][index]
        report.under_investigation = index == 2
        if index == 2:
            report.investigation_reason = "After photo looks like a stock image"
            report.investigation_opened_by = OWNER_EMAIL
            report.investigation_opened_at = now - timedelta(hours=3)

        for stage, offset in (("ARRIVAL", 0), ("COMPLETION", 70)):
            code = BookingVerification(booking_id=booking.id, stage=stage, code_hash="0" * 64, salt="0" * 32,
                                       status="VERIFIED", issued_by_role="PARTNER", delivery=["sms"],
                                       attempts=1 if index % 2 else 0, max_attempts=5,
                                       expires_at=start + timedelta(minutes=offset + 10),
                                       verified_at=start + timedelta(minutes=offset + 3),
                                       created_at=start + timedelta(minutes=offset))
            db.add(code)
            db.flush()
            outcomes = ["ISSUED"] + (["WRONG_CODE"] if index % 2 else []) + ["SUCCESS"]
            for step, outcome in enumerate(outcomes):
                db.add(VerificationAttempt(booking_id=booking.id, verification_id=code.id, stage=stage,
                                           action="ISSUE" if outcome == "ISSUED" else "VERIFY", outcome=outcome,
                                           actor_role="PARTNER", ip_address="49.37.10.%d" % (10 + index),
                                           created_at=start + timedelta(minutes=offset + step)))

        colours = {"BEFORE": (200, 80, 60), "DURING": (230, 170, 40), "AFTER": (60, 160, 90)}
        for stage, categories in (("BEFORE", ["PROBLEM", "AFFECTED_AREA"]), ("DURING", ["REPAIR_PROCESS"]), ("AFTER", ["FINAL_RESULT"])):
            for category in categories:
                data = png(colours[stage], 96)
                evidence = ServiceEvidence(
                    booking_id=booking.id, customer_id=booking.user_id, partner_id=booking.partner_id,
                    uploaded_by_user_id=booking.user_id, uploader_role="PARTNER", stage=stage, category=category,
                    storage_backend="DATABASE", storage_path=f"{booking.id}/{stage.lower()}/{uuid.uuid4()}.png",
                    file_type="IMAGE", content_type="image/png", size_bytes=len(data),
                    sha256=evidence_store.sha256(data), notes=f"{category.replace('_', ' ').title()}",
                    latitude=13.08 + rng.random() / 100, longitude=80.21 + rng.random() / 100,
                    status="FLAGGED" if index == 2 and stage == "AFTER" else report.evidence_status if report.evidence_status != "MORE_REQUESTED" else "PENDING_REVIEW",
                    retain_until=now + timedelta(days=365), created_at=start + timedelta(minutes=5 if stage == "BEFORE" else 40 if stage == "DURING" else 68),
                )
                db.add(evidence)
                db.flush()
                db.add(EvidenceBlob(evidence_id=evidence.id, data=data))

    failed_booking = done[0][0] if done else None
    if failed_booking:
        db.add(PaymentTransaction(transaction_ref="GZP-DEMO-FAIL", booking_id=failed_booking.id, customer_id=failed_booking.user_id,
                                  partner_id=failed_booking.partner_id, channel="ONLINE", payment_method="card",
                                  razorpay_order_id="order_demofail", razorpay_payment_id="pay_demofail", status="FAILED",
                                  total_amount=499, failure_code="BAD_REQUEST_ERROR", failure_reason="Card declined by the bank",
                                  failed_at=now - timedelta(hours=6), created_at=now - timedelta(hours=6), recorded_via="WEBHOOK"))
        db.add(Refund(refund_ref="GZR-DEMO-0001", booking_id=done[1][0].id, amount=150, recover_from_partner=100,
                      reason="Tap still drips; partial refund agreed", method="RAZORPAY",
                      razorpay_payment_id=done[1][1].razorpay_payment_id, status="REQUESTED",
                      requested_by="support@gigezee.in", created_at=now - timedelta(hours=2)))
        lifecycle_mod.set_status(db, done[2][0], done[2][1], "DISPUTED", "ADMIN", actor_email=OWNER_EMAIL,
                                 reason="Customer says the work wasn't done")
        pc = PartnerComplaint(booking_id=done[3][0].id, partner_id=done[3][0].partner_id, customer_id=done[3][0].user_id,
                              category="CUSTOMER_MISCONDUCT", description="Customer refused to let me test the repair and was abusive.",
                              status="OPEN", priority="HIGH", created_at=now - timedelta(hours=5))
        db.add(pc)
        db.flush()
        db.add(DisputeHistory(complaint_kind="PARTNER", complaint_id=pc.id, booking_id=pc.booking_id, actor_type="PARTNER",
                              action="CREATED", to_status="OPEN", note=pc.description, created_at=pc.created_at))

    db.commit()

# ---------- a customer no partner nearby could take ----------
from app import job_requests as job_requests_mod

job_requests_mod.publish = lambda changes: None

with Session() as db:
    # Mani, and the carpenter Hari 7 km away
    carpentry = db.query(Service).filter(Service.title.ilike("%carpent%")).first()
    mani = person(db, "demo-mani", "Mani Kumar", "mani@example.com", phone="9840012345")
    hari = person(db, "demo-hari", "Hari Prasad", "hari@example.com", role="PARTNER", phone="9840054321")
    hari_partner = Partner(id=uuid.uuid4(), user_id=hari.id, is_online=True, service_radius_km=5,
                           last_seen_at=datetime.utcnow() + timedelta(days=1),
                           latitude=13.0012 + 7 / 111.0, longitude=80.2565)
    db.add(hari_partner)
    db.flush()
    db.add(PartnerService(id=uuid.uuid4(), partner_id=hari_partner.id, service_id=carpentry.id, is_active=True))
    db.commit()

    job_requests_mod.send(
        db, mani, carpentry, [], job_requests_mod.bill_for(carpentry, None), area="Adyar, Chennai",
        lat=13.0012, lng=80.2565, scheduled_at=now + timedelta(hours=2), scheduled_label="Today",
        duration_minutes=None, booked_for=None,
    )

# ---------- Google Cloud costs, as BigQuery would answer ----------
from app import cloud_spending
from fake_bigquery import FakeBigQuery, cost_row

trial_day = cloud_spending.TRIAL_STARTED
cloud_spending.connect = lambda: (FakeBigQuery(rows=[
    cost_row(day, service, cost)
    for day in (trial_day + timedelta(days=n) for n in range(max((datetime.now().date() - trial_day).days, 0) + 1))
    for service, cost in (("Cloud Run Admin API", 121.4), ("Cloud SQL", 38.75), ("Artifact Registry", 4.2), ("Networking", 1.1))
]), "demo")

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.routers import (
    admin_core, admin_dashboard, admin_disputes, admin_evidence, admin_finance, admin_insight,
    admin_job_requests, admin_jobs,
    admin_money, admin_ops, admin_people, admin_spending, app_config as config_r, diagnosis as diagnosis_r,
    emergency as emergency_r, escalations as esc_r, jobs as jobs_r, partner as partner_r,
    payouts as payouts_r, photo as photo_r, service as service_r,
)

api = FastAPI(title="GigEzee admin demo")
api.add_middleware(CORSMiddleware, allow_origin_regex=r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$",
                   allow_methods=["*"], allow_headers=["*"], expose_headers=["Content-Disposition", "X-Report-Rows"])

for router in (admin_core, admin_people, admin_ops, admin_money, admin_insight, admin_jobs, admin_evidence,
               admin_finance, admin_disputes, admin_dashboard, admin_job_requests, admin_spending, jobs_r, esc_r, payouts_r,
               config_r, service_r, emergency_r, partner_r, photo_r, diagnosis_r):
    api.include_router(router.router)


@api.get("/health")
def health():
    return {"status": "healthy", "demo": True}


def _db():
    session = Session()
    try:
        yield session
    finally:
        session.close()


DEMO_CLAIMS = {
    "sub": "demo-owner", "email": OWNER_EMAIL, "email_verified": True, "name": "Demo Owner",
    "auth_time": int(now.timestamp()), "firebase": {"sign_in_provider": "google.com"},
}

# GIGEZEE_DEMO_AS=customer signs every request in as an ordinary customer
# (cust-1) instead, to see the portal and the admin API turn them away
if os.getenv("GIGEZEE_DEMO_AS") == "customer":
    with Session() as s:
        demo_customer = s.query(User).filter(User.firebase_uid == "cust-1").one()
        DEMO_CLAIMS = {**DEMO_CLAIMS, "sub": demo_customer.firebase_uid,
                       "email": demo_customer.email, "name": demo_customer.name}

api.dependency_overrides[get_db] = _db
api.dependency_overrides[current_firebase_claims] = lambda: DEMO_CLAIMS
api.dependency_overrides[current_firebase_uid] = lambda: DEMO_CLAIMS["sub"]

if __name__ == "__main__":
    import uvicorn

    port = int(os.getenv("GIGEZEE_DEMO_PORT", "8011"))
    print(f"GigEzee admin demo on http://127.0.0.1:{port} as {DEMO_CLAIMS['sub']} (data in {DB_FILE})")
    uvicorn.run(api, host="127.0.0.1", port=port, log_level="warning")
