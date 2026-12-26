"""
The admin dashboard: signing staff in, the overview, live activity, system
health, staff roles and the audit trail. The other sections are in
admin_people.py, admin_ops.py, admin_money.py and admin_insight.py.

Everything here is staff-only. Reading needs any staff role; changing
anything needs the permission named on the endpoint (see app/authz.py).
"""

import os
import platform
import time
from datetime import datetime, timedelta
from typing import Literal, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import and_, case, func, inspect, text
from sqlalchemy.orm import Session, aliased, object_session

import app.authz as authz
from app import admin_sessions, audit, google_storage, security_events, staff_mfa
from app.admin_common import (
    by_day, day_keys, iso, money, number, page_of, paginate, paging, text_search,
)
from app.app_config import save_value, setting, text_setting
from app.auth import current_firebase_claims, sign_in_provider, token_email
from app.authz import (
    ALWAYS, DEFAULT_ROLE_PERMISSIONS, OWNER, OWNER_ONLY, PERMISSIONS,
    ROLE_DESCRIPTIONS, ROLE_LABELS, ROLE_PERMISSIONS, ROLE_PERMISSIONS_KEY,
    client_ip, effective_permissions, has_permission, permission_overrides,
    require_admin, require_permission,
)
from app.config import (
    ALLOWED_ORIGINS, ANTHROPIC_API_KEY, AZURE_SPEECH_KEY, COHERE_API_KEY, COMPLAINT_RESPONSE_HOURS,
    ESCALATION_SWEEP_MINUTES, ESCALATIONS_FROM, FAKE_AI, GNANI_API_KEY, SARVAM_API_KEY,
    IVR_PHONE_NUMBER, IVR_PUBLIC_URL, JOB_FINISH_GRACE_HOURS,
    JOB_START_GRACE_HOURS, PARTNER_PRESENCE_MINUTES, RAZORPAY_KEY_ID,
    RAZORPAY_KEY_SECRET, RAZORPAY_TEST_MODE, RAZORPAYX_ACCOUNT_NUMBER,
    RELIABILITY_DAYS, ROUTE_BUSINESS_CATEGORY, ROUTE_BUSINESS_SUBCATEGORY,
    STRIKE_POINTS, STRIKE_WINDOW_DAYS, STRIKES_TO_SUSPEND, SUPABASE_SERVICE_ROLE_KEY,
    SUPABASE_URL, SUSPENSION_DAYS, TWILIO_AUTH_TOKEN, WARNING_POINTS,
    active_ai_provider, env_setting, firebase_project_id,
)
from app.database import get_db
from app.models.booking import Booking
from app.models.booking_detail import BookingDetail
from app.models.client_error import ClientError
from app.models.diagnosis import Diagnosis
from app.models.emergency import EmergencyRequest
from app.models.escalation import Complaint
from app.models.partner import Partner
from app.models.payout import PartnerWithdrawal
from app.models.review import Review
from app.models.service import Service
from app.models.staff import AdminAuditLog, AdminSession, StaffMember, UserSignIn
from app.models.user import User
from app.presence import presence_cutoff
from app.rate_limit import AUTH_LIMIT, READ_LIMIT, WRITE_LIMIT
from app.sign_ins import provider_label, record_sign_in


router = APIRouter(prefix="/admin", tags=["Admin dashboard"])

# Roughly when this server process started, for the uptime figure
STARTED_AT = datetime.utcnow()

OPEN_COMPLAINTS = ("OPEN", "RESPONDED", "NEEDS_REVIEW")
CLOSED_EMERGENCIES = ("RESOLVED", "CANCELLED")
OPEN_WITHDRAWALS = ("REQUESTED", "PROCESSING")


def not_deleted():
    return ~User.firebase_uid.startswith("deleted:")


def staff_profile(user: User, role: str) -> dict:
    db = object_session(user)
    mfa_on = bool(db) and staff_mfa.is_enabled(staff_mfa.record_for(db, user.email or ""))
    mfa_required = staff_mfa.required_for(role)

    return {
        "user_id": user.id,
        "email": user.email,
        "name": user.name,
        "avatar": user.avatar,
        "role": role,
        "role_label": ROLE_LABELS[role],
        "permissions": sorted(effective_permissions(role)),
        "owner_from_environment": (user.email or "").strip().lower() in authz.ADMIN_EMAILS,
        "sign_in_provider": user.sign_in_provider,
        "sign_in_label": provider_label(user.sign_in_provider),
        "mfa_enabled": mfa_on,
        "mfa_required": mfa_required,
        # The portal shows the set-up screen before anything else
        "mfa_enrollment_required": mfa_required and not mfa_on,
    }


# =========================================================
# SIGNING IN
# =========================================================

def unverified_email_error() -> HTTPException:
    return HTTPException(
        status_code=403,
        detail={
            "code": "email_unverified",
            "message": (
                "Verify your email address first. Staff access needs a "
                "verified email, so we've asked you to confirm it."
            ),
        },
    )


class StartSessionInput(BaseModel):
    # The authenticator code, for staff with two-step verification on
    mfa_code: Optional[str] = Field(default=None, max_length=12)


def mfa_error(error: staff_mfa.MfaError) -> HTTPException:
    status = 429 if error.code == "mfa_locked" else 401
    return HTTPException(status_code=status, detail={"code": error.code, "message": error.message})


@router.post("/session")
def start_session(
    request: Request,
    data: Optional[StartSessionInput] = None,
    claims: dict = Depends(current_firebase_claims),
    user_agent: Optional[str] = Header(default=None),
    db: Session = Depends(get_db),
):
    """
    Called by the dashboard right after Firebase sign-in. Checks the
    verified email on the token against the staff list, makes sure the
    staff member has a GigEzee account row (the staff endpoints are keyed
    on it), checks the authenticator code when two-step verification is
    on, records the sign-in and returns what their role allows.
    """
    email = token_email(claims)

    if not email:
        security_events.record(
            "admin.login_failed", security_events.INFO, request=request,
            summary="Admin sign-in refused: the sign-in has no email address",
            details={"provider": sign_in_provider(claims)},
        )
        raise HTTPException(status_code=403, detail="This sign-in has no email address.")

    # Checked before the staff list, so this answer says nothing about
    # whether the address is a staff one
    if not claims.get("email_verified"):
        security_events.record(
            "admin.login_failed", security_events.INFO, request=request, email=email,
            summary="Admin sign-in refused: email not verified",
        )
        raise unverified_email_error()

    lowered = email.lower()
    role = OWNER if lowered in authz.ADMIN_EMAILS else None

    if role is None:
        member = db.get(StaffMember, lowered)
        role = member.role if member and member.active and member.role in ROLE_PERMISSIONS else None

    if role is None:
        security_events.record(
            "admin.login_failed", security_events.WARNING, request=request, email=lowered,
            summary="Admin sign-in refused: not on the staff list",
            details={"provider": sign_in_provider(claims)},
        )
        raise HTTPException(
            status_code=403,
            detail=(
                "This account isn't on GigEzee's staff list. An owner can add "
                "you under Admin & Permissions."
            ),
        )

    # Two-step verification: the code is checked before any session exists
    if staff_mfa.is_enabled(staff_mfa.record_for(db, lowered)):
        mfa_code = data.mfa_code if data else None
        mfa_verified = False
        error = None

        if mfa_code:
            # A backup recovery code is 8 letters/digits; TOTP codes are 6 digits
            text = mfa_code.strip()
            is_recovery_format = len(text) == 8 and text.isalnum()

            if is_recovery_format and staff_mfa.has_recovery_codes(db, lowered):
                if staff_mfa.verify_recovery_code(db, lowered, mfa_code):
                    mfa_verified = True
                    security_events.record("admin.mfa_recovery_used", security_events.INFO, request=request,
                                           email=lowered,
                                           summary="Admin signed in using backup recovery code", db=db)

            if not mfa_verified:
                try:
                    staff_mfa.verify(db, lowered, mfa_code)
                    mfa_verified = True
                except staff_mfa.MfaError as caught:
                    # Keep the actual reason (locked, invalid, ...) for the reply
                    error = caught
        else:
            error = staff_mfa.MfaError(
                "mfa_required", "Enter the 6-digit code from your authenticator app, or a backup recovery code.")

        if not mfa_verified:
            # The wrong-code count must be saved, or the lock never comes
            db.commit()

            if error.code != "mfa_required":
                security_events.record(
                    "admin.mfa_failed",
                    security_events.CRITICAL if error.code == "mfa_locked" else security_events.WARNING,
                    request=request, email=lowered,
                    summary=("Admin authenticator codes locked after repeated wrong codes"
                             if error.code == "mfa_locked" else "Wrong authenticator code at admin sign-in"),
                    details={"outcome": error.code},
                )
            raise mfa_error(error)

    user = db.query(User).filter(User.firebase_uid == claims["sub"]).first()

    if user is None:
        clash = db.query(User).filter(func.lower(User.email) == lowered).first()

        if clash is not None:
            raise HTTPException(
                status_code=409,
                detail=(
                    "This email already has a GigEzee account with another "
                    "sign-in method. Sign in the way you usually do."
                ),
            )

        user = User(
            firebase_uid=claims["sub"],
            name=(claims.get("name") or email.split("@")[0])[:100],
            email=email,
            avatar=claims.get("picture"),
            role="MEMBER",
        )
        db.add(user)
    elif (user.email or "").strip().lower() != lowered:
        # The address changed in Firebase; staff checks read this column
        taken = db.query(User).filter(
            func.lower(User.email) == lowered, User.id != user.id
        ).first()

        if taken is not None:
            raise HTTPException(
                status_code=409,
                detail="Another GigEzee account already uses this email.",
            )

        user.email = email

    record_sign_in(db, user, claims, "admin", user_agent)
    db.flush()

    # Signing in again from the same browser replaces its old session
    previous = admin_sessions.current(db, user, request.headers.get(admin_sessions.HEADER))

    if previous is not None:
        admin_sessions.revoke(previous, lowered, "replaced by a new sign-in")

    # A sign-in alert: staff access from an address this account hasn't
    # used before (the first sign-in ever is not an alert)
    address = client_ip(request)
    earlier = db.query(AdminSession.ip_address).filter(AdminSession.staff_email == lowered).limit(200).all()
    known = {row[0] for row in earlier if row[0]}

    if earlier and address and address not in known:
        security_events.record(
            "admin.login_new_address", security_events.WARNING, request=request, user=user, email=lowered,
            summary=f"{ROLE_LABELS[role]} signed in to the admin portal from a new address",
            details={"role": role, "provider": sign_in_provider(claims), "known_addresses": len(known)},
            db=db,
        )

    session, token = admin_sessions.start(db, user, lowered, address, user_agent)

    user.audit_ip = client_ip(request)
    audit.record(
        db, user, "session.start", "staff", lowered,
        f"Signed in to the admin dashboard ({provider_label(sign_in_provider(claims))})",
        {"provider": sign_in_provider(claims), "session_id": session.id},
    )
    db.commit()
    db.refresh(user)

    return {
        **staff_profile(user, role),
        "session_token": token,
        "session_expires_at": iso(session.expires_at),
        "session_idle_minutes": setting("admin_session_idle_minutes"),
    }


@router.get("/session")
def current_session(admin: User = Depends(require_admin)):
    return {
        **staff_profile(admin, authz.staff_role(admin)),
        "session_idle_minutes": setting("admin_session_idle_minutes"),
    }


@router.post("/session/end")
def end_session(
    request: Request,
    claims: dict = Depends(current_firebase_claims),
    db: Session = Depends(get_db),
):
    """Sign out: the session's token stops working at once."""
    user = db.query(User).filter(User.firebase_uid == claims["sub"]).first()

    if user is None:
        return {"ended": False}

    session = admin_sessions.current(db, user, request.headers.get(admin_sessions.HEADER))

    if session is None or session.revoked_at is not None:
        return {"ended": False}

    admin_sessions.revoke(session, session.staff_email, "signed out")
    user.audit_ip = client_ip(request)
    audit.record(db, user, "session.end", "staff", session.staff_email, "Signed out of the admin dashboard",
                 {"session_id": session.id})
    db.commit()

    return {"ended": True}


def session_entry(row: AdminSession, current_id=None) -> dict:
    return {
        "id": row.id,
        "staff_email": row.staff_email,
        "created_at": iso(row.created_at),
        "last_seen_at": iso(row.last_seen_at),
        "expires_at": iso(row.expires_at),
        "revoked_at": iso(row.revoked_at),
        "revoked_by": row.revoked_by,
        "revoke_reason": row.revoke_reason,
        "ip_address": row.ip_address,
        "user_agent": row.user_agent,
        "live": admin_sessions.is_live(row),
        "current": current_id is not None and row.id == current_id,
    }


@router.get("/sessions")
def list_sessions(
    live_only: bool = True,
    staff: Optional[str] = None,
    pages: tuple = Depends(paging),
    admin: User = Depends(require_permission("staff")),
    db: Session = Depends(get_db),
):
    page, page_size = pages
    query = db.query(AdminSession)

    if live_only:
        query = query.filter(AdminSession.revoked_at.is_(None), AdminSession.expires_at > datetime.utcnow())

    if staff:
        query = query.filter(AdminSession.staff_email == staff.strip().lower())

    rows, total = paginate(query.order_by(AdminSession.last_seen_at.desc()), page, page_size)
    current_id = getattr(admin, "admin_session_id", None)

    items = [session_entry(row, current_id) for row in rows]

    if live_only:
        items = [item for item in items if item["live"]]

    return page_of(items, total, page, page_size)


class RevokeInput(BaseModel):
    reason: str = Field(min_length=3, max_length=200)


@router.post("/sessions/{session_id}/revoke")
def revoke_session(
    session_id: str,
    data: RevokeInput,
    admin: User = Depends(require_permission("staff")),
    db: Session = Depends(get_db),
):
    from app.admin_common import as_uuid

    row = db.get(AdminSession, as_uuid(session_id)) if as_uuid(session_id) else None

    if row is None:
        raise HTTPException(status_code=404, detail="Session not found")

    if row.revoked_at is not None:
        raise HTTPException(status_code=409, detail="This session has already ended.")

    admin_sessions.revoke(row, (admin.email or "").lower(), f"revoked: {data.reason.strip()}")
    audit.record(
        db, admin, "session.revoke", "staff", row.staff_email,
        f"Ended a session of {row.staff_email}: {data.reason.strip()}",
        {"session_id": row.id},
    )
    db.commit()

    return session_entry(row)


# =========================================================
# TWO-STEP VERIFICATION (app/staff_mfa.py)
# Open to every staff member for their own account, even before they have
# set it up when it is required (see authz.MFA_SETUP_PATHS).
# =========================================================

class MfaCodeInput(BaseModel):
    code: str = Field(min_length=6, max_length=12)


def staff_email_of(admin: User) -> str:
    return (admin.email or "").strip().lower()


@router.get("/mfa")
def mfa_status(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    row = staff_mfa.record_for(db, staff_email_of(admin))
    role = authz.staff_role(admin)

    return {
        "enabled": staff_mfa.is_enabled(row),
        "pending": bool(row and not row.enabled_at),
        "enabled_at": iso(row.enabled_at) if row else None,
        "required": staff_mfa.required_for(role),
        "level": int(setting("admin_mfa_required")),
    }


@router.post("/mfa/setup")
def mfa_setup(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    """A new secret to add to an authenticator app. Not on until confirmed."""
    try:
        secret, uri = staff_mfa.begin_setup(db, staff_email_of(admin))
    except staff_mfa.MfaError as error:
        raise HTTPException(status_code=409, detail={"code": error.code, "message": error.message})

    audit.record(db, admin, "mfa.setup_started", "staff", staff_email_of(admin),
                 "Started setting up two-step verification")
    db.commit()

    # Shown once, to its owner; never logged or stored in the clear
    return {"secret": secret, "otpauth_uri": uri, "issuer": staff_mfa.ISSUER, "digits": staff_mfa.DIGITS,
            "period": staff_mfa.STEP_SECONDS}


@router.post("/mfa/confirm")
def mfa_confirm(
    data: MfaCodeInput,
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    email = staff_email_of(admin)

    try:
        staff_mfa.confirm_setup(db, email, data.code)
    except staff_mfa.MfaError as error:
        db.commit()
        raise mfa_error(error) if error.code in ("mfa_invalid", "mfa_locked") else HTTPException(
            status_code=409, detail={"code": error.code, "message": error.message})

    audit.record(db, admin, "mfa.enabled", "staff", email, "Turned on two-step verification")
    security_events.record("admin.mfa_enabled", security_events.INFO, request=request, user=admin,
                           summary="Two-step verification turned on", db=db)
    db.commit()

    return {"enabled": True}


@router.post("/mfa/disable")
def mfa_disable(
    data: MfaCodeInput,
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Turning it off needs a current code, and isn't allowed where it's required."""
    email = staff_email_of(admin)

    if staff_mfa.required_for(authz.staff_role(admin)):
        raise HTTPException(status_code=409, detail="Two-step verification is required for your role, so it can't be turned off.")

    try:
        staff_mfa.verify(db, email, data.code)
    except staff_mfa.MfaError as error:
        db.commit()
        raise mfa_error(error)

    staff_mfa.remove(db, email)
    audit.record(db, admin, "mfa.disabled", "staff", email, "Turned off two-step verification")
    security_events.record("admin.mfa_disabled", security_events.WARNING, request=request, user=admin,
                           summary="Two-step verification turned off", db=db)
    db.commit()

    return {"enabled": False}


@router.post("/mfa/recovery/generate")
def mfa_generate_recovery(
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Generate new backup recovery codes. Shown once, then never again."""
    email = staff_email_of(admin)
    codes = staff_mfa.generate_recovery_codes(db, email)
    audit.record(db, admin, "mfa.recovery_generated", "staff", email,
                 "Generated new backup recovery codes")
    security_events.record("admin.mfa_recovery_generated", security_events.INFO, request=request, user=admin,
                           summary="Backup recovery codes generated", db=db)
    db.commit()
    return {"codes": codes, "warning": "Save these codes securely. Each can be used once. They will not be shown again."}


@router.post("/mfa/recovery/verify")
def mfa_verify_recovery(
    data: MfaCodeInput,
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Verify a backup recovery code (one-time use)."""
    email = staff_email_of(admin)
    if staff_mfa.verify_recovery_code(db, email, data.code):
        audit.record(db, admin, "mfa.recovery_used", "staff", email,
                     "Used a backup recovery code to sign in")
        security_events.record("admin.mfa_recovery_used", security_events.INFO, request=request, user=admin,
                               summary="Backup recovery code used for sign-in", db=db)
        db.commit()
        return {"verified": True}

    audit.record(db, admin, "mfa.recovery_failed", "staff", email,
                 "Invalid or used backup recovery code")
    security_events.record("admin.mfa_recovery_failed", security_events.WARNING, request=request, user=admin,
                           summary="Invalid backup recovery code", db=db)
    db.commit()
    raise HTTPException(status_code=401, detail="Invalid or already used recovery code")


@router.get("/mfa/recovery/status")
def mfa_recovery_status(
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Check if recovery codes are available."""
    email = staff_email_of(admin)
    has_codes = staff_mfa.has_recovery_codes(db, email)
    return {"has_recovery_codes": has_codes}


class MfaResetInput(BaseModel):
    reason: str = Field(min_length=3, max_length=200)


@router.post("/staff/{email}/mfa/reset")
def mfa_reset(
    email: str,
    data: MfaResetInput,
    request: Request,
    admin: User = Depends(require_permission("staff")),
    db: Session = Depends(get_db),
):
    """A Super Admin clears someone's authenticator (a lost phone). Their sessions end too."""
    target = email.strip().lower()

    if not staff_mfa.remove(db, target):
        raise HTTPException(status_code=404, detail="That staff member hasn't set up two-step verification.")

    ended = admin_sessions.revoke_all_for(db, target, staff_email_of(admin), "two-step verification reset")
    audit.record(db, admin, "mfa.reset", "staff", target,
                 f"Reset two-step verification for {target}: {data.reason.strip()}",
                 {"sessions_ended": ended})
    security_events.record("admin.mfa_reset", security_events.WARNING, request=request, user=admin,
                           summary=f"Two-step verification reset for {target}",
                           details={"target": target, "sessions_ended": ended}, db=db)
    db.commit()

    return {"reset": True, "sessions_ended": ended}


# =========================================================
# MFA RECOVERY CODES (app/staff_mfa.py)
# =========================================================

class RecoveryGenerateInput(BaseModel):
    pass


class RecoveryVerifyInput(BaseModel):
    code: str = Field(min_length=8, max_length=8, pattern=r"^[A-Z2-7]+$")


@router.post("/mfa/recovery/generate")
def mfa_generate_recovery(
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Generate new backup recovery codes. Shown once, then never again."""
    email = staff_email_of(admin)
    codes = staff_mfa.generate_recovery_codes(db, email)

    audit.record(db, admin, "mfa.recovery_generated", "staff", email,
                 "Generated new backup recovery codes")
    security_events.record("admin.mfa_recovery_generated", security_events.INFO, request=request, user=admin,
                           summary="Backup recovery codes generated", db=db)
    db.commit()

    return {"codes": codes}


@router.post("/mfa/recovery/verify")
def mfa_verify_recovery(
    data: RecoveryVerifyInput,
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Verify a backup recovery code (one-time use)."""
    email = staff_email_of(admin)

    if staff_mfa.verify_recovery_code(db, email, data.code):
        audit.record(db, admin, "mfa.recovery_used", "staff", email,
                     "Used a backup recovery code to sign in")
        security_events.record("admin.mfa_recovery_used", security_events.INFO, request=request, user=admin,
                               summary="Backup recovery code used for sign-in", db=db)
        db.commit()
        return {"valid": True}

    audit.record(db, admin, "mfa.recovery_failed", "staff", email,
                 "Invalid or used backup recovery code")
    security_events.record("admin.mfa_recovery_failed", security_events.WARNING, request=request, user=admin,
                           summary="Invalid backup recovery code", db=db)
    raise HTTPException(status_code=401, detail="Invalid or already used recovery code")


@router.get("/mfa/recovery/status")
def mfa_recovery_status(
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Check if recovery codes are available."""
    email = staff_email_of(admin)
    has_codes = staff_mfa.has_recovery_codes(db, email)
    return {"has_recovery_codes": has_codes}


# =========================================================
# SECURITY EVENTS (app/security_events.py)
# =========================================================

@router.get("/security/events")
def security_event_list(
    event_type: Optional[str] = None,
    severity: Optional[Literal["info", "warning", "critical"]] = None,
    q: Optional[str] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    pages: tuple = Depends(paging),
    admin: User = Depends(require_permission("audit")),
    db: Session = Depends(get_db),
):
    from app.admin_common import parse_day
    from app.models.security import SecurityEvent

    page, page_size = pages
    query = db.query(SecurityEvent)

    if event_type:
        query = query.filter(SecurityEvent.event_type == event_type)

    if severity:
        query = query.filter(SecurityEvent.severity == severity)

    search = text_search(q, SecurityEvent.ip_address, SecurityEvent.email, SecurityEvent.path,
                         SecurityEvent.summary, SecurityEvent.request_id)

    if search is not None:
        query = query.filter(search)

    start, end = parse_day(date_from), parse_day(date_to, end=True)

    if start:
        query = query.filter(SecurityEvent.created_at >= start)

    if end:
        query = query.filter(SecurityEvent.created_at < end)

    rows, total = paginate(query.order_by(SecurityEvent.created_at.desc()), page, page_size)

    since = datetime.utcnow() - timedelta(hours=24)
    counts = (
        db.query(SecurityEvent.event_type, SecurityEvent.severity, func.count())
        .filter(SecurityEvent.created_at >= since)
        .group_by(SecurityEvent.event_type, SecurityEvent.severity)
        .all()
    )

    return page_of(
        [
            {
                "id": row.id,
                "created_at": iso(row.created_at),
                "event_type": row.event_type,
                "severity": row.severity,
                "ip_address": row.ip_address,
                "user_id": row.user_id,
                "email": row.email,
                "method": row.method,
                "path": row.path,
                "request_id": row.request_id,
                "summary": row.summary,
                "details": row.details,
            }
            for row in rows
        ],
        total, page, page_size,
        last_24h=[
            {"event_type": event, "severity": level, "count": count}
            for event, level, count in sorted(counts, key=lambda item: -item[2])
        ],
    )


# =========================================================
# OVERVIEW
# =========================================================

def money_totals(db: Session, *filters) -> dict:
    row = db.query(
        func.count(BookingDetail.booking_id),
        func.coalesce(func.sum(BookingDetail.amount_paid), 0),
        func.coalesce(func.sum(BookingDetail.trust_fee), 0),
        func.coalesce(func.sum(BookingDetail.commission_amount), 0),
        func.coalesce(func.sum(BookingDetail.partner_payout), 0),
        func.coalesce(func.sum(
            func.coalesce(BookingDetail.cgst_amount, 0)
            + func.coalesce(BookingDetail.sgst_amount, 0)
        ), 0),
    ).filter(BookingDetail.payment_status == "PAID", *filters).one()

    return {
        "payments": int(row[0] or 0),
        "collected": money(row[1]),
        "trust_fees": money(row[2]),
        "commissions": money(row[3]),
        "revenue": money(number(row[2]) + number(row[3])),
        "partner_share": money(row[4]),
        "gst": money(row[5]),
    }


def recent_activity(db: Session, limit: int = 25) -> list:
    """The latest things that happened anywhere on GigEzee, newest first."""
    events = []
    Customer = aliased(User)
    PartnerUser = aliased(User)

    for user in (
        db.query(User).filter(not_deleted())
        .order_by(User.created_at.desc()).limit(limit)
    ):
        events.append({
            "at": user.created_at, "kind": "signup",
            "text": f"{user.name} joined as a {'partner' if user.role == 'PARTNER' else 'customer'}",
            "target": {"type": "user", "id": user.id},
        })

    bookings = (
        db.query(Booking, Service.title, Customer.name, PartnerUser.name)
        .join(Service, Service.id == Booking.service_id)
        .join(Customer, Customer.id == Booking.user_id)
        .join(Partner, Partner.id == Booking.partner_id)
        .join(PartnerUser, PartnerUser.id == Partner.user_id)
        .order_by(Booking.created_at.desc()).limit(limit)
    )

    for booking, title, customer, partner in bookings:
        events.append({
            "at": booking.created_at, "kind": "booking",
            "text": f"{customer} booked {title} with {partner}",
            "target": {"type": "booking", "id": booking.id},
        })

    payments = (
        db.query(BookingDetail, Service.title, Customer.name)
        .join(Booking, Booking.id == BookingDetail.booking_id)
        .join(Service, Service.id == Booking.service_id)
        .join(Customer, Customer.id == Booking.user_id)
        .filter(BookingDetail.payment_status == "PAID", BookingDetail.paid_at.isnot(None))
        .order_by(BookingDetail.paid_at.desc()).limit(limit)
    )

    for detail, title, customer in payments:
        how = "in cash" if detail.payment_method == "CASH" else "online"
        events.append({
            "at": detail.paid_at, "kind": "payment",
            "text": f"{customer} paid ₹{money(detail.amount_paid):,.2f} {how} for {title}",
            "target": {"type": "booking", "id": detail.booking_id},
        })

    complaints = (
        db.query(Complaint, Customer.name)
        .join(Customer, Customer.id == Complaint.customer_id)
        .order_by(Complaint.created_at.desc()).limit(limit)
    )

    for complaint, customer in complaints:
        events.append({
            "at": complaint.created_at, "kind": "complaint",
            "text": f"{customer} reported a problem ({complaint.reason.replace('_', ' ').lower()})",
            "target": {"type": "booking", "id": complaint.booking_id},
        })

    for emergency in (
        db.query(EmergencyRequest).order_by(EmergencyRequest.created_at.desc()).limit(limit)
    ):
        events.append({
            "at": emergency.created_at, "kind": "emergency",
            "text": f"Emergency request: {emergency.service_type} ({emergency.status.lower()})",
            "target": {"type": "emergency", "id": emergency.id},
        })

    withdrawals = (
        db.query(PartnerWithdrawal, PartnerUser.name)
        .join(Partner, Partner.id == PartnerWithdrawal.partner_id)
        .join(PartnerUser, PartnerUser.id == Partner.user_id)
        .order_by(PartnerWithdrawal.requested_at.desc()).limit(limit)
    )

    for withdrawal, partner in withdrawals:
        events.append({
            "at": withdrawal.requested_at, "kind": "withdrawal",
            "text": f"{partner} asked to withdraw ₹{money(withdrawal.amount):,.2f}",
            "target": {"type": "partner", "id": withdrawal.partner_id},
        })

    reviews = (
        db.query(Review.created_at, Review.rating, Review.booking_id, PartnerUser.name)
        .join(Booking, Booking.id == Review.booking_id)
        .join(Partner, Partner.id == Booking.partner_id)
        .join(PartnerUser, PartnerUser.id == Partner.user_id)
        .order_by(Review.created_at.desc()).limit(limit)
    )

    for created_at, rating, booking_id, partner in reviews:
        events.append({
            "at": created_at, "kind": "review",
            "text": f"{partner} was rated {rating}★",
            "target": {"type": "booking", "id": booking_id},
        })

    diagnoses = (
        db.query(Diagnosis.id, Diagnosis.created_at, Diagnosis.service_title)
        .order_by(Diagnosis.created_at.desc()).limit(limit)
    )

    for diagnosis_id, created_at, title in diagnoses:
        events.append({
            "at": created_at, "kind": "ai",
            "text": f"GigEzee AI read a photo: {title or 'no service matched'}",
            "target": {"type": "diagnosis", "id": diagnosis_id},
        })

    sign_ins = (
        db.query(UserSignIn, User.name)
        .join(User, User.id == UserSignIn.user_id)
        .order_by(UserSignIn.created_at.desc()).limit(limit)
    )

    for sign_in, name in sign_ins:
        events.append({
            "at": sign_in.created_at, "kind": "sign_in",
            "text": f"{name} signed in with {provider_label(sign_in.provider)} ({sign_in.portal} app)",
            "target": {"type": "user", "id": sign_in.user_id},
        })

    events = [event for event in events if event["at"] is not None]
    events.sort(key=lambda event: event["at"], reverse=True)

    return [{**event, "at": iso(event["at"])} for event in events[:limit]]


@router.get("/overview")
def overview(
    days: int = Query(30, ge=7, le=365),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    now = datetime.utcnow()
    since = (now - timedelta(days=days - 1)).replace(hour=0, minute=0, second=0, microsecond=0)
    cutoff = presence_cutoff()

    customers = db.query(func.count(User.id)).filter(User.role != "PARTNER", not_deleted()).scalar() or 0
    new_customers = db.query(func.count(User.id)).filter(
        User.role != "PARTNER", not_deleted(), User.created_at >= since
    ).scalar() or 0

    partner_row = db.query(
        func.count(Partner.id),
        func.sum(case((Partner.is_verified.is_(True), 1), else_=0)),
        func.sum(case((and_(Partner.is_online.is_(True), Partner.last_seen_at > cutoff), 1), else_=0)),
        func.sum(case((Partner.id_check_status == "UNDER_REVIEW", 1), else_=0)),
        func.sum(case((Partner.police_verification_status == "UNDER_REVIEW", 1), else_=0)),
        func.sum(case((Partner.deactivated_at.isnot(None), 1), else_=0)),
        func.sum(case((Partner.suspended_until > now, 1), else_=0)),
    ).one()

    new_partners = db.query(func.count(Partner.id)).join(User, User.id == Partner.user_id).filter(
        User.created_at >= since
    ).scalar() or 0

    statuses = dict(db.query(Booking.status, func.count(Booking.id)).group_by(Booking.status).all())
    bookings_total = sum(statuses.values())
    bookings_period = db.query(func.count(Booking.id)).filter(Booking.created_at >= since).scalar() or 0

    unpaid = db.query(
        func.count(Booking.id), func.coalesce(func.sum(Booking.total_amount), 0)
    ).join(BookingDetail, BookingDetail.booking_id == Booking.id).filter(
        Booking.status == "COMPLETED", BookingDetail.payment_status != "PAID"
    ).one()

    withdrawals = db.query(
        func.count(PartnerWithdrawal.id), func.coalesce(func.sum(PartnerWithdrawal.amount), 0)
    ).filter(PartnerWithdrawal.status.in_(OPEN_WITHDRAWALS)).one()

    complaint_counts = dict(
        db.query(Complaint.status, func.count(Complaint.id))
        .filter(Complaint.status.in_(OPEN_COMPLAINTS)).group_by(Complaint.status).all()
    )

    open_emergencies = db.query(func.count(EmergencyRequest.id)).filter(
        EmergencyRequest.status.notin_(CLOSED_EMERGENCIES)
    ).scalar() or 0

    rating = db.query(func.avg(Review.rating), func.count(Review.id)).one()

    diagnoses = db.query(func.count(Diagnosis.id)).scalar() or 0
    diagnoses_period = db.query(func.count(Diagnosis.id)).filter(Diagnosis.created_at >= since).scalar() or 0

    # How people sign in; phone-call customers never sign in at all
    providers = dict(
        db.query(func.coalesce(User.sign_in_provider, "unknown"), func.count(User.id))
        .filter(not_deleted(), ~User.firebase_uid.startswith("phone:"))
        .group_by(func.coalesce(User.sign_in_provider, "unknown")).all()
    )
    phone_customers = db.query(func.count(User.id)).filter(User.firebase_uid.startswith("phone:")).scalar() or 0

    if phone_customers:
        providers["ivr"] = phone_customers

    paid = BookingDetail.payment_status == "PAID"

    bookings_by_day = by_day(
        db.query(func.date(Booking.created_at), func.count(Booking.id))
        .filter(Booking.created_at >= since).group_by(func.date(Booking.created_at)).all()
    )
    collected_by_day = by_day(
        db.query(func.date(BookingDetail.paid_at), func.sum(BookingDetail.amount_paid))
        .filter(paid, BookingDetail.paid_at >= since).group_by(func.date(BookingDetail.paid_at)).all()
    )
    revenue_by_day = by_day(
        db.query(
            func.date(BookingDetail.paid_at),
            func.sum(func.coalesce(BookingDetail.trust_fee, 0) + func.coalesce(BookingDetail.commission_amount, 0)),
        ).filter(paid, BookingDetail.paid_at >= since).group_by(func.date(BookingDetail.paid_at)).all()
    )
    signups_by_day = by_day(
        db.query(func.date(User.created_at), func.count(User.id))
        .filter(not_deleted(), User.created_at >= since).group_by(func.date(User.created_at)).all()
    )

    series = [
        {
            "date": day,
            "bookings": int(bookings_by_day.get(day, 0)),
            "collected": money(collected_by_day.get(day, 0)),
            "revenue": money(revenue_by_day.get(day, 0)),
            "signups": int(signups_by_day.get(day, 0)),
        }
        for day in day_keys(since, now)
    ]

    top_services = (
        db.query(
            Service.title,
            func.count(Booking.id),
            func.coalesce(func.sum(case((paid, BookingDetail.amount_paid), else_=0)), 0),
        )
        .join(Booking, Booking.service_id == Service.id)
        .outerjoin(BookingDetail, BookingDetail.booking_id == Booking.id)
        .filter(Booking.created_at >= since)
        .group_by(Service.title)
        .order_by(func.count(Booking.id).desc())
        .limit(8)
        .all()
    )

    methods = (
        db.query(
            func.coalesce(BookingDetail.payment_method, "ONLINE"),
            func.count(BookingDetail.booking_id),
            func.coalesce(func.sum(BookingDetail.amount_paid), 0),
        )
        .filter(paid)
        .group_by(func.coalesce(BookingDetail.payment_method, "ONLINE"))
        .all()
    )

    sources = (
        db.query(func.coalesce(BookingDetail.source, "APP"), func.count(BookingDetail.booking_id))
        .group_by(func.coalesce(BookingDetail.source, "APP"))
        .all()
    )

    return {
        "days": days,
        "since": iso(since),
        "generated_at": iso(now),
        "customers": {"total": customers, "new": new_customers},
        "partners": {
            "total": int(partner_row[0] or 0),
            "new": new_partners,
            "verified": int(partner_row[1] or 0),
            "online_now": int(partner_row[2] or 0),
            "id_checks_waiting": int(partner_row[3] or 0),
            "police_checks_waiting": int(partner_row[4] or 0),
            "deactivated": int(partner_row[5] or 0),
            "suspended": int(partner_row[6] or 0),
        },
        "bookings": {
            "total": bookings_total,
            "period": bookings_period,
            "by_status": statuses,
            "active": statuses.get("ACCEPTED", 0) + statuses.get("IN_PROGRESS", 0),
            "waiting_for_partner": statuses.get("PENDING", 0),
            "completed": statuses.get("COMPLETED", 0),
        },
        "money": {
            "all_time": money_totals(db),
            "period": money_totals(db, BookingDetail.paid_at >= since),
            "unpaid_bills": {"count": int(unpaid[0] or 0), "amount": money(unpaid[1])},
            "withdrawals_waiting": {"count": int(withdrawals[0] or 0), "amount": money(withdrawals[1])},
            "methods": [
                {"method": method, "payments": count, "amount": money(amount)}
                for method, count, amount in methods
            ],
        },
        "trust": {
            "open_complaints": sum(complaint_counts.values()),
            "needs_review": complaint_counts.get("NEEDS_REVIEW", 0),
            "open_emergencies": open_emergencies,
            "average_rating": round(number(rating[0]), 2) if rating[0] is not None else None,
            "reviews": int(rating[1] or 0),
        },
        "ai": {"diagnoses": diagnoses, "period": diagnoses_period},
        "sign_in_methods": [
            {"provider": provider, "label": provider_label(None if provider == "unknown" else provider), "users": count}
            for provider, count in sorted(providers.items(), key=lambda item: -item[1])
        ],
        "sources": [{"source": source, "bookings": count} for source, count in sources],
        "series": series,
        "top_services": [
            {"title": title, "bookings": count, "collected": money(amount)}
            for title, count, amount in top_services
        ],
        "activity": recent_activity(db, 20),
    }


@router.get("/activity")
def activity(
    limit: int = Query(40, ge=5, le=100),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    return {"items": recent_activity(db, limit), "generated_at": iso(datetime.utcnow())}


# =========================================================
# SYSTEM MONITORING
# =========================================================

def integration(key: str, name: str, status: str, detail: str, used_for: str) -> dict:
    return {"key": key, "name": name, "status": status, "detail": detail, "used_for": used_for}


def firebase_admin_state():
    try:
        from app.firebase_rtdb import FirebaseUnavailable, _firebase_app

        _firebase_app()
        return "ok", "Service account loaded"
    except FirebaseUnavailable as error:
        return "off", str(error)
    except Exception as error:
        return "warning", str(error)


@router.get("/system")
def system_status(
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    now = datetime.utcnow()
    bind = db.get_bind()

    started = time.perf_counter()
    database_ok = True
    database_error = None

    try:
        db.execute(text("SELECT 1"))
    except Exception as error:
        database_ok = False
        database_error = str(error)

    latency_ms = round((time.perf_counter() - started) * 1000, 1)

    size_bytes = None
    tables = []

    if database_ok:
        try:
            tables = sorted(inspect(bind).get_table_names())

            if bind.dialect.name == "postgresql":
                size_bytes = db.execute(text("SELECT pg_database_size(current_database())")).scalar()
        except Exception:
            pass

    pool_status = None

    try:
        pool_status = bind.pool.status()
    except Exception:
        pass

    firebase_state, firebase_detail = firebase_admin_state()

    ivr_parts = [bool(IVR_PHONE_NUMBER), bool(IVR_PUBLIC_URL), bool(TWILIO_AUTH_TOKEN)]

    if google_storage.photos_on() and google_storage.evidence_on():
        storage_state, storage_detail = "ok", "Google Cloud Storage"
    elif google_storage.photos_on() or google_storage.evidence_on():
        storage_state, storage_detail = "warning", "Only one of GCS_PHOTOS_BUCKET and GCS_EVIDENCE_BUCKET is set"
    elif SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY:
        storage_state, storage_detail = "ok", "Supabase"
    else:
        storage_state, storage_detail = "off", "Neither Google Cloud Storage nor Supabase is set up"

    # In the order they are asked (app/speech_to_text.py)
    speech_services = [
        name for name, key in (
            ("Azure", AZURE_SPEECH_KEY), ("Sarvam", SARVAM_API_KEY), ("Gnani", GNANI_API_KEY)
        ) if key
    ]

    integrations = [
        integration(
            "firebase_auth", "Firebase sign-in",
            "ok" if firebase_project_id() else "off",
            f"Project {firebase_project_id()}" if firebase_project_id() else "FIREBASE_PROJECT_ID isn't set",
            "Every sign-in token the backend checks",
        ),
        integration(
            "firebase_admin", "Firebase service account", firebase_state, firebase_detail,
            "Phone bookings, cash payments, booking chats and live orders here, Firebase sign-in records",
        ),
        integration(
            "file_storage", "File storage", storage_state, storage_detail,
            "Profile photos and job evidence",
        ),
        integration(
            "razorpay", "Razorpay payments",
            ("warning" if RAZORPAY_TEST_MODE else "ok") if RAZORPAY_KEY_ID and RAZORPAY_KEY_SECRET else "off",
            ("Test mode: no real money moves" if RAZORPAY_TEST_MODE else "Live mode")
            if RAZORPAY_KEY_ID and RAZORPAY_KEY_SECRET else "RAZORPAY_KEY_ID / RAZORPAY_KEY_SECRET aren't set",
            "Customers paying their bills online",
        ),
        integration(
            "razorpayx", "RazorpayX payouts",
            "ok" if RAZORPAYX_ACCOUNT_NUMBER else "warning",
            "Withdrawals are paid automatically" if RAZORPAYX_ACCOUNT_NUMBER
            else "RAZORPAYX_ACCOUNT_NUMBER isn't set, so staff pay withdrawals by hand",
            "Paying partners their withdrawals",
        ),
        integration(
            "ai",
            (
                "GigEzee AI (Cohere)" if active_ai_provider() == "cohere"
                else ("GigEzee AI (Claude)" if active_ai_provider() == "anthropic" else "GigEzee AI")
            ),
            "ok" if (COHERE_API_KEY or ANTHROPIC_API_KEY) else ("warning" if FAKE_AI else "off"),
            (
                "COHERE_API_KEY set" if active_ai_provider() == "cohere"
                else (
                    "ANTHROPIC_API_KEY set" if active_ai_provider() == "anthropic"
                    else (
                        "Canned answers (GIGEZEE_FAKE_AI): no photo is really analysed" if FAKE_AI
                        else "COHERE_API_KEY / ANTHROPIC_API_KEY aren't set, so the camera diagnosis is off"
                    )
                )
            ),
            "Reading customers' photos of a problem",
        ),
        integration(
            "speech", f"{speech_services[0] if speech_services else 'Azure'} speech to text",
            "ok" if speech_services else "off",
            (
                "API key set" + (f"; {' and '.join(speech_services[1:])} if it fails" if speech_services[1:] else "")
                if speech_services
                else "AZURE_SPEECH_KEY isn't set; the Android app falls back to typing"
            ),
            "Voice input in the customer app",
        ),
        integration(
            "twilio_ivr", "Phone booking (Twilio)",
            "ok" if all(ivr_parts) else ("warning" if any(ivr_parts) else "off"),
            f"Number {IVR_PHONE_NUMBER}" if all(ivr_parts) else (
                "Partly set up: needs GIGEZEE_IVR_NUMBER, GIGEZEE_IVR_PUBLIC_URL and TWILIO_AUTH_TOKEN"
                if any(ivr_parts) else "Not set up; the offline screen says the number is coming soon"
            ),
            "Customers without a smartphone booking by phone",
        ),
        integration(
            "staff", "Staff owners",
            "ok" if authz.ADMIN_EMAILS else "warning",
            f"{len(authz.ADMIN_EMAILS)} owner email(s) in GIGEZEE_ADMIN_EMAILS" if authz.ADMIN_EMAILS
            else "GIGEZEE_ADMIN_EMAILS is empty",
            "Who can open this dashboard",
        ),
        integration(
            "cors", "Allowed web addresses",
            "ok" if ALLOWED_ORIGINS else "warning",
            ", ".join(ALLOWED_ORIGINS) if ALLOWED_ORIGINS else "ALLOWED_ORIGINS is empty: only localhost can call the API",
            "Which websites may call this API",
        ),
    ]

    day_ago = now - timedelta(days=1)
    week_ago = now - timedelta(days=7)

    error_counts = db.query(
        func.count(ClientError.id),
        func.sum(case((ClientError.last_seen >= day_ago, 1), else_=0)),
        func.sum(case((ClientError.last_seen >= week_ago, 1), else_=0)),
        func.coalesce(func.sum(ClientError.times_seen), 0),
    ).one()

    top_errors = (
        db.query(ClientError)
        .order_by(ClientError.last_seen.desc())
        .limit(10)
        .all()
    )

    return {
        "generated_at": iso(now),
        "api": {
            "status": "ok",
            "started_at": iso(STARTED_AT),
            "uptime_seconds": int((now - STARTED_AT).total_seconds()),
            "version": env_setting("RENDER_GIT_COMMIT", "GIGEZEE_APP_VERSION", "VITE_APP_VERSION"),
            "python": platform.python_version(),
            "workers_note": "Rate limits are counted per server process",
        },
        "database": {
            "ok": database_ok,
            "error": database_error,
            "latency_ms": latency_ms,
            "dialect": bind.dialect.name,
            "size_bytes": size_bytes,
            "tables": len(tables),
            "pool": pool_status,
        },
        "integrations": integrations,
        "errors": {
            "distinct": int(error_counts[0] or 0),
            "last_24h": int(error_counts[1] or 0),
            "last_7d": int(error_counts[2] or 0),
            "occurrences": int(error_counts[3] or 0),
            "recent": [
                {
                    "id": row.id,
                    "message": row.message,
                    "source": row.source,
                    "screen": row.screen,
                    "times_seen": row.times_seen,
                    "app_version": row.app_version,
                    "user_id": row.user_id,
                    "user_agent": row.user_agent,
                    "stack": row.stack,
                    "first_seen": iso(row.first_seen),
                    "last_seen": iso(row.last_seen),
                }
                for row in top_errors
            ],
        },
        "rate_limits": {
            "auth": f"{AUTH_LIMIT[0]} per {AUTH_LIMIT[1]}s",
            "write": f"{WRITE_LIMIT[0]} per {WRITE_LIMIT[1]}s",
            "read": f"{READ_LIMIT[0]} per {READ_LIMIT[1]}s",
        },
        "background": {
            "escalation_sweep_minutes": ESCALATION_SWEEP_MINUTES,
        },
    }


# =========================================================
# SYSTEM SETTINGS: what the server is configured with
# Secrets are reported as set / not set, never their values.
# =========================================================

SECRET_NAMES = (
    "DATABASE_URL", "SUPABASE_SERVICE_ROLE_KEY", "RAZORPAY_KEY_SECRET",
    "TWILIO_AUTH_TOKEN", "COHERE_API_KEY", "ANTHROPIC_API_KEY", "AZURE_SPEECH_KEY", "SARVAM_API_KEY", "GNANI_API_KEY",
    "FIREBASE_SERVICE_ACCOUNT",
)


@router.get("/environment")
def environment(admin: User = Depends(require_admin)):
    return {
        "pricing": {
            "trust_fee": setting("trust_fee"),
            "platform_commission_percent": setting("platform_commission_percent"),
            "min_withdrawal": setting("min_withdrawal"),
            "gst_percent": setting("gst_percent"),
            "gstin": text_setting("gstin"),
        },
        "escalations": {
            "complaint_response_hours": COMPLAINT_RESPONSE_HOURS,
            "job_start_grace_hours": JOB_START_GRACE_HOURS,
            "job_finish_grace_hours": JOB_FINISH_GRACE_HOURS,
            "strike_window_days": STRIKE_WINDOW_DAYS,
            "strikes_to_suspend": STRIKES_TO_SUSPEND,
            "suspension_days": SUSPENSION_DAYS,
            "reliability_days": RELIABILITY_DAYS,
            "warning_points": WARNING_POINTS,
            "strike_points": STRIKE_POINTS,
            "sweep_minutes": ESCALATION_SWEEP_MINUTES,
            "escalations_from": ESCALATIONS_FROM,
        },
        "partners": {"presence_minutes": PARTNER_PRESENCE_MINUTES},
        "payments": {
            "razorpay_mode": ("test" if RAZORPAY_TEST_MODE else "live") if RAZORPAY_KEY_ID else "not set",
            "razorpay_key_id": RAZORPAY_KEY_ID or None,
            "razorpayx": bool(RAZORPAYX_ACCOUNT_NUMBER),
            "route_category": ROUTE_BUSINESS_CATEGORY,
            "route_subcategory": ROUTE_BUSINESS_SUBCATEGORY,
        },
        "phone_booking": {
            "number": IVR_PHONE_NUMBER or None,
            "public_url": IVR_PUBLIC_URL or None,
        },
        "rate_limits": {
            "auth": f"{AUTH_LIMIT[0]}/{AUTH_LIMIT[1]}s",
            "write": f"{WRITE_LIMIT[0]}/{WRITE_LIMIT[1]}s",
            "read": f"{READ_LIMIT[0]}/{READ_LIMIT[1]}s",
        },
        "allowed_origins": ALLOWED_ORIGINS,
        "owner_emails": sorted(authz.ADMIN_EMAILS),
        "secrets": [
            {"name": name, "set": bool(env_setting(name))}
            for name in SECRET_NAMES
        ],
    }


# =========================================================
# ADMIN & PERMISSIONS
# =========================================================

@router.get("/permissions")
def permissions(admin: User = Depends(require_admin)):
    overrides = permission_overrides()

    return {
        "roles": [
            {
                "role": role,
                "label": ROLE_LABELS[role],
                "description": ROLE_DESCRIPTIONS[role],
                "permissions": sorted(effective_permissions(role)),
                "default_permissions": sorted(DEFAULT_ROLE_PERMISSIONS[role]),
                "customised": role != OWNER and isinstance(overrides.get(role), list),
                "editable": role != OWNER,
            }
            for role in DEFAULT_ROLE_PERMISSIONS
        ],
        "permissions": [{"key": key, "label": label} for key, label in PERMISSIONS.items()],
        "owner_only": sorted(OWNER_ONLY),
        "always": sorted(ALWAYS),
        "can_edit": has_permission(admin, "staff"),
    }


class RolePermissionsInput(BaseModel):
    # None puts the role back to its built-in permissions
    permissions: Optional[list[str]] = None


@router.put("/permissions/{role}")
def set_role_permissions(
    role: str,
    data: RolePermissionsInput,
    admin: User = Depends(require_permission("staff")),
    db: Session = Depends(get_db),
):
    """A Super Admin adjusts what a role may do. Super Admin itself is fixed."""
    if role not in DEFAULT_ROLE_PERMISSIONS:
        raise HTTPException(status_code=404, detail="Unknown role")

    if role == OWNER:
        raise HTTPException(status_code=409, detail="Super Admin always has every permission.")

    before = sorted(effective_permissions(role))
    overrides = dict(permission_overrides())

    if data.permissions is None:
        overrides.pop(role, None)
    else:
        unknown = set(data.permissions) - set(PERMISSIONS)

        if unknown:
            raise HTTPException(status_code=400, detail=f"Unknown permissions: {', '.join(sorted(unknown))}")

        if set(data.permissions) & OWNER_ONLY:
            raise HTTPException(status_code=400, detail="Only a Super Admin can manage staff.")

        overrides[role] = sorted(set(data.permissions) | ALWAYS)

    audit.record(
        db, admin, "permissions.update", "role", role,
        f"Changed what {ROLE_LABELS[role]} can do" if data.permissions is not None
        else f"Reset {ROLE_LABELS[role]} to its built-in permissions",
        {"before": before, "after": overrides.get(role, sorted(DEFAULT_ROLE_PERMISSIONS[role]))},
    )
    save_value(db, ROLE_PERMISSIONS_KEY, overrides, (admin.email or "").lower())

    return {
        "role": role,
        "permissions": sorted(effective_permissions(role)),
        "customised": role in overrides,
    }


def staff_entry(email: str, row: Optional[StaffMember], user: Optional[User],
                last_action, caller: User) -> dict:
    from_env = email in authz.ADMIN_EMAILS
    role = OWNER if from_env else (row.role if row else None)
    caller_email = (caller.email or "").strip().lower()

    return {
        "email": email,
        "name": (row.name if row and row.name else None) or (user.name if user else None),
        "role": role,
        "role_label": ROLE_LABELS.get(role, role),
        "source": "environment" if from_env else "dashboard",
        "active": True if from_env else bool(row and row.active),
        "added_by": row.added_by if row else None,
        "created_at": iso(row.created_at) if row else None,
        "has_account": user is not None,
        "email_verified": bool(user and user.email_verified),
        "sign_in_provider": user.sign_in_provider if user else None,
        "sign_in_label": provider_label(user.sign_in_provider) if user else None,
        "last_sign_in_at": iso(user.last_sign_in_at) if user else None,
        "last_action_at": iso(last_action),
        "mfa_enabled": staff_mfa.is_enabled(staff_mfa.record_for(object_session(caller), email)),
        "can_edit": (
            not from_env
            and email != caller_email
            and has_permission(caller, "staff")
        ),
        # A lost phone: a Super Admin clears someone else's authenticator
        "can_reset_mfa": email != caller_email and has_permission(caller, "staff"),
    }


@router.get("/staff")
def list_staff(
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    rows = {row.email: row for row in db.query(StaffMember).all()}
    emails = set(authz.ADMIN_EMAILS) | set(rows)

    users = {}

    if emails:
        for user in db.query(User).filter(func.lower(User.email).in_(emails)):
            users[(user.email or "").lower()] = user

    last_actions = dict(
        db.query(AdminAuditLog.staff_email, func.max(AdminAuditLog.created_at))
        .filter(AdminAuditLog.staff_email.in_(emails))
        .group_by(AdminAuditLog.staff_email)
        .all()
    ) if emails else {}

    ordered = sorted(authz.ADMIN_EMAILS) + sorted(
        (email for email in rows if email not in authz.ADMIN_EMAILS),
        key=lambda email: (not rows[email].active, email),
    )

    return {
        "items": [
            staff_entry(email, rows.get(email), users.get(email), last_actions.get(email), admin)
            for email in ordered
        ],
        "can_manage": has_permission(admin, "staff"),
    }


class StaffInput(BaseModel):
    email: EmailStr
    role: Literal["OWNER", "ADMIN", "FINANCE", "OPERATIONS", "SUPPORT", "VIEWER"]
    name: Optional[str] = Field(default=None, max_length=100)


@router.post("/staff")
def save_staff(
    data: StaffInput,
    admin: User = Depends(require_permission("staff")),
    db: Session = Depends(get_db),
):
    email = str(data.email).strip().lower()

    if email in authz.ADMIN_EMAILS:
        raise HTTPException(
            status_code=409,
            detail="Owners are set in GIGEZEE_ADMIN_EMAILS on the server, not here.",
        )

    if email == (admin.email or "").strip().lower():
        raise HTTPException(status_code=409, detail="You can't change your own role.")

    row = db.get(StaffMember, email)
    creating = row is None or not row.active
    before = {"role": row.role, "active": row.active} if row else None

    if row is None:
        row = StaffMember(email=email, added_by=(admin.email or "").lower())
        db.add(row)

    row.role = data.role
    row.active = True

    if data.name and data.name.strip():
        row.name = data.name.strip()

    audit.record(
        db, admin, "staff.add" if creating else "staff.update", "staff", email,
        f"{'Added' if creating else 'Changed'} {email} as {ROLE_LABELS[data.role]}",
        {"before": before, "after": {"role": data.role, "active": True}},
    )
    db.commit()

    user = db.query(User).filter(func.lower(User.email) == email).first()

    return staff_entry(email, row, user, None, admin)


@router.delete("/staff/{email}")
def remove_staff(
    email: str,
    admin: User = Depends(require_permission("staff")),
    db: Session = Depends(get_db),
):
    email = email.strip().lower()

    if email in authz.ADMIN_EMAILS:
        raise HTTPException(
            status_code=409,
            detail="Owners are removed by taking them out of GIGEZEE_ADMIN_EMAILS on the server.",
        )

    if email == (admin.email or "").strip().lower():
        raise HTTPException(status_code=409, detail="You can't remove yourself.")

    row = db.get(StaffMember, email)

    if row is None or not row.active:
        raise HTTPException(status_code=404, detail="That person isn't on the staff list.")

    row.active = False

    # Their open sessions end now, not when they next time out
    admin_sessions.revoke_all_for(db, email, (admin.email or "").lower(), "removed from staff")

    audit.record(
        db, admin, "staff.remove", "staff", email,
        f"Removed {email} ({ROLE_LABELS.get(row.role, row.role)}) from staff",
        {"role": row.role},
    )
    db.commit()

    return {"email": email, "active": False}


@router.get("/audit")
def audit_trail(
    staff: Optional[str] = None,
    action: Optional[str] = None,
    target_type: Optional[str] = None,
    target_id: Optional[str] = None,
    q: Optional[str] = None,
    pages: tuple = Depends(paging),
    admin: User = Depends(require_permission("audit")),
    db: Session = Depends(get_db),
):
    page, page_size = pages
    query = db.query(AdminAuditLog)

    if staff:
        query = query.filter(AdminAuditLog.staff_email == staff.strip().lower())

    if action:
        query = query.filter(AdminAuditLog.action == action)

    if target_type:
        query = query.filter(AdminAuditLog.target_type == target_type)

    if target_id:
        query = query.filter(AdminAuditLog.target_id == target_id)

    search = text_search(q, AdminAuditLog.summary, AdminAuditLog.staff_email, AdminAuditLog.action)

    if search is not None:
        query = query.filter(search)

    rows, total = paginate(query.order_by(AdminAuditLog.created_at.desc()), page, page_size)

    actions = [
        value for (value,) in
        db.query(AdminAuditLog.action).distinct().order_by(AdminAuditLog.action).limit(200)
    ]

    return page_of(
        [
            {
                "id": row.id,
                "created_at": iso(row.created_at),
                "staff_email": row.staff_email,
                "staff_role": row.staff_role,
                "staff_role_label": ROLE_LABELS.get(row.staff_role, row.staff_role),
                "action": row.action,
                "target_type": row.target_type,
                "target_id": row.target_id,
                "summary": row.summary,
                "details": row.details,
                "ip_address": row.ip_address,
            }
            for row in rows
        ],
        total, page, page_size,
        actions=actions,
    )
