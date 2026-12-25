import logging
import os

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from sqlalchemy import text
from fastapi.middleware.cors import CORSMiddleware

from app.config import (
    ALLOWED_ORIGINS, ERROR, FAKE_AI, IS_PRODUCTION, configuration_problems,
)

# One format for the whole server, so the access log, security events and
# errors can be searched together (uvicorn keeps its own loggers)
logging.basicConfig(
    level=(os.getenv("GIGEZEE_LOG_LEVEL") or "INFO").upper(),
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)

_startup_logger = logging.getLogger("gigezee.startup")

# Checked before anything touches the database. Names only, never values.
_problems = configuration_problems()

for _level, _message in _problems:
    (_startup_logger.error if _level == ERROR else _startup_logger.warning)("CONFIG %s", _message)

if IS_PRODUCTION and any(level == ERROR for level, _ in _problems):
    raise RuntimeError(
        "GigEzee won't start in production with missing essential settings; see the CONFIG lines above."
    )

from app.database import engine, Base, SessionLocal

from app.models.user import User
from app.models.partner import Partner
from app.models.service import Service
from app.models.booking import Booking
from app.models.review import Review
from app.models.emergency import EmergencyRequest
from app.models.partner_service import PartnerService
from app.models.partner_document import PartnerDocument
from app.models.booking_detail import BookingDetail, BookingExtraCharge, BookingRecipient
from app.models.job_request import JobOffer, JobRequest
from app.models.payout import PartnerPayoutAccount, BookingPayout, PartnerWithdrawal
from app.models.escalation import Complaint, PartnerEscalation
from app.models.photo import Photo
from app.models.notification import Notification
from app.models.app_config import AppConfig
from app.models.client_error import ClientError
from app.models.diagnosis import Diagnosis
from app.models.staff import AdminAuditLog, StaffMember, UserSignIn
# Every marketplace table (verification, evidence, money, disputes...)
import app.models  # noqa: F401

from app.routers.user import router as user_router
from app.routers.partner import router as partner_router
from app.routers.service import router as service_router
from app.routers.partner_service import router as partner_service_router
from app.routers.booking import router as booking_router
from app.routers.review import router as review_router
from app.routers.emergency import router as emergency_router
from app.routers.booking_sync import router as booking_sync_router
from app.routers.job_requests import router as job_requests_router
from app.routers.admin_job_requests import router as admin_job_requests_router
from app.routers.admin_spending import router as admin_spending_router
from app.routers.payment import router as payment_router
from app.routers.payouts import router as payouts_router
from app.routers.escalations import router as escalations_router
from app.routers.ivr import router as ivr_router
from app.routers.photo import router as photo_router
from app.routers.diagnosis import router as diagnosis_router
from app.routers.me import router as me_router
from app.routers.app_config import router as app_config_router

from app.app_config import add_new_complaint_reasons, seed_app_config
from app.schema_upgrade import apply_marketplace_migration, create_original_tables
from app.routers.client_errors import router as client_errors_router
from app.routers.speech import router as speech_router
from app.routers.admin_core import router as admin_core_router
from app.routers.admin_people import router as admin_people_router
from app.routers.admin_ops import router as admin_ops_router
from app.routers.admin_money import router as admin_money_router
from app.routers.admin_insight import router as admin_insight_router
from app.routers.jobs import router as jobs_router
from app.routers.admin_jobs import router as admin_jobs_router
from app.routers.admin_evidence import router as admin_evidence_router
from app.routers.admin_finance import router as admin_finance_router
from app.routers.admin_disputes import router as admin_disputes_router
from app.routers.admin_dashboard import router as admin_dashboard_router

from app.escalations import start_sweeper
from app.rate_limit import RateLimitMiddleware
from app.request_guard import RequestGuard
from app.service_catalog import sync_service_catalog


# The interactive API docs list every route; useful locally, a map for an
# attacker on the live server
app = FastAPI(
    title="GigEzee Backend",
    docs_url=None if IS_PRODUCTION else "/docs",
    redoc_url=None if IS_PRODUCTION else "/redoc",
    openapi_url=None if IS_PRODUCTION else "/openapi.json",
)


# Loud on purpose: a deployment serving canned diagnoses should be
# obvious in the logs, not something you have to go looking for
if FAKE_AI:
    logging.getLogger(__name__).warning(
        "GIGEZEE_FAKE_AI is ON - GigEzee AI is returning canned answers "
        "and no photo is being analysed. Set COHERE_API_KEY (or ANTHROPIC_API_KEY) "
        "and drop GIGEZEE_FAKE_AI for real diagnoses."
    )


# Added inside out: CORS is outermost (so even a refusal carries CORS
# headers the browser can read), then the request guard (body size,
# security headers, request id, access log, error answers), then the
# rate limits.
app.add_middleware(RateLimitMiddleware)

app.add_middleware(RequestGuard)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        # The Android app (Capacitor) runs on these
        "http://localhost",
        "https://localhost",
        *ALLOWED_ORIGINS,
    ],
    # Vite moves to 5174, 5175… when 5173 is busy; allow any local port,
    # but only off the live server
    allow_origin_regex=None if IS_PRODUCTION else r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$",
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-Admin-Session", "X-Request-ID"],
    expose_headers=["X-Request-ID", "Retry-After", "Content-Disposition", "X-Report-Rows"],
    max_age=600,
)


# Register routers
app.include_router(user_router)
app.include_router(partner_router)
app.include_router(service_router)
app.include_router(partner_service_router)
app.include_router(booking_router)
app.include_router(review_router)
app.include_router(emergency_router)
app.include_router(booking_sync_router)
app.include_router(job_requests_router)
app.include_router(payment_router)
app.include_router(payouts_router)
app.include_router(escalations_router)
app.include_router(ivr_router)
app.include_router(photo_router)
app.include_router(diagnosis_router)
app.include_router(me_router)
app.include_router(app_config_router)
app.include_router(client_errors_router)
app.include_router(speech_router)

# Arrival and completion codes, evidence, notes (customer and partner apps)
app.include_router(jobs_router)

# The admin dashboard (/admin in the web app)
app.include_router(admin_core_router)
app.include_router(admin_people_router)
app.include_router(admin_ops_router)
app.include_router(admin_money_router)
app.include_router(admin_insight_router)
app.include_router(admin_jobs_router)
app.include_router(admin_evidence_router)
app.include_router(admin_finance_router)
app.include_router(admin_disputes_router)
app.include_router(admin_dashboard_router)
app.include_router(admin_job_requests_router)
app.include_router(admin_spending_router)


# Create database tables. The marketplace tables come from
# migrations/003_marketplace.sql further down, after the original tables
# they reference exist and have their later columns.
create_original_tables(engine)


# create_all only creates missing tables; add columns introduced later
# to tables that already exist (one round trip for all of them)
with engine.begin() as connection:
    connection.execute(text(
        "ALTER TABLE partners "
        "ADD COLUMN IF NOT EXISTS police_verification_status "
        "VARCHAR NOT NULL DEFAULT 'NOT_SUBMITTED', "
        "ADD COLUMN IF NOT EXISTS police_rejection_reason VARCHAR, "
        "ADD COLUMN IF NOT EXISTS service_radius_km "
        "INTEGER NOT NULL DEFAULT 5, "
        "ADD COLUMN IF NOT EXISTS suspended_until TIMESTAMP, "
        "ADD COLUMN IF NOT EXISTS deactivated_at TIMESTAMP, "
        "ADD COLUMN IF NOT EXISTS deactivation_reason VARCHAR, "
        "ADD COLUMN IF NOT EXISTS last_seen_at TIMESTAMP, "
        "ADD COLUMN IF NOT EXISTS id_check_status "
        "VARCHAR NOT NULL DEFAULT 'NOT_SUBMITTED', "
        "ADD COLUMN IF NOT EXISTS id_rejection_reason VARCHAR, "
        "ADD COLUMN IF NOT EXISTS working_hours JSONB, "
        "ADD COLUMN IF NOT EXISTS days_off JSONB; "
        # A partner ticked as verified by hand (e.g. in the Supabase table
        # editor) before the ID check existed keeps their tick
        "UPDATE partners SET id_check_status = 'VERIFIED' "
        "WHERE is_verified AND id_check_status = 'NOT_SUBMITTED'; "
        "ALTER TABLE booking_details "
        "ADD COLUMN IF NOT EXISTS razorpay_order_id VARCHAR, "
        "ADD COLUMN IF NOT EXISTS trust_fee DOUBLE PRECISION, "
        "ADD COLUMN IF NOT EXISTS commission_amount DOUBLE PRECISION, "
        "ADD COLUMN IF NOT EXISTS partner_payout DOUBLE PRECISION, "
        "ADD COLUMN IF NOT EXISTS repair_photo_url VARCHAR, "
        "ADD COLUMN IF NOT EXISTS source VARCHAR, "
        "ADD COLUMN IF NOT EXISTS payment_method VARCHAR, "
        "ADD COLUMN IF NOT EXISTS duration_minutes INTEGER, "
        "ADD COLUMN IF NOT EXISTS gst_percent DOUBLE PRECISION, "
        "ADD COLUMN IF NOT EXISTS cgst_amount DOUBLE PRECISION, "
        "ADD COLUMN IF NOT EXISTS sgst_amount DOUBLE PRECISION, "
        "ADD COLUMN IF NOT EXISTS gstin VARCHAR; "
        "ALTER TABLE booking_extra_charges "
        "ADD COLUMN IF NOT EXISTS photo_url VARCHAR; "
        "ALTER TABLE booking_recipients "
        "ADD COLUMN IF NOT EXISTS address TEXT; "
        "ALTER TABLE booking_payouts "
        "ADD COLUMN IF NOT EXISTS withdrawal_id UUID "
        "REFERENCES partner_withdrawals(id); "
        "CREATE INDEX IF NOT EXISTS ix_booking_payouts_withdrawal_id "
        "ON booking_payouts (withdrawal_id); "
        "ALTER TABLE partner_withdrawals "
        "ADD COLUMN IF NOT EXISTS razorpay_payout_id VARCHAR; "
        "ALTER TABLE users "
        "ADD COLUMN IF NOT EXISTS language VARCHAR NOT NULL DEFAULT 'en', "
        "ADD COLUMN IF NOT EXISTS notifications_enabled "
        "BOOLEAN NOT NULL DEFAULT true, "
        # Copied from the sign-in token at each sign-in (app/sign_ins.py)
        "ADD COLUMN IF NOT EXISTS email_verified "
        "BOOLEAN NOT NULL DEFAULT false, "
        "ADD COLUMN IF NOT EXISTS sign_in_provider VARCHAR, "
        "ADD COLUMN IF NOT EXISTS last_sign_in_at TIMESTAMP; "
        "ALTER TABLE services "
        "ADD COLUMN IF NOT EXISTS icon VARCHAR, "
        "ADD COLUMN IF NOT EXISTS bg_color VARCHAR, "
        "ADD COLUMN IF NOT EXISTS icon_color VARCHAR, "
        "ADD COLUMN IF NOT EXISTS sort_order INTEGER NOT NULL DEFAULT 0, "
        "ADD COLUMN IF NOT EXISTS requires_police_verification "
        "BOOLEAN NOT NULL DEFAULT false; "
        # Indexes for the most-run lookups; names match the models
        "CREATE INDEX IF NOT EXISTS ix_bookings_partner_id_status "
        "ON bookings (partner_id, status); "
        "CREATE INDEX IF NOT EXISTS ix_bookings_status_booking_time "
        "ON bookings (status, booking_time); "
        "CREATE INDEX IF NOT EXISTS ix_bookings_user_id ON bookings (user_id); "
        "CREATE INDEX IF NOT EXISTS ix_reviews_booking_id ON reviews (booking_id); "
        "CREATE INDEX IF NOT EXISTS ix_partner_services_partner_id "
        "ON partner_services (partner_id); "
        "CREATE INDEX IF NOT EXISTS ix_partner_services_service_id "
        "ON partner_services (service_id); "
        "CREATE INDEX IF NOT EXISTS ix_complaints_customer_id "
        "ON complaints (customer_id); "
        # The home screen asks for partners in a box around the member;
        # without this every request scans the whole partner table
        "CREATE INDEX IF NOT EXISTS ix_partners_latitude_longitude "
        "ON partners (latitude, longitude); "
        # Postgres has no ADD CONSTRAINT IF NOT EXISTS
        "DO $$ BEGIN "
        "IF NOT EXISTS (SELECT 1 FROM pg_constraint "
        "WHERE conname = 'photos_firebase_order_id_fkey') THEN "
        "ALTER TABLE photos ADD CONSTRAINT photos_firebase_order_id_fkey "
        "FOREIGN KEY (firebase_order_id) "
        "REFERENCES booking_details (firebase_order_id); "
        "END IF; END $$; "
        # The staff tables hold staff emails, IP addresses and everyone's
        # sign-in history. Supabase serves every public table on its REST
        # API to anyone with the anon key unless row level security is on,
        # so they're closed the moment they exist (the backend owns them,
        # and an owner bypasses RLS). Same as migrations/002_row_level_security.py.
        "DO $$ DECLARE t text; r text; BEGIN "
        "FOREACH t IN ARRAY ARRAY['admin_staff', 'admin_audit_log', 'user_sign_ins'] LOOP "
        "EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY', t); "
        "FOREACH r IN ARRAY ARRAY['anon', 'authenticated'] LOOP "
        "IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r) THEN "
        "EXECUTE format('REVOKE ALL ON public.%I FROM %I', t, r); "
        "END IF; END LOOP; END LOOP; END $$"
    ))


# Verification, evidence, payments, ledger, refunds, disputes, sessions:
# idempotent SQL with constraints, the ledger trigger and RLS
apply_marketplace_migration(engine)


# Services match the tiles customers see on Home; fees, limits and app
# text get their first values
with SessionLocal() as db:
    sync_service_catalog(db)
    seed_app_config(db)
    add_new_complaint_reasons(db)


_sweeper = {"stop": None}


# Look for overdue jobs and unanswered complaints while the server runs
@app.on_event("startup")
def run_escalation_checks():
    _sweeper["stop"] = start_sweeper()


# Worker threads for the (synchronous) routes. More threads than database
# connections only adds waiting; GIGEZEE_THREADS sets it with the pool.
@app.on_event("startup")
async def size_thread_pool():
    import anyio.to_thread

    try:
        threads = int(os.getenv("GIGEZEE_THREADS", "40"))
    except ValueError:
        threads = 40

    anyio.to_thread.current_default_thread_limiter().total_tokens = max(threads, 4)


# A deploy or restart: let the sweeper finish its round and hand the
# database connections back, rather than cutting them mid-query
@app.on_event("shutdown")
def stop_background_work():
    if _sweeper["stop"] is not None:
        _sweeper["stop"].set()

    # Security events still queued for the background writer
    from app import security_events
    security_events.flush()

    engine.dispose()
    logging.getLogger("gigezee.startup").info("Shut down cleanly")


@app.get("/")
def root():
    return {
        "message": "GigEzee Backend is running!"
    }


# Liveness: the process answers. Uptime monitors and Render's health check
# use this. It is async and touches nothing, so it answers at once even
# while every worker thread is busy: a server under load isn't mistaken
# for a dead one and restarted mid-traffic (as a threaded /health was in
# the load test).
@app.get("/health")
async def health():
    return {
        "status": "healthy"
    }


def _database_answers() -> None:
    with engine.connect() as connection:
        connection.execute(text("SELECT 1"))


# Readiness: the process can serve real requests now - a worker thread and
# a database connection are available within a few seconds. Says only yes
# or no; details go to the server log.
@app.get("/health/ready")
async def ready():
    import anyio
    from starlette.concurrency import run_in_threadpool

    try:
        with anyio.fail_after(5):
            await run_in_threadpool(_database_answers)
    except TimeoutError:
        return JSONResponse(status_code=503, content={"status": "busy", "database": "no free connection within 5 s"})
    except Exception:
        logging.getLogger(__name__).exception("Readiness check: database unreachable")
        return JSONResponse(status_code=503, content={"status": "unavailable", "database": "unreachable"})

    return {"status": "ready", "database": "ok"}


@app.get("/database-test")
def database_test():
    try:
        with engine.connect() as connection:
            result = connection.execute(text("SELECT 1"))
            value = result.scalar()

        return {
            "database": "connected",
            "test": value
        }

    except Exception:
        # The driver's message names the database host and user; it goes
        # to the server log, not to whoever asked
        logging.getLogger(__name__).exception("Database check failed")
        return {
            "database": "connection failed"
        }