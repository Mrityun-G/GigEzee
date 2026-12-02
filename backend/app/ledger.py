"""
The financial ledger: an append-only, double-entry journal.

Each money event posts one journal - a few lines whose debits equal their
credits. Every line has a unique entry_ref built from the event, so
posting the same event again (a retried request, a webhook arriving after
the app's confirmation, the backfill running twice) adds nothing.

Accounts (app/models/finance.ACCOUNTS):
    GATEWAY              money GigEzee holds (Razorpay balance, bank)
    PLATFORM_COMMISSION  GigEzee's commission            (income)
    PLATFORM_TRUST_FEE   GigEzee's trust fees            (income)
    GST_PAYABLE          GST collected for the government (owed)
    PARTNER_PAYABLE      what GigEzee owes partners       (owed)
    REFUNDS              money returned to customers

The functions here don't commit; they post inside the caller's
transaction so the money record and the change it describes are saved
together.
"""

from datetime import datetime
from typing import Iterable, Optional

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.finance import (
    ACCOUNTS, GATEWAY, GST_PAYABLE, PARTNER_PAYABLE, PLATFORM_COMMISSION,
    PLATFORM_TRUST_FEE, REFUNDS, LedgerEntry,
)


class LedgerError(ValueError):
    pass


def _paise(value) -> int:
    return int(round(float(value or 0) * 100))


def already_posted(db: Session, journal_ref: str) -> bool:
    return db.query(LedgerEntry.id).filter(LedgerEntry.journal_ref == journal_ref).first() is not None


def post(
    db: Session,
    journal_ref: str,
    entry_type: str,
    lines: Iterable[tuple],
    description: str,
    created_by: str = "system",
    **links,
) -> bool:
    """
    Post a journal. `lines` are (key, account, debit, credit[, partner_id]).
    Zero lines are skipped. Returns False if this journal was posted before.
    Raises LedgerError if it doesn't balance or names an unknown account.
    """
    prepared = []

    for line in lines:
        key, account, debit, credit = line[:4]
        partner_id = line[4] if len(line) > 4 else links.get("partner_id")

        if account not in ACCOUNTS:
            raise LedgerError(f"Unknown ledger account {account}")

        debit_p, credit_p = _paise(debit), _paise(credit)

        if debit_p < 0 or credit_p < 0:
            raise LedgerError("Ledger amounts can't be negative")

        if debit_p == 0 and credit_p == 0:
            continue

        prepared.append((key, account, debit_p, credit_p, partner_id))

    if not prepared:
        return False

    if sum(p[2] for p in prepared) != sum(p[3] for p in prepared):
        raise LedgerError(f"Journal {journal_ref} doesn't balance")

    if already_posted(db, journal_ref):
        return False

    now = datetime.utcnow()

    try:
        # A savepoint, so a concurrent post of the same journal (unique
        # entry_ref) rolls back only this journal, not the caller's work
        with db.begin_nested():
            for key, account, debit_p, credit_p, partner_id in prepared:
                db.add(LedgerEntry(
                    journal_ref=journal_ref,
                    entry_ref=f"{journal_ref}:{key}",
                    entry_type=entry_type,
                    account=account,
                    debit=debit_p / 100,
                    credit=credit_p / 100,
                    booking_id=links.get("booking_id"),
                    payment_id=links.get("payment_id"),
                    refund_id=links.get("refund_id"),
                    withdrawal_id=links.get("withdrawal_id"),
                    partner_id=partner_id,
                    customer_id=links.get("customer_id"),
                    description=description,
                    created_by=created_by,
                    created_at=now,
                ))
            db.flush()
    except IntegrityError:
        return False

    return True


# ---------------------------------------------------------
# The events
# ---------------------------------------------------------

def _shares(detail, split: Optional[dict]) -> tuple:
    """(commission, trust fee) as stored on the booking, else from the split."""
    if detail.commission_amount is not None or split is None:
        return float(detail.commission_amount or 0), float(detail.trust_fee or 0)

    return float(split.get("commission") or 0), float(split.get("trust_fee") or 0)


def post_online_payment(db: Session, payment, detail, booking, partner_id, split: Optional[dict] = None) -> bool:
    """A captured Razorpay payment, split the way the bill was."""
    total = float(detail.amount_paid or 0)
    commission, trust_fee = _shares(detail, split)
    tax = round(float(detail.cgst_amount or 0) + float(detail.sgst_amount or 0), 2)
    partner = round(total - commission - trust_fee - tax, 2)

    return post(
        db,
        f"payment:{payment.razorpay_payment_id or payment.transaction_ref}",
        "PAYMENT_CAPTURED",
        [
            ("gateway", GATEWAY, total, 0),
            ("commission", PLATFORM_COMMISSION, 0, commission),
            ("trust_fee", PLATFORM_TRUST_FEE, 0, trust_fee),
            ("gst", GST_PAYABLE, 0, tax),
            ("partner", PARTNER_PAYABLE, 0, partner, partner_id),
        ],
        f"Customer payment {payment.transaction_ref} for booking {booking.id}",
        booking_id=booking.id,
        payment_id=payment.id,
        partner_id=partner_id,
        customer_id=booking.user_id,
    )


def post_cash_payment(db: Session, payment, detail, booking, partner_id, split: Optional[dict] = None) -> bool:
    """
    Cash handed to the partner. GigEzee never held it, so the partner now
    owes GigEzee its share: that comes off what GigEzee owes them.
    """
    commission, trust_fee = _shares(detail, split)
    tax = round(float(detail.cgst_amount or 0) + float(detail.sgst_amount or 0), 2)
    owed = round(commission + trust_fee + tax, 2)

    return post(
        db,
        f"cash:{booking.id}",
        "CASH_PAYMENT",
        [
            ("partner", PARTNER_PAYABLE, owed, 0, partner_id),
            ("commission", PLATFORM_COMMISSION, 0, commission),
            ("trust_fee", PLATFORM_TRUST_FEE, 0, trust_fee),
            ("gst", GST_PAYABLE, 0, tax),
        ],
        f"Cash payment {payment.transaction_ref} kept by the partner; GigEzee's share is due from them",
        booking_id=booking.id,
        payment_id=payment.id,
        partner_id=partner_id,
        customer_id=booking.user_id,
    )


def post_payout(db: Session, withdrawal, reference: Optional[str] = None) -> bool:
    amount = float(withdrawal.amount or 0)

    return post(
        db,
        f"withdrawal:{withdrawal.id}",
        "PAYOUT",
        [
            ("partner", PARTNER_PAYABLE, amount, 0, withdrawal.partner_id),
            ("gateway", GATEWAY, 0, amount),
        ],
        f"Partner withdrawal paid ({withdrawal.method}{', ref ' + reference if reference else ''})",
        withdrawal_id=withdrawal.id,
        partner_id=withdrawal.partner_id,
    )


def post_payout_reversal(db: Session, withdrawal, reason: str) -> bool:
    if not already_posted(db, f"withdrawal:{withdrawal.id}"):
        return False

    amount = float(withdrawal.amount or 0)

    return post(
        db,
        f"withdrawal-reversal:{withdrawal.id}",
        "PAYOUT_REVERSAL",
        [
            ("gateway", GATEWAY, amount, 0),
            ("partner", PARTNER_PAYABLE, 0, amount, withdrawal.partner_id),
        ],
        f"Partner withdrawal reversed: {reason}",
        withdrawal_id=withdrawal.id,
        partner_id=withdrawal.partner_id,
    )


def post_refund(db: Session, refund, booking, partner_id) -> bool:
    amount = float(refund.amount or 0)
    recovered = min(float(refund.recover_from_partner or 0), amount)

    return post(
        db,
        f"refund:{refund.refund_ref}",
        "REFUND",
        [
            ("refunds", REFUNDS, amount, 0),
            ("gateway", GATEWAY, 0, amount),
            ("recovery_partner", PARTNER_PAYABLE, recovered, 0, partner_id),
            ("recovery_refunds", REFUNDS, 0, recovered),
        ],
        f"Refund {refund.refund_ref}: {refund.reason}",
        booking_id=booking.id,
        refund_id=refund.id,
        payment_id=refund.payment_id,
        partner_id=partner_id,
        customer_id=booking.user_id,
    )


def post_adjustment(
    db: Session,
    reference: str,
    debit_account: str,
    credit_account: str,
    amount: float,
    reason: str,
    staff_email: str,
    partner_id=None,
    booking_id=None,
) -> bool:
    if amount <= 0:
        raise LedgerError("An adjustment needs an amount above zero")

    if debit_account == credit_account:
        raise LedgerError("Pick two different accounts")

    return post(
        db,
        f"adjustment:{reference}",
        "ADJUSTMENT",
        [
            ("debit", debit_account, amount, 0, partner_id if debit_account == PARTNER_PAYABLE else None),
            ("credit", credit_account, 0, amount, partner_id if credit_account == PARTNER_PAYABLE else None),
        ],
        f"Adjustment: {reason}",
        created_by=staff_email,
        booking_id=booking_id,
    )
