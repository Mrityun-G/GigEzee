from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.app_config import (
    CONTENT, SETTINGS, content, save_value, setting, text_setting
)
from app import audit, lifecycle, messaging
from app.authz import require_permission
from app.config import IVR_PHONE_NUMBER
from app.database import get_db
from app.models.user import User
from app.tax import gst_in_force, is_valid_gstin


# =========================================================
# APP SETTINGS AND CONTENT
# Anyone can read them (the app shows them before sign-in too);
# only GigEzee staff can change them.
# =========================================================

router = APIRouter(tags=["App settings"])


# Prices the app shows, so they always match what the backend charges
@router.get("/config")
def public_config():
    return {
        "trust_fee": setting("trust_fee"),
        "platform_commission_percent": setting("platform_commission_percent"),
        "min_withdrawal": setting("min_withdrawal"),
        # The rate staff have set, and the GSTIN that switches it on
        "gst_percent": setting("gst_percent"),
        "gstin": text_setting("gstin"),
        # What new bookings are actually charged: 0 until there's a GSTIN
        "gst_charged_percent": gst_in_force()[0],
        # The number customers without a smartphone call to book
        "phone_booking_number": IVR_PHONE_NUMBER,
        # New bookings use backend-issued arrival and completion codes when
        # this server can update the live orders (app/otp.py)
        # How far around the customer a job is offered to partners
        "job_radius_km": setting("job_radius_km"),
        "server_otp": lifecycle.live_orders_available(),
        "otp_expiry_minutes": setting("otp_expiry_minutes"),
        "evidence_min_before": setting("evidence_min_before"),
        "evidence_min_after": setting("evidence_min_after"),
        "sms_codes": messaging.sms_on(),
    }


@router.get("/content")
def app_content():
    return {key: content(key) for key in CONTENT}


# ---------------------------------------------------------
# GigEzee staff
# ---------------------------------------------------------

class SettingsUpdate(BaseModel):
    trust_fee: Optional[float] = None
    platform_commission_percent: Optional[float] = None
    min_withdrawal: Optional[float] = None
    gst_percent: Optional[float] = None
    # Empty clears it, which stops GST being charged on new bookings
    gstin: Optional[str] = Field(default=None, max_length=20)


@router.put("/admin/settings")
def update_settings(
    data: SettingsUpdate,
    admin: User = Depends(require_permission("settings")),
    db: Session = Depends(get_db)
):
    values = data.model_dump(exclude_none=True)
    before = public_config()

    # Check everything before saving anything, so a bad value can't leave
    # half the change saved
    gstin = None

    if "gstin" in values:
        gstin = values.pop("gstin").strip().upper()

        if gstin and not is_valid_gstin(gstin):
            raise HTTPException(
                status_code=400,
                detail="That GSTIN isn't valid. It has 15 characters, e.g. 29ABCDE1234F1Z5."
            )

    for key, value in values.items():
        spec = SETTINGS[key]

        if not spec["min"] <= value <= spec["max"]:
            raise HTTPException(
                status_code=400,
                detail=f"{key.replace('_', ' ')} must be between {spec['min']} and {spec['max']}"
            )

    changes = {}

    if gstin is not None:
        changes["gstin"] = gstin

    changes.update({key: round(value, 2) for key, value in values.items()})

    audit.record(
        db, admin, "settings.update", "settings", None,
        "Changed " + ", ".join(
            f"{key.replace('_', ' ')} {before.get(key)!r} -> {value!r}"
            for key, value in changes.items()
        ) if changes else "Saved settings with no changes",
        {"before": {key: before.get(key) for key in changes}, "after": changes}
    )

    if "gstin" in changes:
        save_value(db, "gstin", changes.pop("gstin"), admin.email)

    for key, value in changes.items():
        save_value(db, key, value, admin.email)

    # save_value commits each value; this saves the audit entry when
    # nothing changed
    db.commit()

    return public_config()


class FaqItem(BaseModel):
    q: str = Field(min_length=3, max_length=300)
    a: str = Field(min_length=3, max_length=2000)


class TermsSection(BaseModel):
    title: str = Field(min_length=2, max_length=120)
    points: list[str] = Field(min_length=1, max_length=30)


class OfflineStep(BaseModel):
    icon: str = Field(min_length=1, max_length=40)
    title: str = Field(min_length=2, max_length=120)
    desc: str = Field(min_length=2, max_length=400)


class ComplaintReason(BaseModel):
    value: str = Field(pattern=r"^[A-Z][A-Z_]{1,29}$")
    label: str = Field(min_length=2, max_length=80)


CONTENT_ITEM = {
    "faq": FaqItem,
    "terms": TermsSection,
    "offline_steps": OfflineStep,
    "complaint_reasons": ComplaintReason,
}


@router.put("/admin/content/{key}")
def update_content(
    key: str,
    items: list[dict],
    admin: User = Depends(require_permission("settings")),
    db: Session = Depends(get_db)
):
    model = CONTENT_ITEM.get(key)

    if not model:
        raise HTTPException(status_code=404, detail="Unknown content")

    if not 1 <= len(items) <= 50:
        raise HTTPException(status_code=400, detail="Add between 1 and 50 entries")

    try:
        cleaned = [model(**item).model_dump() for item in items]
    except ValueError as error:
        raise HTTPException(status_code=400, detail=f"Check the entries: {error}")

    if key == "complaint_reasons":
        values = [item["value"] for item in cleaned]
        missing = {item["value"] for item in CONTENT[key]} - set(values)

        if len(set(values)) != len(values):
            raise HTTPException(status_code=400, detail="Each reason needs its own code")

        # Older complaints and phone callers use these
        if missing:
            raise HTTPException(
                status_code=400,
                detail=f"These reasons can be renamed but not removed: {', '.join(sorted(missing))}"
            )

    audit.record(
        db, admin, "content.update", "content", key,
        f"Updated the app's {key.replace('_', ' ')} ({len(cleaned)} entries)",
        {"entries": len(cleaned)}
    )
    save_value(db, key, cleaned, admin.email)

    return content(key)
