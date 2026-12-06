"""
Admin portal: payment transactions, the financial ledger, refunds, the
partner payout queue, Razorpay webhooks and the data integrity check.

Reading needs any staff role. Changing money needs the permission on the
endpoint: refunds, ledger or finance. Everything that moves or records
money is in the audit trail.
"""

from collections import defaultdict
from datetime import datetime, timedelta
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session, aliased

from app import audit, ledger, lifecycle, messaging, payments_core
from app.admin_common import (
    as_uuid, iso, money, page_of, paginate, paging, parse_day, text_search, user_brief,
)
from app.app_config import setting
from app.authz import has_permission, require_admin, require_permission
from app.database import get_db
from app.models.booking import Booking
from app.models.booking_detail import BookingDetail
from app.models.finance import (
    ACCOUNTS, CAPTURED, CREATED, FAILED, PARTNER_PAYABLE, REFUND_FAILED,
    REFUND_PROCESSED, REFUND_PROCESSING, REFUND_REJECTED, REFUND_REQUESTED,
    LedgerEntry, PaymentTransaction, PaymentWebhookEvent, Refund,
)
from app.models.partner import Partner
from app.models.payout import BookingPayout, PartnerWithdrawal
from app.models.service import Service
from app.models.user import User
from app.models.verification import BookingServiceReport
from app.razorpay_client import razorpay_request, to_paise
from app.routers.payment import approved_extras_total, calculate_split
from app.routers.payouts import partner_share
from app.tax import booking_tax

router = APIRouter(prefix="/admin", tags=["Admin portal: money"])

OPEN_REFUNDS = (REFUND_REQUESTED, REFUND_PROCESSING)


def staff_email(admin: User) -> str:
    return (admin.email or "").strip().lower()


def people(db: Session, user_ids) -> dict:
    ids = {uid for uid in user_ids if uid}
    return {user.id: user for user in db.query(User).filter(User.id.in_(ids))} if ids else {}


def partner_people(db: Session, partner_ids) -> dict:
    ids = {pid for pid in partner_ids if pid}

    if not ids:
        return {}

    return {
        partner.id: user
        for partner, user in db.query(Partner, User).join(User, User.id == Partner.user_id).filter(Partner.id.in_(ids))
    }


# =========================================================
# TRANSACTIONS
# =========================================================

def transaction_row(txn: PaymentTransaction, customer: Optional[User], partner_user: Optional[User]) -> dict:
    return {
        "id": txn.id,
        "transaction_ref": txn.transaction_ref,
        "booking_id": txn.booking_id,
        "customer": user_brief(customer),
        "partner": {"id": txn.partner_id, "name": partner_user.name if partner_user else None,
                    "phone": partner_user.phone if partner_user else None} if txn.partner_id else None,
        "service": txn.service_title,
        "channel": txn.channel,
        "payment_method": txn.payment_method,
        "razorpay_order_id": txn.razorpay_order_id,
        "razorpay_payment_id": txn.razorpay_payment_id,
        "service_amount": money(txn.service_amount),
        "extras_amount": money(txn.extras_amount),
        "discount_amount": money(txn.discount_amount),
        "trust_fee": money(txn.trust_fee),
        "tax_amount": money(txn.tax_amount),
        "total_amount": money(txn.total_amount),
        "commission_amount": money(txn.commission_amount),
        "partner_amount": money(txn.partner_amount),
        "amount_refunded": money(txn.amount_refunded),
        "status": txn.status,
        "refund_status": txn.refund_status,
        "failure_code": txn.failure_code,
        "failure_reason": txn.failure_reason,
        "duplicate": txn.failure_reason == payments_core.DUPLICATE_NOTE,
        "recorded_via": txn.recorded_via,
        "captured_at": iso(txn.captured_at),
        "failed_at": iso(txn.failed_at),
        "created_at": iso(txn.created_at),
    }


@router.get("/transactions")
def list_transactions(
    status: Optional[str] = None,
    channel: Optional[Literal["ONLINE", "CASH"]] = None,
    refund_status: Optional[str] = None,
    duplicates: bool = False,
    booking_id: Optional[str] = None,
    q: Optional[str] = None,
    date_from: Optional[str] = Query(None, alias="from"),
    date_to: Optional[str] = Query(None, alias="to"),
    pages: tuple = Depends(paging),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    page, page_size = pages
    Customer = aliased(User)
    query = db.query(PaymentTransaction).outerjoin(Customer, Customer.id == PaymentTransaction.customer_id)

    if status:
        query = query.filter(PaymentTransaction.status == status.upper())

    if channel:
        query = query.filter(PaymentTransaction.channel == channel)

    if refund_status:
        query = query.filter(PaymentTransaction.refund_status == refund_status.upper())

    if duplicates:
        query = query.filter(PaymentTransaction.failure_reason == payments_core.DUPLICATE_NOTE)

    if as_uuid(booking_id):
        query = query.filter(PaymentTransaction.booking_id == as_uuid(booking_id))

    since, until = parse_day(date_from), parse_day(date_to, end=True)

    if since:
        query = query.filter(PaymentTransaction.created_at >= since)

    if until:
        query = query.filter(PaymentTransaction.created_at < until)

    search = text_search(
        q, PaymentTransaction.transaction_ref, PaymentTransaction.razorpay_order_id,
        PaymentTransaction.razorpay_payment_id, PaymentTransaction.service_title,
        Customer.name, Customer.email, Customer.phone,
    )

    if search is not None:
        query = query.filter(search)

    rows, total = paginate(query.order_by(PaymentTransaction.created_at.desc()), page, page_size)
    customers = people(db, [row.customer_id for row in rows])
    partners = partner_people(db, [row.partner_id for row in rows])

    summary = {
        status: {"count": int(count), "amount": money(amount)}
        for status, count, amount in db.query(
            PaymentTransaction.status, func.count(PaymentTransaction.id),
            func.coalesce(func.sum(PaymentTransaction.total_amount), 0),
        ).group_by(PaymentTransaction.status)
    }

    return page_of(
        [transaction_row(row, customers.get(row.customer_id), partners.get(row.partner_id)) for row in rows],
        total, page, page_size,
        summary=summary,
        duplicates=db.query(func.count(PaymentTransaction.id)).filter(
            PaymentTransaction.failure_reason == payments_core.DUPLICATE_NOTE
        ).scalar(),
    )


# =========================================================
# LEDGER
# =========================================================

def ledger_row(entry: LedgerEntry) -> dict:
    return {
        "id": entry.id,
        "journal_ref": entry.journal_ref,
        "entry_type": entry.entry_type,
        "account": entry.account,
        "account_label": ACCOUNTS.get(entry.account, entry.account),
        "debit": money(entry.debit),
        "credit": money(entry.credit),
        "booking_id": entry.booking_id,
        "payment_id": entry.payment_id,
        "refund_id": entry.refund_id,
        "withdrawal_id": entry.withdrawal_id,
        "partner_id": entry.partner_id,
        "description": entry.description,
        "created_by": entry.created_by,
        "created_at": iso(entry.created_at),
    }


@router.get("/ledger")
def list_ledger(
    account: Optional[str] = None,
    entry_type: Optional[str] = None,
    partner_id: Optional[str] = None,
    booking_id: Optional[str] = None,
    journal_ref: Optional[str] = None,
    q: Optional[str] = None,
    date_from: Optional[str] = Query(None, alias="from"),
    date_to: Optional[str] = Query(None, alias="to"),
    pages: tuple = Depends(paging),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    page, page_size = pages
    query = db.query(LedgerEntry)

    if account:
        query = query.filter(LedgerEntry.account == account)

    if entry_type:
        query = query.filter(LedgerEntry.entry_type == entry_type)

    if as_uuid(partner_id):
        query = query.filter(LedgerEntry.partner_id == as_uuid(partner_id))

    if as_uuid(booking_id):
        query = query.filter(LedgerEntry.booking_id == as_uuid(booking_id))

    if journal_ref:
        query = query.filter(LedgerEntry.journal_ref == journal_ref)

    since, until = parse_day(date_from), parse_day(date_to, end=True)

    if since:
        query = query.filter(LedgerEntry.created_at >= since)

    if until:
        query = query.filter(LedgerEntry.created_at < until)

    search = text_search(q, LedgerEntry.journal_ref, LedgerEntry.description, LedgerEntry.created_by)

    if search is not None:
        query = query.filter(search)

    rows, total = paginate(
        query.order_by(LedgerEntry.created_at.desc(), LedgerEntry.journal_ref, LedgerEntry.entry_ref),
        page, page_size,
    )

    return page_of(
        [ledger_row(row) for row in rows], total, page, page_size,
        accounts=[{"key": key, "label": label} for key, label in ACCOUNTS.items()],
        entry_types=[value for (value,) in db.query(LedgerEntry.entry_type).distinct().order_by(LedgerEntry.entry_type)],
    )


def account_balances(db: Session) -> list:
    sums = {
        account: (debit, credit)
        for account, debit, credit in db.query(
            LedgerEntry.account,
            func.coalesce(func.sum(LedgerEntry.debit), 0),
            func.coalesce(func.sum(LedgerEntry.credit), 0),
        ).group_by(LedgerEntry.account)
    }

    return [
        {
            "account": account,
            "label": label,
            "debit": money(sums.get(account, (0, 0))[0]),
            "credit": money(sums.get(account, (0, 0))[1]),
            # Assets (money held, refunds paid) are debit-positive; the rest credit-positive
            "balance": money(
                (sums.get(account, (0, 0))[0] - sums.get(account, (0, 0))[1])
                if account in ("GATEWAY", "REFUNDS")
                else (sums.get(account, (0, 0))[1] - sums.get(account, (0, 0))[0])
            ),
        }
        for account, label in ACCOUNTS.items()
    ]


def unbalanced_journals(db: Session, limit: int = 20) -> list:
    rows = (
        db.query(
            LedgerEntry.journal_ref,
            func.sum(LedgerEntry.debit),
            func.sum(LedgerEntry.credit),
        )
        .group_by(LedgerEntry.journal_ref)
        .having(func.abs(func.sum(LedgerEntry.debit) - func.sum(LedgerEntry.credit)) > 0.009)
        .limit(limit)
        .all()
    )
    return [{"journal_ref": ref, "debit": money(debit), "credit": money(credit)} for ref, debit, credit in rows]


@router.get("/ledger/summary")
def ledger_summary(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    owed = (
        db.query(
            LedgerEntry.partner_id,
            func.coalesce(func.sum(LedgerEntry.credit), 0) - func.coalesce(func.sum(LedgerEntry.debit), 0),
        )
        .filter(LedgerEntry.account == PARTNER_PAYABLE, LedgerEntry.partner_id.isnot(None))
        .group_by(LedgerEntry.partner_id)
        .all()
    )
    names = partner_people(db, [partner_id for partner_id, _ in owed])
    top = sorted(owed, key=lambda row: -abs(float(row[1] or 0)))[:15]

    by_type = [
        {"entry_type": entry_type, "journals": int(journals), "amount": money(amount)}
        for entry_type, journals, amount in db.query(
            LedgerEntry.entry_type,
            func.count(func.distinct(LedgerEntry.journal_ref)),
            func.coalesce(func.sum(LedgerEntry.debit), 0),
        ).group_by(LedgerEntry.entry_type)
    ]

    return {
        "accounts": account_balances(db),
        "by_type": by_type,
        "partners": [
            {"partner_id": partner_id, "name": names[partner_id].name if partner_id in names else None,
             "owed": money(amount)}
            for partner_id, amount in top
        ],
        "unbalanced": unbalanced_journals(db),
        "journals": db.query(func.count(func.distinct(LedgerEntry.journal_ref))).scalar() or 0,
    }


class AdjustmentInput(BaseModel):
    debit_account: str
    credit_account: str
    amount: float = Field(gt=0, le=10_000_000)
    reason: str = Field(min_length=5, max_length=500)
    partner_id: Optional[str] = None
    booking_id: Optional[str] = None


@router.post("/ledger/adjustments")
def post_adjustment(
    data: AdjustmentInput,
    admin: User = Depends(require_permission("ledger")),
    db: Session = Depends(get_db),
):
    """A correcting journal. The ledger is never edited; mistakes are offset."""
    partner_id = as_uuid(data.partner_id)

    if PARTNER_PAYABLE in (data.debit_account, data.credit_account) and partner_id is None:
        raise HTTPException(status_code=422, detail="Choose the partner whose balance this changes.")

    if partner_id is not None and db.get(Partner, partner_id) is None:
        raise HTTPException(status_code=404, detail="Partner not found")

    reference = payments_core.new_ref("ADJ")

    try:
        ledger.post_adjustment(
            db, reference, data.debit_account, data.credit_account, data.amount,
            data.reason.strip(), staff_email(admin), partner_id=partner_id,
            booking_id=as_uuid(data.booking_id),
        )
    except ledger.LedgerError as error:
        raise HTTPException(status_code=400, detail=str(error))

    audit.record(
        db, admin, "ledger.adjust", "ledger", reference,
        f"Adjustment ₹{data.amount:,.2f}: {ACCOUNTS.get(data.debit_account)} ← {ACCOUNTS.get(data.credit_account)} ({data.reason.strip()})",
        data.model_dump(),
    )
    db.commit()

    return {"journal_ref": f"adjustment:{reference}"}


def backfill(db: Session, dry_run: bool) -> dict:
    """
    Payments, cash jobs and paid withdrawals recorded before the ledger
    existed get their transaction and journal. Safe to run again: anything
    already posted is skipped.
    """
    counts = {"online_payments": 0, "cash_payments": 0, "withdrawals": 0}

    paid = (
        db.query(BookingDetail, Booking)
        .join(Booking, Booking.id == BookingDetail.booking_id)
        .filter(BookingDetail.payment_status == "PAID")
        .all()
    )

    for detail, booking in paid:
        cash = detail.payment_method == "CASH"
        journal = f"cash:{booking.id}" if cash else f"payment:{detail.razorpay_payment_id}"

        if not cash and not detail.razorpay_payment_id:
            continue

        if ledger.already_posted(db, journal):
            continue

        counts["cash_payments" if cash else "online_payments"] += 1

        if dry_run:
            continue

        # The split as stored when it was paid; payments from before the
        # split was stored get it worked out the same way the app shows it
        split = calculate_split(
            booking.total_amount or 0.0, approved_extras_total(db, booking.id), booking_tax(detail)
        )

        if detail.partner_payout is not None:
            split.update({
                "trust_fee": detail.trust_fee or 0.0,
                "commission": detail.commission_amount or 0.0,
                "partner_payout": detail.partner_payout,
            })

        if cash:
            payments_core.record_cash(db, booking, detail, split)
        else:
            txn = (
                db.query(PaymentTransaction)
                .filter(PaymentTransaction.razorpay_payment_id == detail.razorpay_payment_id)
                .first()
            )

            if txn is None:
                service = db.get(Service, booking.service_id)
                txn = PaymentTransaction(
                    transaction_ref=payments_core.new_ref("GZP"),
                    booking_id=booking.id,
                    customer_id=booking.user_id,
                    partner_id=booking.partner_id,
                    service_title=service.title if service else None,
                    channel="ONLINE",
                    payment_method=None,
                    razorpay_order_id=detail.razorpay_order_id,
                    razorpay_payment_id=detail.razorpay_payment_id,
                    status=CAPTURED,
                    recorded_via="BACKFILL",
                    captured_at=detail.paid_at,
                    total_amount=money(detail.amount_paid),
                    trust_fee=money(detail.trust_fee),
                    commission_amount=money(detail.commission_amount),
                    partner_amount=money(partner_share(detail)),
                    tax_amount=money((detail.cgst_amount or 0) + (detail.sgst_amount or 0)),
                    extras_amount=money(detail.extra_amount),
                )
                # A different order id may already be on file for a retried order
                if txn.razorpay_order_id and payments_core.transaction_for_order(db, txn.razorpay_order_id):
                    txn.razorpay_order_id = None
                db.add(txn)
                db.flush()

            ledger.post_online_payment(db, txn, detail, booking, booking.partner_id, split)

    for withdrawal in db.query(PartnerWithdrawal).filter(PartnerWithdrawal.status == "PAID"):
        if ledger.already_posted(db, f"withdrawal:{withdrawal.id}"):
            continue

        counts["withdrawals"] += 1

        if not dry_run:
            ledger.post_payout(db, withdrawal, withdrawal.utr)

    return counts


class BackfillInput(BaseModel):
    dry_run: bool = True


@router.post("/ledger/backfill")
def run_backfill(
    data: BackfillInput,
    admin: User = Depends(require_permission("ledger")),
    db: Session = Depends(get_db),
):
    counts = backfill(db, data.dry_run)

    if data.dry_run:
        db.rollback()
        return {"dry_run": True, **counts}

    audit.record(db, admin, "ledger.backfill", "ledger", None,
                 f"Posted historical money to the ledger: {counts}", counts)
    db.commit()

    return {"dry_run": False, **counts}


# =========================================================
# REFUNDS
# =========================================================

def refund_row(refund: Refund, booking: Optional[Booking] = None, customer: Optional[User] = None,
               service: Optional[str] = None) -> dict:
    return {
        "id": refund.id,
        "refund_ref": refund.refund_ref,
        "booking_id": refund.booking_id,
        "payment_id": refund.payment_id,
        "razorpay_payment_id": refund.razorpay_payment_id,
        "razorpay_refund_id": refund.razorpay_refund_id,
        "amount": money(refund.amount),
        "recover_from_partner": money(refund.recover_from_partner),
        "reason": refund.reason,
        "method": refund.method,
        "manual_reference": refund.manual_reference,
        "status": refund.status,
        "failure_reason": refund.failure_reason,
        "requested_by": refund.requested_by,
        "decided_by": refund.decided_by,
        "decision_note": refund.decision_note,
        "created_at": iso(refund.created_at),
        "decided_at": iso(refund.decided_at),
        "processed_at": iso(refund.processed_at),
        "customer": user_brief(customer),
        "service": service,
        "booking_total": money(booking.total_amount) if booking else None,
    }


@router.get("/refunds")
def list_refunds(
    status: Optional[str] = None,
    q: Optional[str] = None,
    booking_id: Optional[str] = None,
    pages: tuple = Depends(paging),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    page, page_size = pages
    Customer = aliased(User)
    query = (
        db.query(Refund, Booking, Customer, Service.title)
        .join(Booking, Booking.id == Refund.booking_id)
        .join(Customer, Customer.id == Booking.user_id)
        .join(Service, Service.id == Booking.service_id)
    )

    if status == "OPEN":
        query = query.filter(Refund.status.in_(OPEN_REFUNDS))
    elif status:
        query = query.filter(Refund.status == status.upper())

    if as_uuid(booking_id):
        query = query.filter(Refund.booking_id == as_uuid(booking_id))

    search = text_search(q, Refund.refund_ref, Refund.razorpay_refund_id, Refund.razorpay_payment_id,
                         Refund.reason, Customer.name, Customer.email, Customer.phone, Service.title)

    if search is not None:
        query = query.filter(search)

    rows, total = paginate(query.order_by(Refund.created_at.desc()), page, page_size)

    summary = {
        status: {"count": int(count), "amount": money(amount)}
        for status, count, amount in db.query(
            Refund.status, func.count(Refund.id), func.coalesce(func.sum(Refund.amount), 0)
        ).group_by(Refund.status)
    }

    return page_of([refund_row(*row) for row in rows], total, page, page_size, summary=summary,
                   refund_window_days=setting("refund_window_days"))


def refundable(db: Session, booking: Booking, detail: BookingDetail, exclude_id=None) -> float:
    """What is left to refund on this booking's payment."""
    taken = db.query(func.coalesce(func.sum(Refund.amount), 0)).filter(
        Refund.booking_id == booking.id,
        Refund.status.notin_((REFUND_REJECTED, REFUND_FAILED)),
        *([Refund.id != exclude_id] if exclude_id else []),
    ).scalar()

    return round(float(detail.amount_paid or 0) - float(taken or 0), 2)


class RefundInput(BaseModel):
    booking_id: str
    amount: float = Field(gt=0, le=10_000_000)
    reason: str = Field(min_length=5, max_length=1000)
    recover_from_partner: float = Field(default=0, ge=0)


@router.post("/refunds")
def request_refund(
    data: RefundInput,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Raise a refund. Support or finance may raise one; only finance sends it."""
    if not (has_permission(admin, "refunds") or has_permission(admin, "trust")):
        raise HTTPException(status_code=403, detail="Your role can't raise refunds.")

    booking = db.get(Booking, as_uuid(data.booking_id)) if as_uuid(data.booking_id) else None
    detail = db.get(BookingDetail, booking.id) if booking else None

    if booking is None or detail is None:
        raise HTTPException(status_code=404, detail="Booking not found")

    if detail.payment_status != "PAID":
        raise HTTPException(status_code=409, detail="This booking hasn't been paid, so there's nothing to refund.")

    window = timedelta(days=setting("refund_window_days"))

    if detail.paid_at and datetime.utcnow() - detail.paid_at > window:
        raise HTTPException(
            status_code=409,
            detail=f"The payment is older than the {int(setting('refund_window_days'))}-day refund window.",
        )

    left = refundable(db, booking, detail)

    if data.amount > left + 0.001:
        raise HTTPException(status_code=409, detail=f"Only ₹{left:,.2f} of this payment is left to refund.")

    share = partner_share(detail)

    if data.recover_from_partner > min(data.amount, share) + 0.001:
        raise HTTPException(
            status_code=422,
            detail=f"Up to ₹{min(data.amount, share):,.2f} can be recovered from the partner's share.",
        )

    cash = detail.payment_method == "CASH"
    txn = (
        db.query(PaymentTransaction).filter(
            PaymentTransaction.booking_id == booking.id,
            PaymentTransaction.status == CAPTURED,
            PaymentTransaction.failure_reason.is_(None),
        ).order_by(PaymentTransaction.captured_at.desc()).first()
    )

    refund = Refund(
        refund_ref=payments_core.new_ref("GZR"),
        booking_id=booking.id,
        payment_id=txn.id if txn else None,
        razorpay_payment_id=None if cash else detail.razorpay_payment_id,
        amount=round(data.amount, 2),
        recover_from_partner=round(data.recover_from_partner, 2),
        reason=data.reason.strip(),
        method="MANUAL" if cash else "RAZORPAY",
        status=REFUND_REQUESTED,
        requested_by=staff_email(admin),
    )
    db.add(refund)
    db.flush()

    audit.record(db, admin, "refund.request", "refund", refund.id,
                 f"Raised refund {refund.refund_ref} of ₹{refund.amount:,.2f}: {refund.reason}",
                 {"booking_id": booking.id, "amount": refund.amount,
                  "recover_from_partner": refund.recover_from_partner})
    db.commit()

    return refund_row(refund, booking)


def finish_refund(db: Session, refund: Refund, processed: bool, failure_reason: Optional[str] = None) -> None:
    """Razorpay (or staff, for cash) finished the refund."""
    booking = db.get(Booking, refund.booking_id)
    detail = db.get(BookingDetail, refund.booking_id)

    if not processed:
        refund.status = REFUND_FAILED
        refund.failure_reason = (failure_reason or "Refund failed")[:500]
        return

    refund.status = REFUND_PROCESSED
    refund.processed_at = datetime.utcnow()

    txn = db.get(PaymentTransaction, refund.payment_id) if refund.payment_id else None
    payments_core.apply_refund_totals(db, txn, float(refund.amount or 0))
    ledger.post_refund(db, refund, booking, booking.partner_id)

    processed_total = db.query(func.coalesce(func.sum(Refund.amount), 0)).filter(
        Refund.booking_id == booking.id, Refund.status == REFUND_PROCESSED
    ).scalar()

    if float(processed_total or 0) + 0.009 >= float(detail.amount_paid or 0):
        lifecycle.set_status(db, booking, detail, lifecycle.REFUNDED, "REFUND",
                             actor_email=refund.decided_by, reason=f"Refund {refund.refund_ref} processed")

    customer = db.get(User, booking.user_id)
    service = db.get(Service, booking.service_id)
    params = {"amount": f"{float(refund.amount):,.2f}", "service": service.title if service else "your booking",
              "ref": refund.refund_ref}
    messaging.notify(
        db, customer, "member", "Refund processed",
        f"₹{params['amount']} refunded for {params['service']}. Reference {refund.refund_ref}.",
        screen="profile", tab="billing",
        sms=("refund_processed", params), email=("refund_processed", params),
        booking_id=booking.id,
    )


class RefundDecision(BaseModel):
    note: Optional[str] = Field(default=None, max_length=500)
    # Cash refunds are paid by hand: the bank or UPI reference
    manual_reference: Optional[str] = Field(default=None, max_length=60)


def open_refund(db: Session, refund_id: str, statuses=(REFUND_REQUESTED,)) -> Refund:
    refund = (
        db.query(Refund).filter(Refund.id == as_uuid(refund_id)).with_for_update().first()
        if as_uuid(refund_id) else None
    )

    if refund is None:
        raise HTTPException(status_code=404, detail="Refund not found")

    if refund.status not in statuses:
        raise HTTPException(status_code=409, detail=f"This refund is {refund.status.lower()}.")

    return refund


@router.post("/refunds/{refund_id}/approve")
def approve_refund(
    refund_id: str,
    data: RefundDecision,
    admin: User = Depends(require_permission("refunds")),
    db: Session = Depends(get_db),
):
    refund = open_refund(db, refund_id)
    booking = db.get(Booking, refund.booking_id)
    detail = db.get(BookingDetail, refund.booking_id)

    # Four eyes on money going out, once a Super Admin turns it on (BUG-26)
    if setting("refund_second_approver") >= 1 and (refund.requested_by or "").lower() == staff_email(admin):
        raise HTTPException(
            status_code=403,
            detail="You raised this refund, so someone else must approve it.",
        )

    # Checked again: another refund may have been sent since this was raised
    if float(refund.amount) > refundable(db, booking, detail, exclude_id=refund.id) + 0.001:
        raise HTTPException(status_code=409, detail="Other refunds have used up this payment.")

    refund.decided_by = staff_email(admin)
    refund.decided_at = datetime.utcnow()
    refund.decision_note = (data.note or "").strip() or None

    if refund.method == "MANUAL":
        if not (data.manual_reference or "").strip():
            raise HTTPException(status_code=422, detail="Pay it back by hand first, then enter the bank or UPI reference.")

        refund.manual_reference = data.manual_reference.strip().upper()
        finish_refund(db, refund, True)
        audit.record(db, admin, "refund.approve", "refund", refund.id,
                     f"Refunded ₹{float(refund.amount):,.2f} by hand (ref {refund.manual_reference})",
                     {"refund_ref": refund.refund_ref, "self_approved": refund.requested_by == refund.decided_by})
        db.commit()
        return refund_row(refund, booking)

    # Saved before calling Razorpay, so a crash can't send it twice
    refund.status = REFUND_PROCESSING
    audit.record(db, admin, "refund.approve", "refund", refund.id,
                 f"Approved refund {refund.refund_ref} of ₹{float(refund.amount):,.2f} through Razorpay",
                 {"refund_ref": refund.refund_ref, "self_approved": refund.requested_by == refund.decided_by})
    db.commit()

    send_refund(db, refund)
    db.commit()

    return refund_row(refund, booking)


def send_refund(db: Session, refund: Refund) -> None:
    try:
        response = razorpay_request(
            "POST",
            f"/payments/{refund.razorpay_payment_id}/refund",
            {
                "amount": to_paise(float(refund.amount)),
                "speed": "normal",
                "receipt": refund.refund_ref,
                "notes": {"booking_id": str(refund.booking_id), "refund_ref": refund.refund_ref},
            },
        )
    except HTTPException as error:
        if error.status_code == 504:
            # May or may not have reached Razorpay; refresh finds out
            refund.failure_reason = "Razorpay didn't answer. Refresh to check."
            return

        finish_refund(db, refund, False, str(error.detail))
        return

    apply_refund_response(db, refund, response)


def apply_refund_response(db: Session, refund: Refund, response: dict) -> None:
    refund.razorpay_refund_id = response.get("id") or refund.razorpay_refund_id
    status = response.get("status")

    if status == "processed":
        finish_refund(db, refund, True)
    elif status == "failed":
        finish_refund(db, refund, False, response.get("error_description") or "Razorpay couldn't refund it")
    else:
        refund.failure_reason = None


@router.post("/refunds/{refund_id}/refresh")
def refresh_refund(
    refund_id: str,
    admin: User = Depends(require_permission("refunds")),
    db: Session = Depends(get_db),
):
    """Ask Razorpay what happened to a refund still processing."""
    refund = open_refund(db, refund_id, (REFUND_PROCESSING,))

    if refund.razorpay_refund_id:
        response = razorpay_request("GET", f"/refunds/{refund.razorpay_refund_id}")
        apply_refund_response(db, refund, response)
    else:
        # Find it by our reference, in case the first call's answer was lost
        listing = razorpay_request("GET", f"/payments/{refund.razorpay_payment_id}/refunds")
        match = next((item for item in listing.get("items", []) if item.get("receipt") == refund.refund_ref), None)

        if match:
            apply_refund_response(db, refund, match)
        else:
            send_refund(db, refund)

    db.commit()
    return refund_row(refund, db.get(Booking, refund.booking_id))


@router.post("/refunds/{refund_id}/reject")
def reject_refund(
    refund_id: str,
    data: RefundDecision,
    admin: User = Depends(require_permission("refunds")),
    db: Session = Depends(get_db),
):
    refund = open_refund(db, refund_id)

    if not (data.note or "").strip():
        raise HTTPException(status_code=422, detail="Say why it's rejected.")

    refund.status = REFUND_REJECTED
    refund.decided_by = staff_email(admin)
    refund.decided_at = datetime.utcnow()
    refund.decision_note = data.note.strip()
    audit.record(db, admin, "refund.reject", "refund", refund.id,
                 f"Rejected refund {refund.refund_ref}: {refund.decision_note}", {"refund_ref": refund.refund_ref})
    db.commit()

    return refund_row(refund, db.get(Booking, refund.booking_id))


# =========================================================
# PARTNER PAYOUT QUEUE
# =========================================================

def mask_account(number: Optional[str]) -> Optional[str]:
    return f"••••{number[-4:]}" if number else None


@router.get("/withdrawals")
def payout_queue(
    status: Optional[str] = None,
    q: Optional[str] = None,
    partner_id: Optional[str] = None,
    pages: tuple = Depends(paging),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Every withdrawal, newest first. Full bank numbers only for finance."""
    page, page_size = pages
    query = (
        db.query(PartnerWithdrawal, Partner, User)
        .join(Partner, Partner.id == PartnerWithdrawal.partner_id)
        .join(User, User.id == Partner.user_id)
    )

    if status == "OPEN":
        query = query.filter(PartnerWithdrawal.status.in_(("REQUESTED", "PROCESSING")))
    elif status:
        query = query.filter(PartnerWithdrawal.status == status.upper())

    if as_uuid(partner_id):
        query = query.filter(PartnerWithdrawal.partner_id == as_uuid(partner_id))

    search = text_search(q, User.name, User.phone, User.email, PartnerWithdrawal.utr, PartnerWithdrawal.upi_id)

    if search is not None:
        query = query.filter(search)

    rows, total = paginate(query.order_by(PartnerWithdrawal.requested_at.desc()), page, page_size)
    finance = has_permission(admin, "finance")

    if finance and any(row[0].account_number for row in rows):
        audit.record(db, admin, "withdrawal.view_bank", "withdrawal", None,
                     "Opened the payout queue with full bank account numbers", {"page": page})
        db.commit()

    items = []

    for withdrawal, partner, user in rows:
        jobs = db.query(func.count(BookingPayout.booking_id)).filter(
            BookingPayout.withdrawal_id == withdrawal.id
        ).scalar()
        items.append({
            "id": withdrawal.id,
            "partner": {"id": partner.id, "name": user.name, "phone": user.phone, "email": user.email},
            "amount": money(withdrawal.amount),
            "method": withdrawal.method,
            "upi_id": withdrawal.upi_id,
            "account_holder": withdrawal.account_holder,
            "account_number": withdrawal.account_number if finance else mask_account(withdrawal.account_number),
            "account_last4": withdrawal.account_last4,
            "ifsc": withdrawal.ifsc,
            "status": withdrawal.status,
            "utr": withdrawal.utr,
            "razorpay_payout_id": withdrawal.razorpay_payout_id,
            "rejection_reason": withdrawal.rejection_reason,
            "requested_at": iso(withdrawal.requested_at),
            "decided_at": iso(withdrawal.decided_at),
            "jobs": int(jobs or 0),
            "in_ledger": ledger.already_posted(db, f"withdrawal:{withdrawal.id}"),
        })

    summary = {
        status: {"count": int(count), "amount": money(amount)}
        for status, count, amount in db.query(
            PartnerWithdrawal.status, func.count(PartnerWithdrawal.id),
            func.coalesce(func.sum(PartnerWithdrawal.amount), 0),
        ).group_by(PartnerWithdrawal.status)
    }

    held = (
        db.query(func.count(BookingServiceReport.booking_id))
        .join(BookingDetail, BookingDetail.booking_id == BookingServiceReport.booking_id)
        .filter(BookingServiceReport.under_investigation.is_(True), BookingDetail.payment_status == "PAID")
        .scalar()
    )

    return page_of(items, total, page, page_size, summary=summary, held_jobs=int(held or 0),
                   approval_required=setting("payout_approval_required") >= 1, can_pay=has_permission(admin, "finance"))


@router.get("/withdrawals/{withdrawal_id}/jobs")
def withdrawal_jobs(withdrawal_id: str, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    rows = (
        db.query(BookingPayout, BookingDetail, Booking, Service.title)
        .join(BookingDetail, BookingDetail.booking_id == BookingPayout.booking_id)
        .join(Booking, Booking.id == BookingPayout.booking_id)
        .join(Service, Service.id == Booking.service_id)
        .filter(BookingPayout.withdrawal_id == as_uuid(withdrawal_id))
        .order_by(BookingDetail.paid_at)
        .all()
    ) if as_uuid(withdrawal_id) else []

    return [
        {
            "booking_id": booking.id,
            "service": title,
            "paid_at": iso(detail.paid_at),
            "amount_paid": money(detail.amount_paid),
            "partner_share": money(partner_share(detail)),
            "method": detail.payment_method or "ONLINE",
            "payout_status": payout.status,
            "transfer_id": payout.razorpay_transfer_id,
            "error": payout.error,
        }
        for payout, detail, booking, title in rows
    ]


# =========================================================
# WEBHOOKS
# =========================================================

@router.get("/webhooks")
def list_webhooks(
    status: Optional[Literal["failed", "invalid", "processed"]] = None,
    pages: tuple = Depends(paging),
    admin: User = Depends(require_permission("finance")),
    db: Session = Depends(get_db),
):
    page, page_size = pages
    query = db.query(PaymentWebhookEvent)

    if status == "failed":
        query = query.filter(PaymentWebhookEvent.signature_valid.is_(True), PaymentWebhookEvent.processed.is_(False))
    elif status == "invalid":
        query = query.filter(PaymentWebhookEvent.signature_valid.is_(False))
    elif status == "processed":
        query = query.filter(PaymentWebhookEvent.processed.is_(True), PaymentWebhookEvent.signature_valid.is_(True))

    rows, total = paginate(query.order_by(PaymentWebhookEvent.received_at.desc()), page, page_size)

    return page_of(
        [
            {
                "id": row.id, "event_id": row.event_id, "event_type": row.event_type,
                "signature_valid": row.signature_valid, "entity_id": row.entity_id,
                "processed": row.processed, "outcome": row.outcome, "error": row.error,
                "payload": row.payload, "received_at": iso(row.received_at),
                "processed_at": iso(row.processed_at),
            }
            for row in rows
        ],
        total, page, page_size,
    )


# =========================================================
# DATA INTEGRITY
# Do bookings, payments, the ledger and payouts agree?
# =========================================================

@router.get("/integrity")
def integrity(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    checks = []

    def add(key: str, title: str, items: list, detail: str):
        checks.append({"key": key, "title": title, "ok": not items, "count": len(items),
                       "detail": detail, "examples": items[:10]})

    paid_online = (
        db.query(BookingDetail.booking_id, BookingDetail.razorpay_payment_id)
        .filter(BookingDetail.payment_status == "PAID",
                (BookingDetail.payment_method.is_(None)) | (BookingDetail.payment_method != "CASH"))
        .all()
    )
    journals = {ref for (ref,) in db.query(LedgerEntry.journal_ref).distinct()}
    add("paid_not_in_ledger", "Paid online bookings missing from the ledger",
        [str(booking_id) for booking_id, payment_id in paid_online if f"payment:{payment_id}" not in journals],
        "Run the ledger backfill once; new payments are posted automatically.")

    paid_cash = db.query(BookingDetail.booking_id).filter(
        BookingDetail.payment_status == "PAID", BookingDetail.payment_method == "CASH").all()
    add("cash_not_in_ledger", "Cash bookings missing from the ledger",
        [str(booking_id) for (booking_id,) in paid_cash if f"cash:{booking_id}" not in journals],
        "Run the ledger backfill once.")

    add("unbalanced", "Journals whose debits and credits differ",
        [row["journal_ref"] for row in unbalanced_journals(db, 50)],
        "Should never happen; correct with an adjustment and report it.")

    captured = {
        booking_id for (booking_id,) in db.query(PaymentTransaction.booking_id).filter(
            PaymentTransaction.status == CAPTURED, PaymentTransaction.failure_reason.is_(None))
    }
    paid_ids = {booking_id for booking_id, _ in paid_online} | {booking_id for (booking_id,) in paid_cash}
    add("captured_not_paid", "Captured payments on bookings not marked paid",
        [str(booking_id) for booking_id in captured - paid_ids],
        "The payment was taken but the booking wasn't updated. Open the booking.")

    add("duplicates", "Bookings paid twice",
        [str(booking_id) for (booking_id,) in db.query(PaymentTransaction.booking_id).filter(
            PaymentTransaction.failure_reason == payments_core.DUPLICATE_NOTE)],
        "Refund the second payment from Refund Management.")

    unverified = (
        db.query(Booking.id)
        .join(BookingDetail, BookingDetail.booking_id == Booking.id)
        .outerjoin(BookingServiceReport, BookingServiceReport.booking_id == Booking.id)
        .filter(BookingDetail.verification_mode == lifecycle.SERVER_MODE, Booking.status == "COMPLETED",
                (BookingServiceReport.booking_id.is_(None)) | (BookingServiceReport.completion_verified_at.is_(None)))
        .all()
    )
    add("completed_unverified", "Server-code bookings completed without a verified completion code",
        [str(booking_id) for (booking_id,) in unverified],
        "A device reported completion the backend didn't verify. Investigate.")

    paid_withdrawals = db.query(PartnerWithdrawal.id).filter(PartnerWithdrawal.status == "PAID").all()
    add("payouts_not_in_ledger", "Paid withdrawals missing from the ledger",
        [str(wid) for (wid,) in paid_withdrawals if f"withdrawal:{wid}" not in journals],
        "Run the ledger backfill once.")

    overpaid = []
    refunded = defaultdict(float)

    for booking_id, amount in db.query(Refund.booking_id, Refund.amount).filter(Refund.status == REFUND_PROCESSED):
        refunded[booking_id] += float(amount or 0)

    for booking_id, total in refunded.items():
        detail = db.get(BookingDetail, booking_id)
        if detail and total > float(detail.amount_paid or 0) + 0.009:
            overpaid.append(str(booking_id))

    add("over_refunded", "Bookings refunded more than was paid", overpaid, "Should never happen. Investigate.")

    return {"checked_at": iso(datetime.utcnow()), "ok": all(check["ok"] for check in checks), "checks": checks}
