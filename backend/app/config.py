import os
from pathlib import Path
from typing import Optional

from dotenv import dotenv_values, load_dotenv

load_dotenv()

def _env(*names: str, default: Optional[str] = None) -> Optional[str]:
    """The first of these environment variables that is set."""
    for name in names:
        value = os.getenv(name)

        if value is not None and value.strip():
            return value

    return default


def _setting(name: str, default: Optional[str] = None) -> Optional[str]:
    """
    A GigEzee setting, under whichever prefix the environment uses.

    The app was renamed from KOODAM to GigEzee partway through, so live
    environments carry a mix of GIGEZEE_* and KOODAM_* names. Reading
    both means a deployment keeps working through the rename instead of
    silently falling back to a default - which is exactly how
    ADMIN_EMAILS once came out empty and locked every staff member out
    of the escalations console.

    `name` may be given with either prefix or with none.
    """
    suffix = name

    for prefix in ("GIGEZEE_", "KOODAM_"):
        if suffix.startswith(prefix):
            suffix = suffix[len(prefix):]
            break

    return _env(f"GIGEZEE_{suffix}", f"KOODAM_{suffix}", default=default)


# Kept so older call sites keep reading; _setting is the one to use.
_env_legacy = _setting


DATABASE_URL = os.getenv("DATABASE_URL")

# "production" on the live server. It turns missing essential settings into
# a refusal to start (configuration_problems below), switches off the
# public API docs and stops allowing any localhost port as an origin.
ENVIRONMENT = (os.getenv("GIGEZEE_ENV") or "development").strip().lower()
IS_PRODUCTION = ENVIRONMENT == "production"

# Set by the test runner (tests/run-all.mjs). backend/.env holds the live
# Firebase, Razorpay and Supabase keys, and some of them are read straight
# from the file; with this on, nothing reaches a live service whatever the
# environment says.
NO_LIVE_SERVICES = os.getenv("GIGEZEE_NO_LIVE_SERVICES", "").strip() == "1"

SUPABASE_URL = os.getenv("SUPABASE_URL")

SUPABASE_SERVICE_ROLE_KEY = os.getenv(
    "SUPABASE_SERVICE_ROLE_KEY"
)

# Deployed frontend URLs allowed to call the API, comma-separated
# (e.g. https://gigezee.vercel.app); localhost is always allowed
ALLOWED_ORIGINS = [
    origin.strip().rstrip("/")
    for origin in os.getenv("ALLOWED_ORIGINS", "").split(",")
    if origin.strip()
]

# GigEzee AI reads a photo of the broken thing and works out what a
# partner should check. Unset means the feature is off and members pick
# a service themselves. Supports Cohere (active) and Anthropic (future).
COHERE_API_KEY = os.getenv("COHERE_API_KEY", "").strip()
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "").strip()

COHERE_VISION_MODEL = (
    os.getenv("COHERE_VISION_MODEL", "command-a-vision-07-2025").strip()
    or "command-a-vision-07-2025"
)
ANTHROPIC_VISION_MODEL = (
    os.getenv("ANTHROPIC_VISION_MODEL", "claude-opus-5-5").strip()
    or "claude-opus-5-5"
)

# Optional explicit override ("cohere" or "anthropic"). When unset, Cohere
# is preferred whenever COHERE_API_KEY is set, falling back to Anthropic.
AI_PROVIDER_PREFERENCE = os.getenv("GIGEZEE_AI_PROVIDER", "").strip().lower()


def active_ai_provider() -> Optional[str]:
    if AI_PROVIDER_PREFERENCE == "anthropic" and ANTHROPIC_API_KEY:
        return "anthropic"
    if AI_PROVIDER_PREFERENCE == "cohere" and COHERE_API_KEY:
        return "cohere"
    if COHERE_API_KEY:
        return "cohere"
    if ANTHROPIC_API_KEY:
        return "anthropic"
    return None


def active_ai_model() -> str:
    provider = active_ai_provider()
    if provider == "anthropic":
        return ANTHROPIC_VISION_MODEL
    if provider == "cohere":
        return COHERE_VISION_MODEL
    return COHERE_VISION_MODEL if AI_PROVIDER_PREFERENCE != "anthropic" else ANTHROPIC_VISION_MODEL


HAS_AI_KEY = bool(COHERE_API_KEY or ANTHROPIC_API_KEY)

# Serve canned diagnoses instead of calling a vision model, so the camera
# flow can be tested on a deployed backend with no API key and no charges.
# The answers are fixed text, not real analysis: every one is marked
# [DEV FAKE] in summary_for_partner so the rows can be found and
# deleted. Never leave this on once a real key is set - see
# app/fake_diagnosis.py.
FAKE_AI = os.getenv("GIGEZEE_FAKE_AI", "").strip().lower() in {
    "1", "true", "yes", "on"
}

# A real key is what the feature should run on; the fake is only a
# stand-in while there isn't one
if FAKE_AI and HAS_AI_KEY:
    FAKE_AI = False

# FAKE_AI must never be enabled in production - it serves canned answers
# instead of real AI analysis, which would mislead members and partners
if IS_PRODUCTION and FAKE_AI:
    raise RuntimeError(
        "GIGEZEE_FAKE_AI cannot be enabled in production. "
        "Set COHERE_API_KEY (or ANTHROPIC_API_KEY) and unset GIGEZEE_FAKE_AI for real diagnoses."
    )

# Speech to text for the app's voice buttons. The first of these with a key
# is used (app/speech_to_text.py).
#
# Microsoft Azure Speech: free hours each month on its F0 plan
AZURE_SPEECH_KEY = os.getenv("AZURE_SPEECH_KEY", "").strip()
AZURE_SPEECH_REGION = os.getenv("AZURE_SPEECH_REGION", "").strip().lower() or "centralindia"

# It becomes part of the address the key and recordings are sent to
if not AZURE_SPEECH_REGION.isalnum():
    raise RuntimeError("AZURE_SPEECH_REGION must be a region name such as centralindia")

# Sarvam (api.sarvam.ai)
SARVAM_API_KEY = os.getenv("SARVAM_API_KEY", "").strip()

# Gnani (api.vachana.ai). On its own, used only where the browser cannot
# listen for itself.
GNANI_API_KEY = os.getenv("GNANI_API_KEY", "").strip()

RAZORPAY_KEY_ID = os.getenv("RAZORPAY_KEY_ID")

RAZORPAY_KEY_SECRET = os.getenv("RAZORPAY_KEY_SECRET")

# Test keys: no real money moves
RAZORPAY_TEST_MODE = (RAZORPAY_KEY_ID or "").startswith("rzp_test_")

# GigEzee's RazorpayX account number. When set, partner withdrawals are
# paid out by RazorpayX straight away; otherwise staff pay them by hand
RAZORPAYX_ACCOUNT_NUMBER = os.getenv("RAZORPAYX_ACCOUNT_NUMBER", "").strip()

# It's all digits; anything else (e.g. a placeholder) counts as not set
if not RAZORPAYX_ACCOUNT_NUMBER.isdigit():
    RAZORPAYX_ACCOUNT_NUMBER = ""

# Flat fee the customer pays GigEzee on every booking (rupees)
TRUST_FEE = float(_setting("TRUST_FEE", "20"))

# GigEzee's share of the service price; extra parts are never commissioned
PLATFORM_COMMISSION_PERCENT = float(
    _setting("PLATFORM_COMMISSION_PERCENT", "10")
)

# backend/.env and the frontend's .env in the project root
_BACKEND_ENV = Path(__file__).resolve().parent.parent / ".env"
_FRONTEND_ENV = _BACKEND_ENV.parent.parent / ".env"


def firebase_project_id() -> Optional[str]:
    """
    Firebase project whose ID tokens the backend accepts.
    Read when needed rather than once at startup, so a value added to
    either .env file works without restarting the server. Falls back to
    the frontend's VITE_FIREBASE_PROJECT_ID, so it only has to be set once.
    """
    value = os.getenv("FIREBASE_PROJECT_ID")

    if value:
        return value.strip()

    for path in (_BACKEND_ENV, _FRONTEND_ENV):
        values = dotenv_values(path) if path.exists() else {}
        value = (
            values.get("FIREBASE_PROJECT_ID")
            or values.get("VITE_FIREBASE_PROJECT_ID")
        )

        if value and value.strip():
            os.environ["FIREBASE_PROJECT_ID"] = value.strip()
            return value.strip()

    return None

def env_setting(*names: str) -> Optional[str]:
    """
    The first of these settings that has a value, from the environment or
    either .env file (so a frontend VITE_ value only has to be set once).
    """
    for name in names:
        value = os.getenv(name)

        if value and value.strip():
            return value.strip()

    for path in (_BACKEND_ENV, _FRONTEND_ENV):
        values = dotenv_values(path) if path.exists() else {}

        for name in names:
            value = values.get(name)

            if value and value.strip():
                return value.strip()

    return None


# =========================================================
# PHONE BOOKING (offline mode)
# Customers without a smartphone book by calling GigEzee's number. The
# backend creates the same Firebase booking the app does, so partners
# get it in their usual portal. Phone bookings are paid in cash.
# =========================================================

# The number customers call, as shown on the landing page
IVR_PHONE_NUMBER = _setting("IVR_NUMBER", "")

# The public https address of this backend, used to check that a call
# webhook really came from the phone provider (e.g. https://api.gigezee.in)
IVR_PUBLIC_URL = (_setting("IVR_PUBLIC_URL", "") or "").rstrip("/")

# Twilio signs every webhook with the account's auth token
TWILIO_AUTH_TOKEN = os.getenv("TWILIO_AUTH_TOKEN")

# Business category Razorpay files each partner's Route linked account
# under (values from Razorpay's business category list)
ROUTE_BUSINESS_CATEGORY = _setting("ROUTE_CATEGORY", "services")

ROUTE_BUSINESS_SUBCATEGORY = _setting(
    "ROUTE_SUBCATEGORY", "repair_and_cleaning"
)


# ---------------------------------------------------------
# Partner escalations and penalties
# ---------------------------------------------------------

def _env_number(name: str, default: float) -> float:
    try:
        return float(_setting(name, str(default)))
    except (TypeError, ValueError):
        return float(default)


# GigEzee staff, by sign-in email (comma-separated). Users can't make
# themselves admins: the users.role column is set by the app itself.
ADMIN_EMAILS = {
    email.strip().lower()
    for email in (_setting("ADMIN_EMAILS", "") or "").split(",")
    if email.strip()
}

# Hours a partner has to reply to a customer's complaint
COMPLAINT_RESPONSE_HOURS = _env_number("GIGEZEE_COMPLAINT_RESPONSE_HOURS", 24)

# Hours after the booked time before an accepted job that hasn't
# started, or a started job that hasn't finished, is escalated
JOB_START_GRACE_HOURS = _env_number("GIGEZEE_JOB_START_GRACE_HOURS", 2)
JOB_FINISH_GRACE_HOURS = _env_number("GIGEZEE_JOB_FINISH_GRACE_HOURS", 12)

# Jobs booked before this date are never escalated automatically, so
# turning the feature on doesn't punish partners for old test bookings
ESCALATIONS_FROM = _setting("ESCALATIONS_FROM", "2026-10-03")

# A partner's first escalation in this window is a warning, the rest are
# strikes; this many strikes in the window suspends them
STRIKE_WINDOW_DAYS = _env_number("GIGEZEE_STRIKE_WINDOW_DAYS", 30)
STRIKES_TO_SUSPEND = int(_env_number("GIGEZEE_STRIKES_TO_SUSPEND", 3))
SUSPENSION_DAYS = _env_number("GIGEZEE_SUSPENSION_DAYS", 7)

# Reliability score: 100 minus these points per warning / strike from
# the last RELIABILITY_DAYS days. It lowers the partner's place in search.
RELIABILITY_DAYS = _env_number("GIGEZEE_RELIABILITY_DAYS", 90)
WARNING_POINTS = _env_number("GIGEZEE_WARNING_POINTS", 5)
STRIKE_POINTS = _env_number("GIGEZEE_STRIKE_POINTS", 20)

# How often the server looks for overdue jobs and unanswered complaints
ESCALATION_SWEEP_MINUTES = _env_number("GIGEZEE_ESCALATION_SWEEP_MINUTES", 10)

# An online partner whose app hasn't checked in for this long (closed,
# phone off, out of signal) is hidden from customers until it does. The
# app checks in every minute while open, so this allows for a few misses.
PARTNER_PRESENCE_MINUTES = _env_number("GIGEZEE_PARTNER_PRESENCE_MINUTES", 5)


# ---------------------------------------------------------
# Start-up check of the environment
# ---------------------------------------------------------

ERROR = "error"
WARNING = "warning"


def configuration_problems() -> list:
    """
    [(level, message)] for settings that are missing or unsafe. Messages
    name settings, never their values. In production (GIGEZEE_ENV=production)
    any "error" stops the server from starting: a server that can't verify
    payments or sign-ins should fail loudly at deploy time, not quietly on
    a customer's payment.
    """
    problems = []

    def need(condition: bool, level: str, message: str) -> None:
        if not condition:
            problems.append((level, message))

    strict = ERROR if IS_PRODUCTION else WARNING

    need(bool(DATABASE_URL), ERROR, "DATABASE_URL is not set: the server has no database.")

    secret = (os.getenv("GIGEZEE_SECRET_KEY") or "").strip()
    need(len(secret) >= 32, strict,
         "GIGEZEE_SECRET_KEY is missing or shorter than 32 characters. It signs evidence links and "
         "hashes verification codes; set it to a long random value.")

    need(bool(RAZORPAY_KEY_ID and RAZORPAY_KEY_SECRET), strict,
         "RAZORPAY_KEY_ID / RAZORPAY_KEY_SECRET are not set: online payments can't be taken or verified.")

    need(bool((os.getenv("RAZORPAY_WEBHOOK_SECRET") or "").strip()), strict,
         "RAZORPAY_WEBHOOK_SECRET is not set: Razorpay webhooks are refused, so a payment confirmed only "
         "by Razorpay (the app closed mid-payment) is never recorded.")

    need(bool(firebase_project_id()), ERROR,
         "FIREBASE_PROJECT_ID (or VITE_FIREBASE_PROJECT_ID) is not set: no sign-in can be verified.")

    if IS_PRODUCTION:
        need(bool(ALLOWED_ORIGINS), ERROR,
             "ALLOWED_ORIGINS is empty: browsers on the deployed web app and admin portal can't call the API.")
        need(not RAZORPAY_TEST_MODE, WARNING,
             "Razorpay is in test mode (rzp_test_ key) on a production server: no real money is collected.")
        need(not FAKE_AI, WARNING, "GIGEZEE_FAKE_AI is on in production: diagnoses are canned text.")
        need(all(origin.startswith("https://") for origin in ALLOWED_ORIGINS), WARNING,
             "ALLOWED_ORIGINS includes a non-https address.")

    need(bool(ADMIN_EMAILS), WARNING,
         "GIGEZEE_ADMIN_EMAILS is empty: nobody is a Super Admin, so staff can't be managed.")

    need(bool(env_setting("FIREBASE_SERVICE_ACCOUNT", "GOOGLE_APPLICATION_CREDENTIALS")), WARNING,
         "FIREBASE_SERVICE_ACCOUNT is not set: phone bookings, cash confirmations and partner links "
         "to the live booking database are off.")

    return problems
