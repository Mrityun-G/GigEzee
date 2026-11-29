import hashlib
import hmac
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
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

    if data.razorpay_order_id != detail.razorpay_order_id:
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

    # 3. Record it, with how the money is split
    extras = approved_extras_total(db, booking.id)
    split = calculate_split(
        booking.total_amount or 0.0, extras, booking_tax(detail)
    )

    detail.payment_status = "PAID"
    detail.amount_paid = payment["amount"] / 100
    detail.razorpay_payment_id = data.razorpay_payment_id
    detail.paid_at = datetime.utcnow()
    detail.trust_fee = split["trust_fee"]
    detail.commission_amount = split["commission"]
    detail.partner_payout = split["partner_payout"]

    booking.status = "COMPLETED"

    # The partner's share joins their balance; they withdraw it when
    # they choose (sent through Razorpay Route, see payouts.py)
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


@router.post("/cash")
def record_cash_payment(
    data: CashPaymentRequest,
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

    def complete(order):
        if not order:
            raise CashRejected("This booking couldn't be found.")

        if order.get("paymentStatus") == "PAID":
            return order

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
        order = rtdb(f"orders/{to_db_key(data.firebase_order_id)}").transaction(complete)
    except CashRejected as error:
        raise HTTPException(status_code=409, detail=str(error))
    except FirebaseUnavailable:
        raise HTTPException(status_code=503, detail="Cash payments aren't set up on the server yet.")

    total = float(order.get("totalAmount") or 0)
    extras = sum(
        float(charge.get("amount") or 0)
        for charge in (order.get("extraCharges") or {}).values()
        if charge and charge.get("status") == "APPROVED"
    )
    cgst = float(order.get("cgst") or 0)
    sgst = float(order.get("sgst") or 0)
    split = calculate_split(total, extras, cgst + sgst)

    booking.status = "COMPLETED"
    booking.total_amount = total

    if cgst or sgst:
        detail.cgst_amount = cgst
        detail.sgst_amount = sgst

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
