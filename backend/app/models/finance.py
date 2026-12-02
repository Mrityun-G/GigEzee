"""
Money records: every payment attempt, every Razorpay webhook, the
double-entry ledger and refunds.

booking_details still holds each booking's bill and split (the apps and
the partner balance read it). These tables add what it can't hold: more
than one attempt per booking, failures, refunds, and an append-only
journal that can be added up to check the books.
"""

from datetime import datetime
import uuid

from sqlalchemy import (
    JSON, Boolean, Column, DateTime, ForeignKey, Numeric, String, Text,
)
from sqlalchemy.dialects.postgresql import UUID

from app.database import Base


# Two decimal places in Postgres, plain floats in Python
Money = Numeric(14, 2, asdecimal=False)


# payments.status
CREATED = "CREATED"
AUTHORIZED = "AUTHORIZED"
CAPTURED = "CAPTURED"
FAILED = "FAILED"

# payments.refund_status
REFUND_NONE = "NONE"
REFUND_PARTIAL = "PARTIAL"
REFUND_FULL = "FULL"


class PaymentTransaction(Base):
    """
    One attempt to pay a booking: a Razorpay order and what became of it,
    or a cash payment the partner confirmed.
    """
    __tablename__ = "payments"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)

    # GigEzee's own reference, shown to staff and in exports
    transaction_ref = Column(String, nullable=False, unique=True)

    booking_id = Column(UUID(as_uuid=True), ForeignKey("bookings.id"), nullable=False, index=True)

    customer_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True, index=True)

    partner_id = Column(UUID(as_uuid=True), ForeignKey("partners.id"), nullable=True, index=True)

    service_title = Column(String, nullable=True)

    # ONLINE or CASH
    channel = Column(String, nullable=False, default="ONLINE")

    # What Razorpay says was used: upi, card, netbanking, wallet... or cash
    payment_method = Column(String, nullable=True)

    razorpay_order_id = Column(String, nullable=True, unique=True)

    razorpay_payment_id = Column(String, nullable=True, unique=True)

    currency = Column(String, nullable=False, default="INR")

    service_amount = Column(Money, nullable=False, default=0)

    extras_amount = Column(Money, nullable=False, default=0)

    discount_amount = Column(Money, nullable=False, default=0)

    trust_fee = Column(Money, nullable=False, default=0)

    tax_amount = Column(Money, nullable=False, default=0)

    total_amount = Column(Money, nullable=False, default=0)

    commission_amount = Column(Money, nullable=False, default=0)

    partner_amount = Column(Money, nullable=False, default=0)

    amount_refunded = Column(Money, nullable=False, default=0)

    status = Column(String, nullable=False, default=CREATED, index=True)

    refund_status = Column(String, nullable=False, default=REFUND_NONE)

    failure_code = Column(String, nullable=True)

    failure_reason = Column(String, nullable=True)

    # VERIFY (the app's confirmation), WEBHOOK, CASH or BACKFILL
    recorded_via = Column(String, nullable=True)

    captured_at = Column(DateTime, nullable=True, index=True)

    failed_at = Column(DateTime, nullable=True)

    created_at = Column(DateTime, nullable=False, default=datetime.utcnow, index=True)

    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)


class PaymentWebhookEvent(Base):
    """
    Every webhook Razorpay sent, kept whether or not its signature was
    valid. The event id is unique, so a replayed event is ignored.
    """
    __tablename__ = "payment_webhook_events"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)

    event_id = Column(String, nullable=False, unique=True)

    event_type = Column(String, nullable=True, index=True)

    signature_valid = Column(Boolean, nullable=False, default=False)

    # The payment, refund or payout id the event is about
    entity_id = Column(String, nullable=True, index=True)

    # The fields used, not the whole body (no card or contact details)
    payload = Column(JSON, nullable=True)

    processed = Column(Boolean, nullable=False, default=False)

    outcome = Column(String, nullable=True)

    error = Column(Text, nullable=True)

    received_at = Column(DateTime, nullable=False, default=datetime.utcnow, index=True)

    processed_at = Column(DateTime, nullable=True)


# Ledger accounts
GATEWAY = "GATEWAY"
PLATFORM_COMMISSION = "PLATFORM_COMMISSION"
PLATFORM_TRUST_FEE = "PLATFORM_TRUST_FEE"
GST_PAYABLE = "GST_PAYABLE"
PARTNER_PAYABLE = "PARTNER_PAYABLE"
REFUNDS = "REFUNDS"

ACCOUNTS = {
    GATEWAY: "Money held (Razorpay / GigEzee bank)",
    PLATFORM_COMMISSION: "GigEzee commission",
    PLATFORM_TRUST_FEE: "GigEzee trust fees",
    GST_PAYABLE: "GST payable",
    PARTNER_PAYABLE: "Owed to partners",
    REFUNDS: "Refunds",
}


class LedgerEntry(Base):
    """
    One line of a double-entry journal. Lines sharing a journal_ref
    balance (total debit = total credit). entry_ref is unique, so posting
    the same event twice adds nothing. In Postgres a trigger refuses
    UPDATE and DELETE on this table: a mistake is corrected with a new
    ADJUSTMENT journal, never by editing.
    """
    __tablename__ = "financial_ledger"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)

    journal_ref = Column(String, nullable=False, index=True)

    entry_ref = Column(String, nullable=False, unique=True)

    # PAYMENT_CAPTURED, CASH_PAYMENT, PAYOUT, PAYOUT_REVERSAL, REFUND,
    # REFUND_RECOVERY, ADJUSTMENT, BACKFILL
    entry_type = Column(String, nullable=False, index=True)

    account = Column(String, nullable=False, index=True)

    debit = Column(Money, nullable=False, default=0)

    credit = Column(Money, nullable=False, default=0)

    booking_id = Column(UUID(as_uuid=True), ForeignKey("bookings.id"), nullable=True, index=True)

    payment_id = Column(UUID(as_uuid=True), ForeignKey("payments.id"), nullable=True)

    refund_id = Column(UUID(as_uuid=True), ForeignKey("refunds.id"), nullable=True)

    withdrawal_id = Column(UUID(as_uuid=True), ForeignKey("partner_withdrawals.id"), nullable=True)

    partner_id = Column(UUID(as_uuid=True), ForeignKey("partners.id"), nullable=True, index=True)

    customer_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)

    description = Column(Text, nullable=True)

    # Staff email, or "system"
    created_by = Column(String, nullable=False, default="system")

    created_at = Column(DateTime, nullable=False, default=datetime.utcnow, index=True)


# refunds.status
REFUND_REQUESTED = "REQUESTED"
REFUND_PROCESSING = "PROCESSING"
REFUND_PROCESSED = "PROCESSED"
REFUND_FAILED = "FAILED"
REFUND_REJECTED = "REJECTED"


class Refund(Base):
    """
    Money returned to a customer. Requested by staff, approved by
    finance, then sent through Razorpay (online payments) or recorded
    with a bank reference (cash payments refunded by hand).
    """
    __tablename__ = "refunds"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)

    # Sent to Razorpay as the refund's receipt, so a retry can be matched
    refund_ref = Column(String, nullable=False, unique=True)

    booking_id = Column(UUID(as_uuid=True), ForeignKey("bookings.id"), nullable=False, index=True)

    payment_id = Column(UUID(as_uuid=True), ForeignKey("payments.id"), nullable=True)

    razorpay_payment_id = Column(String, nullable=True)

    razorpay_refund_id = Column(String, nullable=True, unique=True)

    amount = Column(Money, nullable=False)

    # How much of it comes back out of the partner's earnings
    recover_from_partner = Column(Money, nullable=False, default=0)

    # The withdrawal the recovery was taken from (it lowers the partner's
    # balance until then); cleared if that withdrawal fails
    recovery_withdrawal_id = Column(
        UUID(as_uuid=True), ForeignKey("partner_withdrawals.id"), nullable=True, index=True
    )

    reason = Column(Text, nullable=False)

    # RAZORPAY or MANUAL
    method = Column(String, nullable=False, default="RAZORPAY")

    manual_reference = Column(String, nullable=True)

    status = Column(String, nullable=False, default=REFUND_REQUESTED, index=True)

    failure_reason = Column(Text, nullable=True)

    requested_by = Column(String, nullable=False)

    decided_by = Column(String, nullable=True)

    decision_note = Column(Text, nullable=True)

    created_at = Column(DateTime, nullable=False, default=datetime.utcnow, index=True)

    decided_at = Column(DateTime, nullable=True)

    processed_at = Column(DateTime, nullable=True)

    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)
