"""
Who is allowed to see or change what.

app.auth proves *which Firebase account* made a request. This module turns
that into a GigEzee user and answers the next question: is this their own
data? Every router depends on something here, so a new endpoint can't
quietly ship without an owner check.
"""

from typing import Optional
from uuid import UUID

from fastapi import Depends, HTTPException, Request
from sqlalchemy import or_
from sqlalchemy.orm import Session, object_session

from app.auth import current_firebase_uid
from app.config import ADMIN_EMAILS
from app.database import get_db
from app.models.partner import Partner
from app.models.staff import StaffMember
from app.models.user import User


# =========================================================
# THE SIGNED-IN USER
# =========================================================

def signed_in_user(db: Session, firebase_uid: str) -> User:
    user = db.query(User).filter(User.firebase_uid == firebase_uid).first()

    if not user:
        raise HTTPException(status_code=404, detail="Account not found")

    return user


# A suspended account can still do these: pay what it owes, raise or
# follow a complaint, and delete itself
SUSPENDED_ALLOWED_PREFIXES = ("/payments/", "/complaints", "/users/me", "/me/notifications/read")

READ_METHODS = ("GET", "HEAD", "OPTIONS")


def suspended_error() -> HTTPException:
    return HTTPException(
        status_code=403,
        detail={
            "code": "account_suspended",
            "message": (
                "Your GigEzee account is suspended, so it can't make changes. "
                "Contact GigEzee support if you think this is a mistake."
            ),
        },
    )


def require_user(
    request: Request,
    firebase_uid: str = Depends(current_firebase_uid),
    db: Session = Depends(get_db)
) -> User:
    """
    FastAPI dependency: the GigEzee user behind the request. A suspended
    account can read its own data but not change anything, apart from
    paying, complaints and deleting itself.
    """
    user = signed_in_user(db, firebase_uid)

    if (
        getattr(user, "account_status", "ACTIVE") == "SUSPENDED"
        and request.method not in READ_METHODS
        and not request.url.path.startswith(SUSPENDED_ALLOWED_PREFIXES)
    ):
        raise suspended_error()

    return user


# =========================================================
# GigEzee STAFF
# Owners are the addresses in GIGEZEE_ADMIN_EMAILS. Owners add everyone
# else from the admin dashboard (the admin_staff table) with a role, and
# the role decides what they may do. Every check needs the email to be
# verified: the address is copied from the sign-in token, and an
# unverified one only proves somebody typed it.
# =========================================================

OWNER = "OWNER"
ADMIN = "ADMIN"
FINANCE = "FINANCE"
OPERATIONS = "OPERATIONS"
SUPPORT = "SUPPORT"
VIEWER = "VIEWER"

# What each permission lets a staff member do, in the dashboard's words
PERMISSIONS = {
    "view": "See dashboards and records",
    "documents": "Open partners' ID and police documents",
    "kyc_documents": "Open partners' KYC documents (Aadhaar, PAN, Voter ID, Police Certificate) - restricted to OWNER and OPERATIONS",
    "partners": "Verify, deactivate or reactivate partners",
    "trust": "Decide complaints and escalations",
    "emergency": "Assign and close emergency requests",
    "bookings": "Change bookings and reviews for customers",
    "finance": "Pay or reject withdrawals and see bank details",
    "services": "Change services and prices",
    "communications": "Read booking chats",
    "notify": "Send notifications to users",
    "export": "Download reports",
    "database": "Browse the raw database tables",
    "accounts": "Refresh sign-in data from Firebase",
    "settings": "Change app settings and content",
    "audit": "See the staff audit trail",
    "staff": "Add or remove staff, change roles and end sessions",
    "customers": "Suspend or restore customer accounts",
    "evidence": "Review job photos and videos",
    "verification_override": "Complete an arrival or completion step without the code",
    "refunds": "Approve and send refunds",
    "ledger": "Post ledger adjustments and rebuild the ledger",
}

# The built-in rights of each role. A Super Admin can adjust them in the
# portal (stored as the role_permissions setting); see effective_permissions.
DEFAULT_ROLE_PERMISSIONS = {
    OWNER: frozenset(PERMISSIONS),
    ADMIN: frozenset(PERMISSIONS) - {"staff", "kyc_documents"},
    FINANCE: frozenset({"view", "finance", "refunds", "ledger", "export"}),
    OPERATIONS: frozenset({
        "view", "partners", "documents", "kyc_documents", "bookings", "services", "evidence",
        "verification_override", "emergency", "customers", "trust",
        "communications", "export",
    }),
    SUPPORT: frozenset({"view", "trust", "emergency", "communications", "notify", "evidence"}),
    VIEWER: frozenset({"view"}),
}

# Kept under the old name: other modules read the role list from it
ROLE_PERMISSIONS = DEFAULT_ROLE_PERMISSIONS

ROLE_LABELS = {
    OWNER: "Super Admin",
    ADMIN: "Admin",
    FINANCE: "Finance Admin",
    OPERATIONS: "Operations Admin",
    SUPPORT: "Support Admin",
    VIEWER: "Viewer",
}

ROLE_DESCRIPTIONS = {
    OWNER: "Everything, including staff, roles and sessions. Super Admins are set in GIGEZEE_ADMIN_EMAILS.",
    ADMIN: "Everything except managing staff.",
    FINANCE: "Payments, refunds, payouts, the ledger and report downloads.",
    OPERATIONS: "Partners, verification, bookings, evidence, services and customer accounts.",
    SUPPORT: "Complaints, evidence review, emergencies, booking chats and notifications.",
    VIEWER: "Read-only access to the dashboards.",
}

# Only a Super Admin ever has these, whatever the overrides say
OWNER_ONLY = frozenset({"staff"})

# Every role keeps these, so nobody can be locked out of the portal
ALWAYS = frozenset({"view"})

ROLE_PERMISSIONS_KEY = "role_permissions"


def permission_overrides() -> dict:
    """{role: [permission, ...]} saved by a Super Admin, or {}."""
    from app.app_config import stored_value

    value = stored_value(ROLE_PERMISSIONS_KEY, {})
    return value if isinstance(value, dict) else {}


def effective_permissions(role: Optional[str]) -> frozenset:
    if role not in DEFAULT_ROLE_PERMISSIONS:
        return frozenset()

    if role == OWNER:
        return DEFAULT_ROLE_PERMISSIONS[OWNER]

    override = permission_overrides().get(role)

    if not isinstance(override, list):
        return DEFAULT_ROLE_PERMISSIONS[role]

    chosen = {item for item in override if item in PERMISSIONS} - OWNER_ONLY
    return frozenset(chosen | ALWAYS)


def staff_role(user: Optional[User]) -> Optional[str]:
    """The user's staff role, or None when they aren't staff."""
    if user is None or not getattr(user, "email_verified", False):
        return None

    email = (user.email or "").strip().lower()

    if not email:
        return None

    if email in ADMIN_EMAILS:
        return OWNER

    db = object_session(user)

    if db is None:
        return None

    member = db.get(StaffMember, email)

    if member and member.active and member.role in DEFAULT_ROLE_PERMISSIONS:
        return member.role

    return None


def is_admin(user: User) -> bool:
    """Any GigEzee staff member, whatever their role."""
    return staff_role(user) is not None


def has_permission(user: User, permission: str) -> bool:
    role = staff_role(user)
    return bool(role) and permission in effective_permissions(role)


def client_ip(request: Optional[Request]) -> Optional[str]:
    """
    The caller's address, for the audit trail. Render sits behind a proxy;
    the address it saw is the trusted one. The first X-Forwarded-For entry
    is whatever the caller sent, so it is never used (BUG-23).
    """
    if request is None:
        return None

    from app.rate_limit import client_address

    address = client_address(request)
    return address if address and address != "unknown" else None


# What staff can still reach before setting up a required authenticator:
# their own session and the set-up itself
MFA_SETUP_PATHS = ("/admin/session", "/admin/session/end")
MFA_SETUP_PREFIX = "/admin/mfa"


def _staff_or_403(user: User, request: Request) -> str:
    from app import admin_sessions, staff_mfa

    role = staff_role(user)

    if not role:
        raise HTTPException(status_code=403, detail="GigEzee staff only")

    # The Firebase token says who this is; the session says they are still
    # signed in to the portal (see app/admin_sessions.py)
    if admin_sessions.REQUIRED:
        session = admin_sessions.check(
            object_session(user), user, request.headers.get(admin_sessions.HEADER)
        )
        user.admin_session_id = session.id

    path = request.url.path

    if (
        staff_mfa.required_for(role)
        and path not in MFA_SETUP_PATHS
        and not path.startswith(MFA_SETUP_PREFIX)
        and not staff_mfa.is_enabled(staff_mfa.record_for(object_session(user), user.email or ""))
    ):
        raise HTTPException(
            status_code=403,
            detail={
                "code": "mfa_enrollment_required",
                "message": "Set up two-step verification to continue. Your role requires it.",
            },
        )

    # Read by app.audit when the endpoint records what this person did
    user.audit_ip = client_ip(request)

    return role


def require_admin(request: Request, user: User = Depends(require_user)) -> User:
    """Any staff member. Use require_permission for anything that changes data."""
    _staff_or_403(user, request)
    return user


def require_permission(permission: str):
    """FastAPI dependency: a staff member whose role includes `permission`."""
    if permission not in PERMISSIONS:
        raise ValueError(f"Unknown permission {permission}")

    def dependency(request: Request, user: User = Depends(require_user)) -> User:
        role = _staff_or_403(user, request)

        if permission not in effective_permissions(role):
            raise HTTPException(
                status_code=403,
                detail=(
                    f"Your role ({ROLE_LABELS[role]}) can't do this: "
                    f"{PERMISSIONS[permission].lower()}."
                )
            )

        return user

    return dependency


# =========================================================
# PARTNERS
# =========================================================

def resolve_partner(db: Session, identifier: UUID):
    """The partner named by either partners.id or their users.id."""
    return db.query(Partner).filter(
        or_(Partner.id == identifier, Partner.user_id == identifier)
    ).first()


def partner_or_404(db: Session, identifier: UUID) -> Partner:
    partner = resolve_partner(db, identifier)

    if not partner:
        raise HTTPException(status_code=404, detail="Partner not found")

    return partner


def owns_partner(user: User, partner: Partner) -> bool:
    return partner.user_id == user.id


def require_own_partner(
    db: Session,
    user: User,
    identifier: UUID
) -> Partner:
    """
    The partner record at `identifier`, but only if the caller is that
    partner (or staff allowed to manage partners). Used for everything
    that changes a partner's own settings, money or documents.
    """
    partner = partner_or_404(db, identifier)

    if not owns_partner(user, partner) and not has_permission(user, "partners"):
        raise HTTPException(
            status_code=403,
            detail="You can only change your own partner profile."
        )

    return partner


# =========================================================
# RECORDS BELONGING TO EITHER SIDE OF A BOOKING
# =========================================================

def require_booking_party(db: Session, user: User, booking) -> None:
    """
    Bookings are private to the customer, the assigned partner and
    GigEzee staff. Anyone else gets a 403.
    """
    if is_admin(user):
        return

    if booking.user_id == user.id:
        return

    partner = db.query(Partner).filter(Partner.user_id == user.id).first()

    if partner and booking.partner_id == partner.id:
        return

    raise HTTPException(
        status_code=403,
        detail="This booking isn't yours."
    )


def require_self(user: User, user_id: UUID) -> None:
    """A profile is readable and writable by its owner and staff only."""
    if user.id != user_id and not is_admin(user):
        raise HTTPException(
            status_code=403,
            detail="You can only view or change your own profile."
        )
