import hashlib
import hmac
import json
import logging
import os
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.auth import current_firebase_uid
from app.authz import has_permission, require_user

from app.config import (
    RAZORPAY_KEY_ID,
    RAZORPAY_KEY_SECRET,
)
from app.database import get_db
from app.firebase_rtdb import FirebaseUnavailable, rtdb, to_db_key
from app.models.booking import Booking
from app.models.booking_detail import BookingDetail, BookingExtraCharge
from app.models.partner import Partner
from app.models.payout import BookingPayout
from app.models.user import User
from app.razorpay_client import razorpay_request, to_paise
from app.routers.payouts import CASH_COLLECTED
from app.app_config import setting
from app.tax import booking_tax
from app import lifecycle, payments_core, security_events
from app.models.finance import (
    CAPTURED, CREATED, FAILED, REFUND_FAILED, REFUND_PROCESSED, PaymentTransaction,
    PaymentWebhookEvent, Refund,
)

logger = logging.getLogger(__name__)


# =========================================================
# PAYMENTS
# The backend creates every Razorpay order from its own copy of the bill,
# and only marks a booking PAID after checking the payment with Razorpay.
# The customer's browser can no longer decide what was paid.
# =========================================================

router = APIRouter(
    prefix="/payments",
    tags=["Payments"]
)


class CreateOrderRequest(BaseModel):
    firebase_order_id: str
    # The total the customer sees; must match the backend's bill
    amount: float


class VerifyPaymentRequest(BaseModel):
    firebase_order_id: str
    razorpay_order_id: str
    razorpay_payment_id: str
    razorpay_signature: str


def get_booking_for_order(db: Session, firebase_order_id: str):
    detail = db.query(BookingDetail).filter(
        BookingDetail.firebase_order_id == firebase_order_id
    ).first()

    booking = (
        db.query(Booking).filter(Booking.id == detail.booking_id).first()
        if detail else None
    )

    if not detail or not booking:
        raise HTTPException(
            status_code=404,
            detail="This booking hasn't reached the server yet. Please try again in a moment."
        )

    return booking, detail


def require_paying_customer(caller: User, booking) -> None:
    """
    Razorpay's signature already stops a forged payment, but the bill is
    still the customer's private business - and nobody else should be
    able to open orders against it.
    """
    if booking.user_id != caller.id and not has_permission(caller, "finance"):
        raise HTTPException(
            status_code=403,
            detail="This booking isn't yours to pay."
        )


def approved_extras_total(db: Session, booking_id) -> float:
    charges = db.query(BookingExtraCharge).filter(
        BookingExtraCharge.booking_id == booking_id,
        BookingExtraCharge.status == "APPROVED"
    ).all()

    return sum(charge.amount or 0.0 for charge in charges)


def calculate_split(total: float, extras: float, tax: float = 0.0) -> dict:
    """
    total  = service price + trust fee + approved extra parts + GST
    GigEzee keeps the trust fee and a commission on the service price,
    and collects the GST to pay it on. The partner gets the rest of the
    service price plus every extra part, since parts are their own cost.
    """
    commission_percent = setting("platform_commission_percent")
    before_tax = max(total - tax, 0.0)
    trust_fee = min(setting("trust_fee"), max(before_tax - extras, 0.0))
    service_price = max(before_tax - extras - trust_fee, 0.0)
    commission = round(service_price * commission_percent / 100, 2)
    partner_payout = round(service_price - commission + extras, 2)

    return {
        "total": round(total, 2),
        "service_price": round(service_price, 2),
        "extras": round(extras, 2),
        "trust_fee": round(trust_fee, 2),
        "tax": round(tax, 2),
        "commission_percent": commission_percent,
        "commission": commission,
        "gigezee_share": round(trust_fee + commission, 2),
        "partner_payout": partner_payout
    }


@router.post("/create-order")
def create_payment_order(
    data: CreateOrderRequest,
    db: Session = Depends(get_db),
    caller: User = Depends(require_user)
):
    booking, detail = get_booking_for_order(db, data.firebase_order_id)

    require_paying_customer(caller, booking)

    if detail.payment_status == "PAID":
        raise HTTPException(
            status_code=409,
            detail="This booking is already paid."
        )

    if detail.payment_method == "CASH":
        raise HTTPException(
            status_code=409,
            detail="This booking is paid in cash to the partner."
        )

    if booking.status != "COMPLETED":
        raise HTTPException(
            status_code=409,
            detail="Payment opens once the partner's work is verified as complete."
        )

    # A server-mode booking is complete only when the backend checked the
    # customer's completion code, whatever a device reported
    if lifecycle.is_server_mode(detail):
        report = lifecycle.report_for(db, booking.id, create=False)

        if report is None or report.completion_verified_at is None:
            raise HTTPException(
                status_code=409,
                detail="Payment opens once the completion code is verified."
            )

    # Every extra part must be approved or declined before the bill is final
    has_pending_extras = db.query(BookingExtraCharge).filter(
        BookingExtraCharge.booking_id == booking.id,
        BookingExtraCharge.status == "PENDING"
    ).first()

    if has_pending_extras:
        raise HTTPException(
            status_code=409,
            detail="Approve or decline the extra parts cost before paying."
        )

    total = booking.total_amount or 0.0

    if total <= 0:
        raise HTTPException(
            status_code=409,
            detail="This booking has no amount to pay."
        )

    # The bill on the customer's screen must match the server's copy,
    # e.g. an extra part approved a moment ago may still be syncing
    if abs(to_paise(total) - to_paise(data.amount)) > 0:
        raise HTTPException(
            status_code=409,
            detail="Your bill is still updating. Please wait a moment and try again."
        )

    # Tapping Pay again reuses the order already opened for this exact bill
    # rather than opening one more at Razorpay each time (a payment made on
    # any of them is accepted; see verify_payment)
    open_txn = payments_core.transaction_for_order(db, detail.razorpay_order_id)

    if (
        open_txn is not None
        and open_txn.booking_id == booking.id
        and open_txn.status in (CREATED, FAILED)
        and to_paise(open_txn.total_amount) == to_paise(total)
    ):
        return {
            "razorpay_order_id": open_txn.razorpay_order_id,
            "amount": to_paise(total),
            "currency": "INR",
            "key_id": RAZORPAY_KEY_ID
        }

    order = razorpay_request("POST", "/orders", {
        "amount": to_paise(total),
        "currency": "INR",
        "receipt": data.firebase_order_id[:40],
        "notes": {
            "booking_id": str(booking.id),
            "firebase_order_id": data.firebase_order_id
        }
    })

    detail.razorpay_order_id = order["id"]
    payments_core.open_transaction(
        db, booking, detail, order["id"],
        calculate_split(total, approved_extras_total(db, booking.id), booking_tax(detail))
    )
    db.commit()

    return {
        "razorpay_order_id": order["id"],
        "amount": order["amount"],
        "currency": order["currency"],
        "key_id": RAZORPAY_KEY_ID
    }


@router.post("/verify")
def verify_payment(
    data: VerifyPaymentRequest,
    request: Request,
    db: Session = Depends(get_db),
    caller: User = Depends(require_user)
):
    booking, detail = get_booking_for_order(db, data.firebase_order_id)

    require_paying_customer(caller, booking)

    # Already confirmed (e.g. the app retried): report the same result
    if (
        detail.payment_status == "PAID"
        and detail.razorpay_payment_id == data.razorpay_payment_id
    ):
        return payment_result(detail)

    # The latest order, or an earlier one opened for this same booking (a
    # second tab, or a retry after the bill was re-opened)
    order_txn = payments_core.transaction_for_order(db, data.razorpay_order_id)

    if data.razorpay_order_id != detail.razorpay_order_id and (
        order_txn is None or order_txn.booking_id != booking.id
    ):
        security_events.record(
            "payment.order_mismatch", security_events.WARNING, request=request, user=caller,
            summary="Tried to confirm a payment against another booking's order",
            details={"booking_id": booking.id, "razorpay_order_id": data.razorpay_order_id[:60]},
        )
        raise HTTPException(
            status_code=400,
            detail="This payment doesn't belong to this booking."
        )

    # 1. Razorpay signs order_id|payment_id with our secret; a forged or
    #    altered response fails this check
    expected_signature = hmac.new(
        (RAZORPAY_KEY_SECRET or "").encode(),
        f"{data.razorpay_order_id}|{data.razorpay_payment_id}".encode(),
        hashlib.sha256
    ).hexdigest()

    if not hmac.compare_digest(expected_signature, data.razorpay_signature):
        security_events.record(
            "payment.signature_invalid", security_events.CRITICAL, request=request, user=caller,
            summary="A payment confirmation arrived with a forged or altered signature",
            details={"booking_id": booking.id, "razorpay_order_id": data.razorpay_order_id[:60],
                     "razorpay_payment_id": data.razorpay_payment_id[:60]},
        )
        raise HTTPException(
            status_code=400,
            detail="Payment signature is invalid."
        )

    # 2. Ask Razorpay directly what was actually paid
    payment = razorpay_request("GET", f"/payments/{data.razorpay_payment_id}")
    expected_paise = to_paise(booking.total_amount)

    if (
        payment.get("order_id") != data.razorpay_order_id
        or payment.get("amount") != expected_paise
        or payment.get("currency") != "INR"
    ):
        security_events.record(
            "payment.amount_mismatch", security_events.CRITICAL, request=request, user=caller,
            summary="A payment's amount or order didn't match the bill",
            details={"booking_id": booking.id, "expected_paise": expected_paise,
                     "paid_paise": payment.get("amount"), "currency": payment.get("currency"),
                     "razorpay_payment_id": data.razorpay_payment_id[:60]},
        )
        raise HTTPException(
            status_code=400,
            detail="Payment amount doesn't match the bill."
        )

    # Accounts without auto-capture leave the money "authorized"; capture it
    if payment.get("status") == "authorized":
        payment = razorpay_request(
            "POST",
            f"/payments/{data.razorpay_payment_id}/capture",
            {"amount": expected_paise, "currency": "INR"}
        )

    if payment.get("status") != "captured":
        raise HTTPException(
            status_code=400,
            detail=f"Payment is {payment.get('status')}, not completed."
        )

    # 3. Record it, with how the money is split. The same function records
    #    a payment the webhook reports, so whichever arrives second finds
    #    it done. The partner's share joins their balance; they withdraw
    #    it when they choose (see payouts.py).
    extras = approved_extras_total(db, booking.id)
    split = calculate_split(
        booking.total_amount or 0.0, extras, booking_tax(detail)
    )

    detail = (
        db.query(BookingDetail)
        .filter(BookingDetail.booking_id == booking.id)
        .with_for_update()
        .populate_existing()
        .first()
    )
    payments_core.record_captured(db, booking, detail, payment, split, "VERIFY")
    db.commit()

    return payment_result(detail, split)


# =========================================================
# CASH (phone bookings)
# The customer has no app, so the partner confirms the cash they were
# handed. The bill comes from the live order, and only once the job was
# started with the customer's code, the repair photo is in and every
# extra part has the customer's answer (given on the phone menu).
# =========================================================

class CashPaymentRequest(BaseModel):
    firebase_order_id: str


class CashRejected(Exception):
    pass


class CashBillMismatch(CashRejected):
    pass


@router.post("/cash")
def record_cash_payment(
    data: CashPaymentRequest,
    request: Request,
    firebase_uid: str = Depends(current_firebase_uid),
    db: Session = Depends(get_db)
):
    booking, detail = get_booking_for_order(db, data.firebase_order_id)

    partner = db.get(Partner, booking.partner_id)
    owner = db.get(User, partner.user_id) if partner else None

    if not owner or owner.firebase_uid != firebase_uid:
        raise HTTPException(status_code=403, detail="Only this job's partner can record its payment.")

    if detail.payment_method != "CASH":
        raise HTTPException(status_code=409, detail="This booking is paid online by the customer.")

    if detail.payment_status == "PAID":
        return payment_result(detail)

    paid_at = datetime.utcnow()

    # The bill is the server's: priced by the server when the call booked
    # it, plus the parts it recorded as approved. The live order's
    # totalAmount can be written by the partner's own phone, so it is only
    # compared, never trusted; a partner lowering it would otherwise lower
    # GigEzee's commission and the customer's receipt.
    server_total = round(float(booking.total_amount or 0), 2)
    seen = {}

    def complete(order):
        if not order:
            raise CashRejected("This booking couldn't be found.")

        if order.get("paymentStatus") == "PAID":
            return order

        live_total = float(order.get("totalAmount") or 0)

        if abs(live_total - server_total) > 0.01:
            seen["live_total"] = live_total
            raise CashBillMismatch(
                "The bill on this job doesn't match GigEzee's record yet. "
                "Wait a moment for it to update, then try again."
            )

        if int(order.get("currentStep") or 0) != 4:
            raise CashRejected("Start the job with the customer's arrival code first.")

        if any(
            charge and charge.get("status") == "PENDING"
            for charge in (order.get("extraCharges") or {}).values()
        ):
            raise CashRejected(
                "The customer must approve or decline the extra parts cost first. "
                "Ask them to call GigEzee's number."
            )

        if not order.get("repairPhotoUrl"):
            raise CashRejected("Upload a photo of the finished repair first.")

        stamp = f"{paid_at.isoformat()}Z"
        order.update({
            "currentStep": 5,
            "bookingStatus": "COMPLETED",
            "status": "COMPLETED",
            "serviceStatus": "completed",
            "paymentStatus": "PAID",
            "paymentMethod": "CASH",
            "totalPaid": float(order.get("totalAmount") or 0),
            "completedAt": stamp,
            "paidAt": stamp
        })
        return order

    try:
        rtdb(f"orders/{to_db_key(data.firebase_order_id)}").transaction(complete)
    except CashBillMismatch as error:
        security_events.record(
            "payment.cash_bill_mismatch", security_events.WARNING, request=request, user=owner,
            summary="A cash confirmation's live bill differed from the server's bill",
            details={"booking_id": booking.id, "server_total": server_total,
                     "live_total": seen.get("live_total")},
        )
        raise HTTPException(status_code=409, detail=str(error))
    except CashRejected as error:
        raise HTTPException(status_code=409, detail=str(error))
    except FirebaseUnavailable:
        raise HTTPException(status_code=503, detail="Cash payments aren't set up on the server yet.")

    total = server_total
    extras = approved_extras_total(db, booking.id)
    split = calculate_split(total, extras, booking_tax(detail))

    booking.status = "COMPLETED"

    detail.payment_status = "PAID"
    detail.amount_paid = total
    detail.extra_amount = extras
    detail.base_amount = total - extras
    detail.paid_at = paid_at
    detail.completed_at = detail.completed_at or paid_at
    detail.trust_fee = split["trust_fee"]
    detail.commission_amount = split["commission"]
    detail.partner_payout = split["partner_payout"]

    # Nothing to transfer: the partner already holds the money
    if not db.get(BookingPayout, booking.id):
        db.add(BookingPayout(booking_id=booking.id, status=CASH_COLLECTED))

    payments_core.record_cash(db, booking, detail, split)
    db.commit()

    return payment_result(detail, split)


def payment_result(detail: BookingDetail, split: dict = None) -> dict:
    return {
        "payment_status": detail.payment_status,
        "razorpay_payment_id": detail.razorpay_payment_id,
        "amount_paid": detail.amount_paid,
        "paid_at": f"{detail.paid_at.isoformat()}Z" if detail.paid_at else None,
        "trust_fee": detail.trust_fee,
        "commission": detail.commission_amount,
        "partner_payout": detail.partner_payout,
        **({"split": split} if split else {})
    }


# =========================================================
# FAILED PAYMENTS
# Razorpay's checkout tells the app when a payment fails. The app reports
# it here; the backend asks Razorpay before recording anything, so the
# app can't mark a payment failed (or paid) on its own say-so.
# =========================================================

class FailedPaymentRequest(BaseModel):
    firebase_order_id: str
    razorpay_order_id: str
    razorpay_payment_id: Optional[str] = Field(default=None, max_length=60)


@router.post("/failed")
def report_failed_payment(
    data: FailedPaymentRequest,
    db: Session = Depends(get_db),
    caller: User = Depends(require_user)
):
    booking, detail = get_booking_for_order(db, data.firebase_order_id)
    require_paying_customer(caller, booking)

    txn = payments_core.transaction_for_order(db, data.razorpay_order_id)

    if txn is None or txn.booking_id != booking.id:
        raise HTTPException(status_code=404, detail="Payment attempt not found")

    if not data.razorpay_payment_id:
        return {"recorded": False, "status": txn.status}

    payment = razorpay_request("GET", f"/payments/{data.razorpay_payment_id}")

    if payment.get("order_id") != data.razorpay_order_id:
        raise HTTPException(status_code=400, detail="This payment doesn't belong to this booking.")

    if payment.get("status") != "failed":
        return {"recorded": False, "status": txn.status}

    recorded = payments_core.record_failed(db, txn, payment, "APP_REPORT")
    db.commit()

    return {"recorded": recorded, "status": txn.status}


# =========================================================
# RAZORPAY WEBHOOK
# Razorpay calls this for payments, refunds, transfers and payouts. The
# signature (HMAC-SHA256 of the raw body with RAZORPAY_WEBHOOK_SECRET) is
# checked before anything is read. Each event id is stored once, so a
# replayed or repeated delivery does nothing.
#
# Dashboard: Settings > Webhooks > Add: https://<api>/payments/webhook,
# events payment.captured, payment.failed, refund.processed,
# refund.failed, transfer.processed, transfer.failed, payout.processed,
# payout.reversed, payout.failed.
# =========================================================

def webhook_secret() -> str:
    return (os.getenv("RAZORPAY_WEBHOOK_SECRET") or "").strip()


def _entity(payload: dict, name: str) -> dict:
    return ((payload.get("payload") or {}).get(name) or {}).get("entity") or {}


def _summary(event: str, payload: dict) -> dict:
    """Only the fields used, never card, contact or VPA details."""
    for name in ("payment", "refund", "payout", "transfer"):
        entity = _entity(payload, name)

        if entity:
            return {
                "event": event,
                "entity": name,
                "id": entity.get("id"),
                "status": entity.get("status"),
                "amount": entity.get("amount"),
                "currency": entity.get("currency"),
                "order_id": entity.get("order_id"),
                "payment_id": entity.get("payment_id"),
                "method": entity.get("method"),
                "error_code": entity.get("error_code"),
                "error_description": entity.get("error_description"),
            }

    return {"event": event}


def handle_payment_captured(db: Session, payment: dict) -> str:
    order_id = payment.get("order_id")
    txn = payments_core.transaction_for_order(db, order_id)
    detail = (
        db.query(BookingDetail).filter(BookingDetail.booking_id == txn.booking_id).first()
        if txn else
        db.query(BookingDetail).filter(BookingDetail.razorpay_order_id == order_id).first()
    )

    if detail is None:
        return "ignored: order not from GigEzee"

    booking = db.get(Booking, detail.booking_id)
    detail = (
        db.query(BookingDetail)
        .filter(BookingDetail.booking_id == booking.id)
        .with_for_update()
        .populate_existing()
        .first()
    )

    if payment.get("currency") != "INR" or payment.get("amount") != to_paise(booking.total_amount):
        if detail.payment_status != "PAID":
            security_events.record(
                "payment.amount_mismatch", security_events.CRITICAL,
                facts={"path": "/payments/webhook", "method": "POST"},
                summary="Razorpay reported a captured payment that doesn't match the bill; held for review",
                details={"booking_id": booking.id, "expected_paise": to_paise(booking.total_amount),
                         "paid_paise": payment.get("amount"), "currency": payment.get("currency"),
                         "razorpay_payment_id": str(payment.get("id"))[:60]},
                db=db,
            )
            return "held: amount doesn't match the bill"

    split = calculate_split(
        booking.total_amount or 0.0,
        approved_extras_total(db, booking.id),
        booking_tax(detail)
    )
    txn, applied = payments_core.record_captured(db, booking, detail, payment, split, "WEBHOOK")

    if applied:
        return "recorded"

    return "duplicate payment flagged" if txn.failure_reason == payments_core.DUPLICATE_NOTE else "already recorded"


def handle_payment_failed(db: Session, payment: dict) -> str:
    txn = payments_core.transaction_for_order(db, payment.get("order_id"))

    if txn is None:
        return "ignored: order not from GigEzee"

    return "recorded" if payments_core.record_failed(db, txn, payment, "WEBHOOK") else "ignored: already captured"


def handle_refund(db: Session, refund_entity: dict, processed: bool) -> str:
    from app.routers.admin_finance import finish_refund

    refund = (
        db.query(Refund).filter(Refund.razorpay_refund_id == refund_entity.get("id")).first()
        or db.query(Refund).filter(Refund.refund_ref == (refund_entity.get("receipt") or "-")).first()
    )

    if refund is None:
        return "ignored: refund not raised in GigEzee"

    refund.razorpay_refund_id = refund.razorpay_refund_id or refund_entity.get("id")

    if refund.status in (REFUND_PROCESSED, REFUND_FAILED):
        return "already recorded"

    finish_refund(db, refund, processed, (refund_entity.get("error_description") or "Razorpay couldn't refund it"))
    return "recorded"


def handle_payout(db: Session, payout_entity: dict) -> str:
    from app.models.payout import PartnerWithdrawal
    from app.routers.payouts import apply_payout

    withdrawal = db.query(PartnerWithdrawal).filter(
        PartnerWithdrawal.razorpay_payout_id == payout_entity.get("id")
    ).first()

    if withdrawal is None:
        return "ignored: payout not from GigEzee"

    apply_payout(db, withdrawal, payout_entity)
    return f"withdrawal {withdrawal.status.lower()}"


def handle_transfer(db: Session, transfer_entity: dict) -> str:
    from app.routers.payouts import apply_transfer

    payout = db.query(BookingPayout).filter(
        BookingPayout.razorpay_transfer_id == transfer_entity.get("id")
    ).first()

    if payout is None:
        return "ignored: transfer not from GigEzee"

    apply_transfer(payout, transfer_entity)
    return f"transfer {payout.status.lower()}"


@router.post("/webhook")
async def razorpay_webhook(request: Request, db: Session = Depends(get_db)):
    body = await request.body()
    signature = request.headers.get("X-Razorpay-Signature", "")
    event_id = (request.headers.get("X-Razorpay-Event-Id") or "").strip()[:100] or (
        "body:" + hashlib.sha256(body).hexdigest()
    )

    secret = webhook_secret()

    if not secret:
        logger.error("Razorpay webhook received but RAZORPAY_WEBHOOK_SECRET isn't set")
        raise HTTPException(status_code=503, detail="Webhooks aren't set up on the server.")

    expected = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    valid = hmac.compare_digest(expected, signature)

    try:
        payload = json.loads(body or b"{}")
    except ValueError:
        raise HTTPException(status_code=400, detail="Body isn't JSON")

    event = str(payload.get("event") or "")[:60]
    existing = db.query(PaymentWebhookEvent).filter(PaymentWebhookEvent.event_id == event_id).first()

    if not valid:
        security_events.record(
            "webhook.signature_invalid", security_events.WARNING, request=request,
            summary="A payment webhook arrived with a bad signature (forged, or the webhook secret is wrong)",
            details={"event": event, "bytes": len(body)},
        )

        # Kept (without the body) so staff can see someone is sending fakes
        if existing is None:
            db.add(PaymentWebhookEvent(
                event_id=f"invalid:{hashlib.sha256(body).hexdigest()}",
                event_type=event, signature_valid=False, processed=True,
                outcome="rejected: bad signature",
            ))
            try:
                db.commit()
            except Exception:
                db.rollback()
        raise HTTPException(status_code=400, detail="Invalid signature")

    if existing is not None and existing.processed:
        return {"status": "duplicate"}

    summary = _summary(event, payload)
    row = existing or PaymentWebhookEvent(event_id=event_id)
    row.event_type = event
    row.signature_valid = True
    row.entity_id = summary.get("id")
    row.payload = summary

    if existing is None:
        db.add(row)

    try:
        if event == "payment.captured":
            outcome = handle_payment_captured(db, _entity(payload, "payment"))
        elif event == "payment.failed":
            outcome = handle_payment_failed(db, _entity(payload, "payment"))
        elif event in ("refund.processed", "refund.failed"):
            outcome = handle_refund(db, _entity(payload, "refund"), event == "refund.processed")
        elif event.startswith("payout."):
            outcome = handle_payout(db, _entity(payload, "payout"))
        elif event.startswith("transfer."):
            outcome = handle_transfer(db, _entity(payload, "transfer"))
        else:
            outcome = "ignored: event not used"

        row.processed = True
        row.outcome = outcome[:200]
        row.processed_at = datetime.utcnow()
        db.commit()
    except HTTPException:
        raise
    except Exception as error:
        db.rollback()
        logger.exception("Webhook %s failed", event)
        failed = db.query(PaymentWebhookEvent).filter(PaymentWebhookEvent.event_id == event_id).first()

        if failed is None:
            failed = PaymentWebhookEvent(event_id=event_id, event_type=event, signature_valid=True,
                                         entity_id=summary.get("id"), payload=summary)
            db.add(failed)

        failed.processed = False
        failed.error = str(error)[:500]
        db.commit()
        # Razorpay retries a failed delivery
        raise HTTPException(status_code=500, detail="Couldn't process the event")

    return {"status": "ok", "outcome": row.outcome}
