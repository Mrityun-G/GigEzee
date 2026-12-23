"""
Telling people what happened: in-app notifications, SMS and email.

- In-app: a row in notifications, shown in the bell list.
- SMS: Twilio, when TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN and either
  TWILIO_SMS_FROM or TWILIO_MESSAGING_SERVICE_SID are set and the
  sms_enabled setting is on.
- Email: SMTP, when SMTP_HOST and SMTP_FROM are set and email_enabled is on.

Every SMS and email attempt is recorded in notification_deliveries with a
masked destination. The text is never stored or logged, because for a
verification code the text is the code.
"""

import logging
import os
import re
import smtplib
import ssl
from email.message import EmailMessage
from typing import Optional

import requests
from sqlalchemy.orm import Session

from app.app_config import setting
from app.models.notification import Notification, NotificationDelivery
from app.models.user import User

logger = logging.getLogger(__name__)

SMS_TEMPLATES = {
    "arrival_otp": (
        "GigEzee: {code} is your arrival code for {service}. Share it only when "
        "your partner is at your door. Valid {minutes} min. Never share it on a call."
    ),
    "completion_otp": (
        "GigEzee: {code} is your completion code for {service}. Share it only if "
        "the work is done. Valid {minutes} min."
    ),
    "partner_arrived": "GigEzee: {partner} has arrived for {service}.",
    "payment_success": "GigEzee: payment of Rs {amount} received for {service}. Ref {ref}.",
    "payment_failed": "GigEzee: your payment for {service} didn't go through. No money was taken; please try again.",
    "refund_processed": "GigEzee: Rs {amount} refunded for {service}. It reaches your account in 5-7 working days. Ref {ref}.",
    "payout_paid": "GigEzee: Rs {amount} has been paid to your account. Ref {ref}.",
    "complaint_update": "GigEzee: your complaint about {service} was updated: {status}.",
    "id_check_approved": (
        "GigEzee: your ID documents are approved. Customers now see the "
        "Verified Partner tick on your profile."
    ),
    "id_check_rejected": (
        "GigEzee: your ID documents weren't approved. Reason: {reason}. "
        "Please upload them again from Profile in the partner app."
    ),
    "police_check_approved": (
        "GigEzee: your police clearance certificate is approved. You can now "
        "offer services that need police verification, such as Child Care."
    ),
    "police_check_rejected": (
        "GigEzee: your police clearance certificate wasn't approved. Reason: "
        "{reason}. Please upload a new one from Profile in the partner app."
    ),
    "partner_deactivated": (
        "GigEzee: your partner account is deactivated, so customers can't book "
        "you. Reason: {reason}. Jobs you already accepted can still be finished. "
        "Contact GigEzee support if you think this is a mistake."
    ),
    "partner_reactivated": (
        "GigEzee: your partner account is active again. Go online in the "
        "partner app to get new jobs."
    ),
    "partner_suspended": (
        "GigEzee: you won't get new jobs until {until}: you have {strikes} "
        "strikes in the last {days} days. Latest: {reason}."
    ),
    "partner_suspension_lifted": (
        "GigEzee: your suspension is lifted because a strike was overturned. "
        "You can get new jobs again."
    ),
    "partner_needed": (
        "GigEzee admin: no partner nearby took a {service} request near {area} "
        "for {when}. Open Partner Requests in the admin portal to arrange one."
    ),
    "partner_arranged": (
        "GigEzee: {partner} will do your {service} job on {when}. "
        "Their number: {phone}."
    ),
    "job_arranged": (
        "GigEzee: we arranged a {service} job for you on {when}. Open the "
        "Jobs tab in the partner app for the address and phone number."
    ),
    "request_unfilled": (
        "GigEzee: sorry, we couldn't find a partner for {service} on {when}. "
        "Please try another time."
    ),
    "phone_needed": (
        "GigEzee: your account has no mobile number. Please open the GigEzee "
        "app and add it, so the other person on a booking can reach you."
    ),
}

# Never logged, never stored, never shown to staff
SENSITIVE_TEMPLATES = {"arrival_otp", "completion_otp"}

EMAIL_SUBJECTS = {
    "payment_success": "Payment received",
    "payment_failed": "Payment didn't go through",
    "refund_processed": "Refund processed",
    "payout_paid": "Payout sent",
    "complaint_update": "Update on your complaint",
    "id_check_approved": "Your ID documents are approved",
    "id_check_rejected": "Your ID documents need another look",
    "police_check_approved": "Your police certificate is approved",
    "police_check_rejected": "Your police certificate needs another look",
    "partner_deactivated": "Your partner account is deactivated",
    "partner_reactivated": "Your partner account is active again",
    "partner_suspended": "You're suspended from new jobs",
    "partner_suspension_lifted": "Your suspension is lifted",
    "phone_needed": "Please add your mobile number",
    "partner_needed": "A customer needs a partner",
}


def _env(name: str) -> str:
    return (os.getenv(name) or "").strip()


def sms_configured() -> bool:
    return bool(
        _env("TWILIO_ACCOUNT_SID") and _env("TWILIO_AUTH_TOKEN")
        and (_env("TWILIO_SMS_FROM") or _env("TWILIO_MESSAGING_SERVICE_SID"))
    )


def email_configured() -> bool:
    return bool(_env("SMTP_HOST") and _env("SMTP_FROM"))


def sms_on() -> bool:
    return sms_configured() and setting("sms_enabled") >= 1


def email_on() -> bool:
    return email_configured() and setting("email_enabled") >= 1


def to_e164(phone: Optional[str]) -> Optional[str]:
    """An Indian mobile number as +91XXXXXXXXXX, or None if it isn't one."""
    digits = re.sub(r"\D", "", phone or "")

    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    elif len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]

    if len(digits) == 10 and digits[0] in "6789":
        return f"+91{digits}"

    if (phone or "").strip().startswith("+") and 8 <= len(digits) <= 15:
        return f"+{digits}"

    return None


def mask_phone(phone: Optional[str]) -> Optional[str]:
    digits = re.sub(r"\D", "", phone or "")
    return f"{'*' * max(len(digits) - 4, 0)}{digits[-4:]}" if digits else None


def mask_email(email: Optional[str]) -> Optional[str]:
    if not email or "@" not in email:
        return None

    name, domain = email.split("@", 1)
    return f"{name[:1]}***@{domain}"


def _record(db, user_id, booking_id, channel, template, destination, status,
            provider=None, provider_ref=None, error=None) -> NotificationDelivery:
    row = NotificationDelivery(
        user_id=user_id,
        booking_id=booking_id,
        channel=channel,
        template=template,
        destination=destination,
        status=status,
        provider=provider,
        provider_ref=provider_ref,
        error=(error or "")[:300] or None,
    )
    db.add(row)
    return row


def _twilio_send(to: str, body: str) -> str:
    from app.config import NO_LIVE_SERVICES

    if NO_LIVE_SERVICES:
        raise RuntimeError("SMS is switched off (GIGEZEE_NO_LIVE_SERVICES)")

    sid = _env("TWILIO_ACCOUNT_SID")
    payload = {"To": to, "Body": body}

    if _env("TWILIO_MESSAGING_SERVICE_SID"):
        payload["MessagingServiceSid"] = _env("TWILIO_MESSAGING_SERVICE_SID")
    else:
        payload["From"] = _env("TWILIO_SMS_FROM")

    response = requests.post(
        f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json",
        data=payload,
        auth=(sid, _env("TWILIO_AUTH_TOKEN")),
        timeout=15,
    )

    if response.status_code >= 400:
        try:
            message = response.json().get("message")
        except ValueError:
            message = None
        raise RuntimeError(message or f"Twilio returned {response.status_code}")

    return response.json().get("sid", "")


# Replaced in tests: (to, body) -> provider reference
sms_sender = _twilio_send


def send_sms(
    db: Session,
    template: str,
    phone: Optional[str],
    params: dict,
    user_id=None,
    booking_id=None,
) -> str:
    """Send an SMS. Returns SENT, FAILED or SKIPPED; never raises."""
    masked = mask_phone(phone)
    to = to_e164(phone)

    if not sms_on():
        _record(db, user_id, booking_id, "SMS", template, masked, "SKIPPED",
                error="SMS isn't configured or is switched off")
        return "SKIPPED"

    if not to:
        _record(db, user_id, booking_id, "SMS", template, masked, "SKIPPED",
                error="No valid mobile number on the account")
        return "SKIPPED"

    try:
        body = SMS_TEMPLATES[template].format(**params)
        reference = sms_sender(to, body)
    except Exception as error:
        # The error text from a provider can echo the message; keep it out
        # of the logs for code messages
        if template in SENSITIVE_TEMPLATES:
            logger.warning("SMS %s to %s failed", template, masked)
            reason = "Provider rejected the message"
        else:
            logger.warning("SMS %s to %s failed: %s", template, masked, error)
            reason = str(error)
        _record(db, user_id, booking_id, "SMS", template, masked, "FAILED",
                provider="twilio", error=reason)
        return "FAILED"

    _record(db, user_id, booking_id, "SMS", template, masked, "SENT",
            provider="twilio", provider_ref=reference)
    return "SENT"


def _smtp_send(to: str, subject: str, body: str) -> None:
    from app.config import NO_LIVE_SERVICES

    if NO_LIVE_SERVICES:
        raise RuntimeError("Email is switched off (GIGEZEE_NO_LIVE_SERVICES)")

    message = EmailMessage()
    message["From"] = _env("SMTP_FROM")
    message["To"] = to
    message["Subject"] = f"GigEzee: {subject}"
    message.set_content(body)

    port = int(_env("SMTP_PORT") or 587)
    context = ssl.create_default_context()

    if port == 465:
        with smtplib.SMTP_SSL(_env("SMTP_HOST"), port, context=context, timeout=15) as server:
            if _env("SMTP_USER"):
                server.login(_env("SMTP_USER"), _env("SMTP_PASSWORD"))
            server.send_message(message)
        return

    with smtplib.SMTP(_env("SMTP_HOST"), port, timeout=15) as server:
        server.starttls(context=context)
        if _env("SMTP_USER"):
            server.login(_env("SMTP_USER"), _env("SMTP_PASSWORD"))
        server.send_message(message)


# Replaced in tests: (to, subject, body) -> None
email_sender = _smtp_send


def send_email(
    db: Session,
    template: str,
    email: Optional[str],
    params: dict,
    user_id=None,
    booking_id=None,
) -> str:
    """Send an email. Codes are never emailed. Returns SENT, FAILED or SKIPPED."""
    masked = mask_email(email)

    if template in SENSITIVE_TEMPLATES or template not in EMAIL_SUBJECTS:
        return "SKIPPED"

    if not email_on() or not email:
        _record(db, user_id, booking_id, "EMAIL", template, masked, "SKIPPED",
                error="Email isn't configured or is switched off")
        return "SKIPPED"

    try:
        email_sender(email, EMAIL_SUBJECTS[template], SMS_TEMPLATES[template].format(**params))
    except Exception as error:
        logger.warning("Email %s to %s failed: %s", template, masked, error)
        _record(db, user_id, booking_id, "EMAIL", template, masked, "FAILED",
                provider="smtp", error=str(error))
        return "FAILED"

    _record(db, user_id, booking_id, "EMAIL", template, masked, "SENT", provider="smtp")
    return "SENT"


def notify(
    db: Session,
    user: Optional[User],
    target: str,
    title: str,
    description: str,
    screen: Optional[str] = None,
    tab: Optional[str] = None,
    sms: Optional[tuple] = None,
    email: Optional[tuple] = None,
    booking_id=None,
) -> None:
    """
    An in-app notification, plus an SMS and/or email when given as
    (template, params). Respects the user's notifications switch for the
    in-app and email parts; verification codes are always sent.
    """
    if user is None:
        return

    wants_updates = getattr(user, "notifications_enabled", True) is not False

    if wants_updates:
        db.add(Notification(
            user_id=user.id,
            target=target,
            title=title[:200],
            description=(description or "")[:500] or None,
            screen=screen,
            tab=tab,
        ))

    if sms:
        template, params = sms
        if template in SENSITIVE_TEMPLATES or wants_updates:
            send_sms(db, template, user.phone, params, user_id=user.id, booking_id=booking_id)

    if email and wants_updates:
        template, params = email
        send_email(db, template, user.email, params, user_id=user.id, booking_id=booking_id)
