"""
Recording payments, shared by the app's confirmation (POST
/payments/verify), Razorpay's webhook and the partner's cash confirmation.

Whichever arrives first records the payment; the other finds it already
recorded and changes nothing. A second, different payment for a booking
that is already paid is kept and flagged for a refund, never applied.
"""

import secrets
from datetime import datetime
from typing import Optional

from sqlalchemy.orm import Session

from app import ledger, lifecycle, messaging
from app.models.booking import Booking
from app.models.booking_detail import BookingDetail
from app.models.finance import (
    CAPTURED, CREATED, FAILED, REFUND_FULL, REFUND_NONE, REFUND_PARTIAL, PaymentTransaction,
)
from app.models.partner import Partner
from app.models.service import Service
from app.models.user import User
from app.tax import booking_tax

DUPLICATE_NOTE = "Second payment for a booking that was already paid. Refund it."


def new_ref(prefix: str) -> str:
    return f"{prefix}-{datetime.utcnow():%y%m%d}-{secrets.token_hex(4).upper()}"


def transaction_for_order(db: Session, razorpay_order_id: Optional[str]) -> Optional[PaymentTransaction]:
    if not razorpay_order_id:
        return None

    return db.query(PaymentTransaction).filter(
        PaymentTransaction.razorpay_order_id == razorpay_order_id
    ).first()


def _fill_amounts(txn: PaymentTransaction, booking: Booking, detail: BookingDetail, split: Optional[dict]) -> None:
    tax = booking_tax(detail)
    txn.total_amount = round(float(booking.total_amount or 0), 2)
    txn.tax_amount = tax
    txn.extras_amount = round(float(detail.extra_amount or 0), 2)

    if split:
        txn.service_amount = split["service_price"]
        txn.trust_fee = split["trust_fee"]
        txn.commission_amount = split["commission"]
        txn.partner_amount = split["partner_payout"]


def open_transaction(
    db: Session,
    booking: Booking,
    detail: BookingDetail,
    razorpay_order_id: str,
    split: dict,
) -> PaymentTransaction:
    """A Razorpay order was created for this bill."""
    txn = transaction_for_order(db, razorpay_order_id)

    if txn is None:
        partner = db.get(Partner, booking.partner_id)
        service = db.get(Service, booking.service_id)
        txn = PaymentTransaction(
            transaction_ref=new_ref("GZP"),
            booking_id=booking.id,
            customer_id=booking.user_id,
            partner_id=partner.id if partner else None,
            service_title=service.title if service else None,
            channel="ONLINE",
            razorpay_order_id=razorpay_order_id,
            status=CREATED,
            recorded_via="ORDER",
        )
        db.add(txn)

    _fill_amounts(txn, booking, detail, split)
    db.flush()

    return txn


def record_captured(
    db: Session,
    booking: Booking,
    detail: BookingDetail,
    payment: dict,
    split: dict,
    via: str,
) -> tuple:
    """
    A captured Razorpay payment (already checked against the bill).
    Returns (transaction, applied): applied is False when the booking was
    already paid by this payment, or the payment is a duplicate.
    """
    payment_id = payment["id"]
    now = datetime.utcnow()

    txn = (
        db.query(PaymentTransaction)
        .filter(PaymentTransaction.razorpay_payment_id == payment_id)
        .first()
    ) or transaction_for_order(db, payment.get("order_id"))

    if txn is None:
        txn = open_transaction(db, booking, detail, payment.get("order_id"), split)

    # The order's earlier attempt might be recorded as failed; this one went through
    txn.razorpay_payment_id = payment_id
    txn.payment_method = payment.get("method") or txn.payment_method
    txn.recorded_via = txn.recorded_via if txn.status == CAPTURED else via

    if detail.payment_status == "PAID":
        if detail.razorpay_payment_id != payment_id:
            # Paid twice: keep the money's record, never apply it again
            txn.status = CAPTURED
            txn.captured_at = txn.captured_at or now
            txn.failure_reason = DUPLICATE_NOTE
            db.flush()
            return txn, False

        if txn.status != CAPTURED:
            txn.status = CAPTURED
            txn.captured_at = detail.paid_at or now
            _fill_amounts(txn, booking, detail, split)
        db.flush()
        return txn, False

    detail.payment_status = "PAID"
    detail.amount_paid = payment["amount"] / 100
    detail.razorpay_payment_id = payment_id
    detail.razorpay_order_id = payment.get("order_id") or detail.razorpay_order_id
    detail.paid_at = now
    detail.trust_fee = split["trust_fee"]
    detail.commission_amount = split["commission"]
    detail.partner_payout = split["partner_payout"]
    detail.payment_method = detail.payment_method or "ONLINE"

    booking.status = "COMPLETED"

    txn.status = CAPTURED
    txn.captured_at = now
    txn.failure_code = None
    txn.failure_reason = None
    _fill_amounts(txn, booking, detail, split)
    db.flush()

    ledger.post_online_payment(db, txn, detail, booking, booking.partner_id)
    lifecycle.refresh(db, booking, detail, "PAYMENT", reason=f"Payment {txn.transaction_ref} captured ({via.lower()})")
    _tell_paid(db, booking, txn)

    return txn, True


def record_cash(db: Session, booking: Booking, detail: BookingDetail, split: dict) -> PaymentTransaction:
    """The partner confirmed cash (phone bookings); detail is already marked PAID."""
    journal_exists = ledger.already_posted(db, f"cash:{booking.id}")
    txn = (
        db.query(PaymentTransaction)
        .filter(PaymentTransaction.booking_id == booking.id, PaymentTransaction.channel == "CASH")
        .first()
    )

    if txn is None:
        service = db.get(Service, booking.service_id)
        txn = PaymentTransaction(
            transaction_ref=new_ref("GZC"),
            booking_id=booking.id,
            customer_id=booking.user_id,
            partner_id=booking.partner_id,
            service_title=service.title if service else None,
            channel="CASH",
            payment_method="cash",
            status=CAPTURED,
            recorded_via="CASH",
            captured_at=detail.paid_at or datetime.utcnow(),
        )
        db.add(txn)

    _fill_amounts(txn, booking, detail, split)
    db.flush()

    if not journal_exists:
        ledger.post_cash_payment(db, txn, detail, booking, booking.partner_id, split)
        lifecycle.refresh(db, booking, detail, "PAYMENT", reason=f"Cash payment {txn.transaction_ref} confirmed by the partner")

    return txn


def record_failed(db: Session, txn: PaymentTransaction, payment: dict, via: str) -> bool:
    """A payment attempt Razorpay says failed. Never overrides a capture."""
    if txn.status == CAPTURED:
        return False

    txn.status = FAILED
    txn.razorpay_payment_id = txn.razorpay_payment_id or payment.get("id")
    txn.payment_method = payment.get("method") or txn.payment_method
    txn.failure_code = (payment.get("error_code") or "")[:60] or None
    txn.failure_reason = (payment.get("error_description") or "Payment failed")[:300]
    txn.failed_at = datetime.utcnow()
    txn.recorded_via = via
    db.flush()

    customer = db.get(User, txn.customer_id) if txn.customer_id else None
    messaging.notify(
        db, customer, "member", "Payment didn't go through",
        f"Your payment for {txn.service_title or 'your booking'} failed: {txn.failure_reason}. No money was taken; please try again.",
        screen="tracking", tab="requests",
        sms=("payment_failed", {"service": txn.service_title or "your booking"}),
        email=("payment_failed", {"service": txn.service_title or "your booking"}),
        booking_id=txn.booking_id,
    )

    return True


def apply_refund_totals(db: Session, txn: Optional[PaymentTransaction], refunded: float) -> None:
    if txn is None:
        return

    txn.amount_refunded = round(float(txn.amount_refunded or 0) + refunded, 2)
    total = float(txn.total_amount or 0)

    if txn.amount_refunded <= 0:
        txn.refund_status = REFUND_NONE
    elif txn.amount_refunded + 0.009 >= total:
        txn.refund_status = REFUND_FULL
    else:
        txn.refund_status = REFUND_PARTIAL


def _tell_paid(db: Session, booking: Booking, txn: PaymentTransaction) -> None:
    customer = db.get(User, booking.user_id)
    partner = db.get(Partner, booking.partner_id)
    partner_user = db.get(User, partner.user_id) if partner else None
    params = {
        "amount": f"{float(txn.total_amount or 0):,.2f}",
        "service": txn.service_title or "your booking",
        "ref": txn.transaction_ref,
    }

    messaging.notify(
        db, customer, "member", "Payment received",
        f"₹{params['amount']} paid for {params['service']}. Reference {txn.transaction_ref}.",
        screen="tracking", tab="requests",
        email=("payment_success", params),
        booking_id=booking.id,
    )

    if partner_user is not None:
        messaging.notify(
            db, partner_user, "partner", "Payment received",
            f"The customer paid for {params['service']}. ₹{float(txn.partner_amount or 0):,.2f} joins your balance.",
            screen="partner", tab="jobs", booking_id=booking.id,
        )
