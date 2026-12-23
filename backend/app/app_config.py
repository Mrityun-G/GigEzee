import threading
import time
from datetime import datetime

from sqlalchemy.orm import Session

from app.config import PLATFORM_COMMISSION_PERCENT, TRUST_FEE
from app.database import SessionLocal
from app.models.app_config import AppConfig


# =========================================================
# APP SETTINGS AND CONTENT (stored in the app_config table)
# The first start writes the defaults below; after that the database is
# the source of truth and staff change it from the admin screen.
# Numbers are read through setting(), cached for a short while so a
# payment doesn't need an extra query.
# =========================================================

# Fees and limits, with the range staff may set
SETTINGS = {
    # Flat fee the customer pays GigEzee on every booking (rupees)
    "trust_fee": {"default": TRUST_FEE, "min": 0, "max": 1000},
    # GigEzee's share of the service price (not of extra parts)
    "platform_commission_percent": {
        "default": PLATFORM_COMMISSION_PERCENT, "min": 0, "max": 50
    },
    # Smallest balance a partner can withdraw (rupees)
    "min_withdrawal": {"default": 100.0, "min": 1, "max": 100000},
    # GST added on top of a bill, half CGST and half SGST. Charged only
    # once a GSTIN is set below (see app/tax.py).
    "gst_percent": {"default": 18.0, "min": 0, "max": 28},

    # ---- Job verification codes (app/otp.py) ----
    # Minutes an arrival or completion code stays usable
    "otp_expiry_minutes": {"default": 10, "min": 2, "max": 60},
    # Wrong tries before a code locks
    "otp_max_attempts": {"default": 5, "min": 1, "max": 10},
    # New codes per booking and stage in any hour (each may be an SMS)
    "otp_max_issues_per_hour": {"default": 6, "min": 1, "max": 30},
    # 1: every new booking uses backend codes, even from older apps
    "require_server_otp": {"default": 0, "min": 0, "max": 1},

    # ---- Evidence (app/evidence_store.py) ----
    # Photos the partner must add before work can start / before asking
    # the customer for the completion code
    "evidence_min_before": {"default": 1, "min": 0, "max": 10},
    "evidence_min_after": {"default": 1, "min": 0, "max": 10},
    # How long evidence is kept before the retention purge may remove it
    "evidence_retention_days": {"default": 365, "min": 30, "max": 3650},

    # ---- Money ----
    # Days after payment within which a refund can be raised
    "refund_window_days": {"default": 30, "min": 1, "max": 365},
    # 1: partner withdrawals wait for a finance admin before paying out
    "payout_approval_required": {"default": 0, "min": 0, "max": 1},
    # 1: a refund must be approved by someone other than whoever raised it
    "refund_second_approver": {"default": 0, "min": 0, "max": 1},

    # ---- Trust and abuse limits ----
    # 1: a partner must have an approved ID check before they can be
    # booked (off until existing partners have been verified)
    "require_verified_partner": {"default": 0, "min": 0, "max": 1},
    # How far around the customer a job is offered to partners (km)
    "job_radius_km": {"default": 5, "min": 1, "max": 50},
    # New bookings one customer can make in any hour
    "max_bookings_per_hour": {"default": 10, "min": 1, "max": 100},

    # ---- Admin portal ----
    # Minutes without a request before a staff session ends
    "admin_session_idle_minutes": {"default": 30, "min": 5, "max": 240},
    # Authenticator-app codes at sign-in: 0 optional, 1 required for
    # Super Admins, 2 required for every staff member (app/staff_mfa.py)
    "admin_mfa_required": {"default": 0, "min": 0, "max": 2},

    # ---- Notifications (app/messaging.py) ----
    "sms_enabled": {"default": 1, "min": 0, "max": 1},
    "email_enabled": {"default": 1, "min": 0, "max": 1},
}

# How the platform settings above appear in the admin portal, and the
# permission needed to change each. Fees and GST keep their own form.
PLATFORM_SETTINGS = {
    "otp_expiry_minutes": {
        "group": "Job verification codes", "label": "Code lifetime (minutes)",
        "hint": "How long an arrival or completion code works after it is sent.",
        "permission": "settings", "step": 1,
    },
    "otp_max_attempts": {
        "group": "Job verification codes", "label": "Wrong tries allowed",
        "hint": "After this many wrong codes the code locks and a new one is needed.",
        "permission": "settings", "step": 1,
    },
    "otp_max_issues_per_hour": {
        "group": "Job verification codes", "label": "New codes per hour",
        "hint": "Per booking and stage. Each can be an SMS, so this also caps SMS cost.",
        "permission": "settings", "step": 1,
    },
    "require_server_otp": {
        "group": "Job verification codes", "label": "Require server codes for every booking",
        "hint": "Off: only bookings from the updated app use backend codes. Turn on once every phone runs the update.",
        "permission": "settings", "boolean": True,
    },
    "evidence_min_before": {
        "group": "Evidence", "label": "Before-service photos required",
        "hint": "The partner can't start work until this many are uploaded.",
        "permission": "settings", "step": 1,
    },
    "evidence_min_after": {
        "group": "Evidence", "label": "After-service photos required",
        "hint": "The partner can't ask for the completion code until this many are uploaded.",
        "permission": "settings", "step": 1,
    },
    "evidence_retention_days": {
        "group": "Evidence", "label": "Keep evidence for (days)",
        "hint": "After this, files may be purged unless the booking is disputed or under investigation.",
        "permission": "settings", "step": 1,
    },
    "refund_window_days": {
        "group": "Refunds and payouts", "label": "Refund window (days after payment)",
        "hint": "Refunds can't be raised for payments older than this.",
        "permission": "settings", "step": 1,
    },
    "payout_approval_required": {
        "group": "Refunds and payouts", "label": "Finance approves every withdrawal",
        "hint": "On: partner withdrawals wait for a finance admin, even when RazorpayX could pay at once.",
        "permission": "settings", "boolean": True,
    },
    "refund_second_approver": {
        "group": "Refunds and payouts", "label": "A second person approves refunds",
        "hint": "On: whoever raised a refund can't approve it; another finance admin must.",
        "permission": "staff", "boolean": True,
    },
    "require_verified_partner": {
        "group": "Trust and abuse limits", "label": "Only ID-verified partners can be booked",
        "hint": "On: partners without an approved ID check are hidden from customers and can't take jobs. Verify existing partners first.",
        "permission": "partners", "boolean": True,
    },
    "job_radius_km": {
        "group": "Trust and abuse limits", "label": "Send jobs to partners within (km)",
        "hint": "Every online partner this close to the customer is offered the job; the first to accept gets it. A partner who chose a shorter service radius keeps it.",
        "permission": "settings", "step": 1,
    },
    "max_bookings_per_hour": {
        "group": "Trust and abuse limits", "label": "New bookings per customer per hour",
        "hint": "Stops fake-booking floods. Extra attempts are refused and recorded as a security event.",
        "permission": "settings", "step": 1,
    },
    "admin_session_idle_minutes": {
        "group": "Admin portal", "label": "Sign out after idle (minutes)",
        "hint": "A staff session ends after this long without a request.",
        "permission": "staff", "step": 5,
    },
    "admin_mfa_required": {
        "group": "Admin portal", "label": "Two-step verification (0 optional, 1 Super Admins, 2 all staff)",
        "hint": "Staff it applies to must add an authenticator app at their next sign-in, then enter its code every time.",
        "permission": "staff", "step": 1,
    },
    "sms_enabled": {
        "group": "Notifications", "label": "Send SMS",
        "hint": "Codes and job updates by SMS, when an SMS provider is configured.",
        "permission": "settings", "boolean": True,
    },
    "email_enabled": {
        "group": "Notifications", "label": "Send email",
        "hint": "Payment, refund and complaint updates, and partners' check results and account changes, by email when SMTP is configured.",
        "permission": "settings", "boolean": True,
    },
}

# Text settings. An empty GSTIN means GigEzee isn't registered for GST
# yet, so no tax is charged.
TEXT_SETTINGS = {
    "gstin": "",
}

# Reasons added with the complaints and disputes upgrade. They are
# appended once to a database that still has the original list (see
# add_new_complaint_reasons); staff can rename them like any other.
NEW_COMPLAINT_REASONS = [
    {"value": "INCOMPLETE", "label": "Work left incomplete"},
    {"value": "DAMAGED_PROPERTY", "label": "Something was damaged"},
    {"value": "FAKE_COMPLETION", "label": "Marked done but not done"},
    {"value": "MISSING_EQUIPMENT", "label": "Equipment or parts missing"},
    {"value": "PAYMENT_ISSUE", "label": "Problem with the payment"},
    {"value": "REFUND_ISSUE", "label": "Problem with a refund"},
]

# Shown in the app. {trust_fee} and {commission_percent} in the FAQ are
# filled in with the current settings.
CONTENT = {
    "faq": [
        {
            "q": "How do I book a helper?",
            "a": 'From the Home screen, tap the job you need. Read what it covers, pick a date and time, then send it. Every partner online near you is told at once, and the first to accept is linked to you.'
        },
        {
            "q": "What is the Safety PIN for?",
            "a": "Each booking generates a 4-digit Safety PIN. Share it with your helper only after they arrive, to confirm you are handing over access to the verified person."
        },
        {
            "q": "How do I cancel or reschedule a booking?",
            "a": 'Until your helper accepts, you can tap "Cancel request" on the Requests tab. After that, use the in-app chat or call button to coordinate changes directly with your helper.'
        },
        {
            "q": "How does payment work?",
            "a": "Pricing is shown upfront on the booking screen, including a small trust fee. Extra parts are only added if you approve them. Once the job is done, you pay securely in the app with Razorpay (UPI, card or netbanking), and the bill is saved in Profile → Billing History."
        },
        {
            "q": "As a partner, how much do I earn from a job?",
            "a": "Each job shows what you would earn before you accept it. GigEzee keeps a {commission_percent}% commission on the job price, and every extra part you add is passed to you in full. The ₹{trust_fee} trust fee is paid by the customer, not you. Your share of each paid job joins your balance in Earnings → Payouts, and you withdraw it whenever you like."
        },
        {
            "q": "How do I rate a helper after service?",
            "a": 'Once your service is marked "Completed & Verified" on the Live Tracking screen, a rating card appears where you can give 1-5 stars and an optional comment.'
        },
        {
            "q": "How do I become a Service Partner?",
            "a": "Service Partners have their own account. Log out, open Service Partner Sign Up, and upload your Aadhaar, PAN and Voter ID (use a different email from your member account). After you log in, the Partner Dashboard lets you go online and receive nearby job requests."
        },
        {
            "q": "Is my personal information safe?",
            "a": "Yes. We only share the details needed to complete a booking. See our Terms & Policy page for the full privacy policy."
        },
    ],
    "terms": [
        {
            "title": "Terms of Service",
            "points": [
                "GigEzee connects residents with verified local service partners for household help. We are a booking platform, not the employer of any service partner.",
                "Bookings, once confirmed, form a direct agreement between the member and the service partner. Pricing shown at booking time is final unless additional work is agreed upon on-site.",
                "The Safety PIN system exists to confirm identity at arrival. Do not share it before the helper physically arrives at your location.",
                "Ratings and reviews must reflect genuine experiences. Misuse of the rating system may result in account restrictions.",
            ],
        },
        {
            "title": "Privacy Policy",
            "points": [
                "We collect only the information needed to facilitate bookings: name, contact details, location and service history.",
                "Your phone number and address are shared with a service partner only after a booking is confirmed.",
                "We do not sell personal data to third parties. Data may be used internally to improve safety, matching and support.",
                "You may request an update or deletion of your profile data at any time from the Edit Profile screen.",
            ],
        },
        {
            "title": "Cancellations & Refunds",
            "points": [
                "Bookings may be cancelled before a service partner arrives via in-app chat or call.",
                "The trust fee is non-refundable once a service partner has been assigned to your request.",
                "Disputes over completed work can be raised through in-app chat with your service partner.",
            ],
        },
    ],
    "offline_steps": [
        {"icon": "translate", "title": "Call and choose your language", "desc": "Tamil, Kannada or English. Your phone number is your account."},
        {"icon": "handyman", "title": "Pick a service and enter your pincode", "desc": "Press the number for the service, then type your 6-digit area pincode."},
        {"icon": "verified_user", "title": "Hear the price and confirm", "desc": "We find the nearest serviceman. Note down the 4-digit safety code we read out."},
        {"icon": "call", "title": "The serviceman calls you", "desc": "They call for your address. Give them the safety code only when they reach your home."},
        {"icon": "build", "title": "Extra parts need your approval", "desc": "If they need a part, call the same number to approve or decline it."},
        {"icon": "payments", "title": "Pay cash after the work", "desc": "Pay the serviceman the total you heard. Call again to rate them or report a problem."},
    ],
    # value is stored on complaints (and pressed by phone callers, see
    # app/ivr/flow.py), so staff edit labels and add reasons but keep values
    "complaint_reasons": [
        {"value": "NO_SHOW", "label": "Partner didn't turn up"},
        {"value": "LATE", "label": "Partner was very late"},
        {"value": "POOR_WORK", "label": "Work was poor or unfinished"},
        {"value": "OVERCHARGED", "label": "Charged more than agreed"},
        {"value": "BEHAVIOUR", "label": "Rude or unsafe behaviour"},
        {"value": "OTHER", "label": "Something else"},
    ] + NEW_COMPLAINT_REASONS,
}

CACHE_SECONDS = 30

_cache = {"values": {}, "loaded_at": 0.0}
_lock = threading.Lock()


def seed_app_config(db: Session) -> None:
    """Write the defaults for any key not in the database yet."""
    existing = {key for (key,) in db.query(AppConfig.key).all()}
    defaults = {
        **{key: spec["default"] for key, spec in SETTINGS.items()},
        **TEXT_SETTINGS,
        **CONTENT,
    }

    for key, value in defaults.items():
        if key not in existing:
            db.add(AppConfig(key=key, value=value, updated_by="default"))

    db.commit()


COMPLAINT_REASONS_MARKER = "complaint_reasons_v2_added"


def add_new_complaint_reasons(db: Session) -> None:
    """
    Append the reasons in NEW_COMPLAINT_REASONS to the stored list, once.
    A marker row records that it ran, so a reason staff later remove
    isn't added back on the next start.
    """
    if db.get(AppConfig, COMPLAINT_REASONS_MARKER) is not None:
        return

    row = db.get(AppConfig, "complaint_reasons")

    if row is not None and isinstance(row.value, list):
        present = {item.get("value") for item in row.value if isinstance(item, dict)}
        missing = [item for item in NEW_COMPLAINT_REASONS if item["value"] not in present]

        if missing:
            row.value = list(row.value) + missing
            row.updated_at = datetime.utcnow()
            row.updated_by = "upgrade"

    db.add(AppConfig(key=COMPLAINT_REASONS_MARKER, value=True, updated_by="upgrade"))
    db.commit()
    forget_cached_values()


def _values() -> dict:
    with _lock:
        if time.time() - _cache["loaded_at"] < CACHE_SECONDS and _cache["values"]:
            return _cache["values"]

    with SessionLocal() as db:
        values = {row.key: row.value for row in db.query(AppConfig).all()}

    with _lock:
        _cache["values"] = values
        _cache["loaded_at"] = time.time()

    return values


def forget_cached_values() -> None:
    with _lock:
        _cache["loaded_at"] = 0.0


def stored_value(key: str, default=None):
    """Any stored value by key (cached), or `default`."""
    try:
        return _values().get(key, default)
    except Exception:
        return default


def setting(key: str) -> float:
    try:
        return float(_values().get(key, SETTINGS[key]["default"]))
    except Exception:
        # The database is unreachable: the defaults keep payments working
        return float(SETTINGS[key]["default"])


def text_setting(key: str) -> str:
    try:
        return str(_values().get(key, TEXT_SETTINGS[key]) or "")
    except Exception:
        return TEXT_SETTINGS[key]


def content(key: str):
    try:
        return _values().get(key, CONTENT[key])
    except Exception:
        return CONTENT[key]


def save_value(db: Session, key: str, value, staff_email: str) -> None:
    row = db.get(AppConfig, key)

    if row is None:
        row = AppConfig(key=key)
        db.add(row)

    row.value = value
    row.updated_at = datetime.utcnow()
    row.updated_by = staff_email
    db.commit()
    forget_cached_values()
