"""
Admin portal: the Super Admin dashboard and the marketplace reports.

Every figure is worked out from the database on each request; nothing is
cached or estimated. Revenue means GigEzee's own income (trust fees plus
commission); "customer payments" is everything customers paid, including
GST and the partners' shares.
"""

from collections import OrderedDict, defaultdict
from datetime import date, datetime, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import case, func
from sqlalchemy.orm import Session, aliased

from app import lifecycle
from app.admin_common import iso, money, number
from app.authz import require_admin
from app.database import get_db
from app.models.booking import Booking
from app.models.booking_detail import BookingDetail
from app.models.dispute import CATEGORIES, PartnerComplaint
from app.models.escalation import Complaint
from app.models.evidence import ServiceEvidence
from app.models.finance import (
    CAPTURED, FAILED, REFUND_PROCESSED, LedgerEntry, PaymentTransaction, Refund,
)
from app.models.partner import Partner
from app.models.payout import PartnerWithdrawal
from app.models.review import Review
from app.models.service import Service
from app.models.user import User
from app.models.verification import VerificationAttempt
from app.routers.admin_core import recent_activity
from app.routers.admin_money import REPORTS, _when, partner_balances

router = APIRouter(prefix="/admin", tags=["Admin portal: dashboard"])

ACTIVE = ("PENDING", "ACCEPTED", "IN_PROGRESS")
CANCELLED = ("CANCELLED", "DECLINED", "EXPIRED", "WITHDRAWN")


def not_deleted():
    return ~User.firebase_uid.startswith("deleted:")


def _day(value) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, (date, datetime)):
        return value.isoformat()[:10]
    return str(value)[:10]


def daily_money(db: Session, since: datetime) -> dict:
    """{YYYY-MM-DD: {...}} for paid bookings since `since`."""
    rows = (
        db.query(
            func.date(BookingDetail.paid_at),
            func.count(BookingDetail.booking_id),
            func.coalesce(func.sum(BookingDetail.amount_paid), 0),
            func.coalesce(func.sum(BookingDetail.trust_fee), 0),
            func.coalesce(func.sum(BookingDetail.commission_amount), 0),
        )
        .filter(BookingDetail.payment_status == "PAID", BookingDetail.paid_at >= since)
        .group_by(func.date(BookingDetail.paid_at))
        .all()
    )
    result = {}

    for day, count, collected, trust, commission in rows:
        key = _day(day)
        if key:
            result[key] = {"payments": int(count), "collected": number(collected),
                           "revenue": number(trust) + number(commission), "commission": number(commission)}

    refunds = (
        db.query(func.date(Refund.processed_at), func.coalesce(func.sum(Refund.amount), 0))
        .filter(Refund.status == REFUND_PROCESSED, Refund.processed_at >= since)
        .group_by(func.date(Refund.processed_at)).all()
    )

    for day, amount in refunds:
        key = _day(day)
        if key:
            result.setdefault(key, {"payments": 0, "collected": 0.0, "revenue": 0.0, "commission": 0.0})
            result[key]["refunds"] = number(amount)

    return result


def series(daily: dict, keys: list) -> list:
    return [
        {"period": key, "payments": daily.get(key, {}).get("payments", 0),
         "collected": money(daily.get(key, {}).get("collected", 0)),
         "revenue": money(daily.get(key, {}).get("revenue", 0)),
         "refunds": money(daily.get(key, {}).get("refunds", 0))}
        for key in keys
    ]


def rolled(daily: dict, key_of) -> list:
    buckets = OrderedDict()

    for day in sorted(daily):
        key = key_of(datetime.strptime(day, "%Y-%m-%d").date())
        bucket = buckets.setdefault(key, {"payments": 0, "collected": 0.0, "revenue": 0.0, "refunds": 0.0})
        for field in bucket:
            bucket[field] += daily[day].get(field, 0)

    return buckets


@router.get("/dashboard")
def dashboard(
    days: int = Query(30, ge=7, le=365),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    now = datetime.utcnow()
    today = now.date()
    since = datetime.combine(today - timedelta(days=days - 1), datetime.min.time())
    year_ago = datetime.combine(today.replace(day=1) - timedelta(days=335), datetime.min.time()).replace(day=1)

    customers = db.query(func.count(User.id)).filter(User.role != "PARTNER", not_deleted()).scalar()
    partner_rows = (
        db.query(Partner.is_verified, Partner.id_check_status, Partner.police_verification_status)
        .join(User, User.id == Partner.user_id).filter(not_deleted()).all()
    )

    statuses = dict(db.query(Booking.status, func.count(Booking.id)).group_by(Booking.status).all())
    lifecycle_counts = dict(
        db.query(BookingDetail.lifecycle_status, func.count(BookingDetail.booking_id))
        .group_by(BookingDetail.lifecycle_status).all()
    )

    paid = db.query(
        func.count(BookingDetail.booking_id),
        func.coalesce(func.sum(BookingDetail.amount_paid), 0),
        func.coalesce(func.sum(BookingDetail.trust_fee), 0),
        func.coalesce(func.sum(BookingDetail.commission_amount), 0),
        func.coalesce(func.sum(func.coalesce(BookingDetail.cgst_amount, 0) + func.coalesce(BookingDetail.sgst_amount, 0)), 0),
        func.coalesce(func.sum(BookingDetail.partner_payout), 0),
    ).filter(BookingDetail.payment_status == "PAID").one()

    payouts_paid = db.query(func.count(PartnerWithdrawal.id), func.coalesce(func.sum(PartnerWithdrawal.amount), 0)).filter(
        PartnerWithdrawal.status == "PAID").one()
    payouts_open = db.query(func.count(PartnerWithdrawal.id), func.coalesce(func.sum(PartnerWithdrawal.amount), 0)).filter(
        PartnerWithdrawal.status.in_(("REQUESTED", "PROCESSING"))).one()
    payouts_failed = db.query(func.count(PartnerWithdrawal.id)).filter(
        PartnerWithdrawal.status.in_(("FAILED", "REJECTED"))).scalar()
    balances = partner_balances(db)

    refunds = db.query(func.count(Refund.id), func.coalesce(func.sum(Refund.amount), 0)).filter(
        Refund.status == REFUND_PROCESSED).one()
    refunds_open = db.query(func.count(Refund.id)).filter(Refund.status.in_(("REQUESTED", "PROCESSING"))).scalar()

    failed = db.query(func.count(PaymentTransaction.id)).filter(PaymentTransaction.status == FAILED).scalar()
    failed_recent = db.query(func.count(PaymentTransaction.id)).filter(
        PaymentTransaction.status == FAILED, PaymentTransaction.failed_at >= since).scalar()

    customer_complaints = db.query(func.count(Complaint.id)).scalar()
    customer_open = db.query(func.count(Complaint.id)).filter(
        Complaint.status.in_(("OPEN", "RESPONDED", "NEEDS_REVIEW"))).scalar()
    partner_complaints = db.query(func.count(PartnerComplaint.id)).scalar()
    partner_open = db.query(func.count(PartnerComplaint.id)).filter(
        PartnerComplaint.status.in_(("OPEN", "INVESTIGATING"))).scalar()

    daily = daily_money(db, min(since, year_ago))
    day_keys = [(today - timedelta(days=offset)).isoformat() for offset in range(days - 1, -1, -1)]

    weekly = rolled({k: v for k, v in daily.items() if k >= (today - timedelta(weeks=12)).isoformat()},
                    lambda d: (d - timedelta(days=d.weekday())).isoformat())
    monthly = rolled({k: v for k, v in daily.items() if k >= year_ago.date().isoformat()},
                     lambda d: d.strftime("%Y-%m"))

    bookings_per_day = {
        _day(day): int(count)
        for day, count in db.query(func.date(Booking.created_at), func.count(Booking.id))
        .filter(Booking.created_at >= since).group_by(func.date(Booking.created_at))
    }

    categories = [
        {"category": category, "bookings": int(total), "completed": int(done or 0),
         "collected": money(collected), "revenue": money(revenue)}
        for category, total, done, collected, revenue in (
            db.query(
                Service.category,
                func.count(Booking.id),
                func.sum(case((Booking.status == "COMPLETED", 1), else_=0)),
                func.coalesce(func.sum(case((BookingDetail.payment_status == "PAID", BookingDetail.amount_paid), else_=0)), 0),
                func.coalesce(func.sum(case((BookingDetail.payment_status == "PAID",
                                             func.coalesce(BookingDetail.trust_fee, 0) + func.coalesce(BookingDetail.commission_amount, 0)),
                                            else_=0)), 0),
            )
            .join(Service, Service.id == Booking.service_id)
            .outerjoin(BookingDetail, BookingDetail.booking_id == Booking.id)
            .group_by(Service.category)
            .order_by(func.count(Booking.id).desc())
        )
    ]

    PartnerUser = aliased(User)
    performance = [
        {
            "partner_id": partner_id, "name": name, "jobs": int(jobs), "completed": int(completed or 0),
            "cancelled": int(cancelled or 0),
            "completion_rate": round(100 * int(completed or 0) / max(int(completed or 0) + int(cancelled or 0), 1)),
            "earnings": money(earnings),
        }
        for partner_id, name, jobs, completed, cancelled, earnings in (
            db.query(
                Partner.id, PartnerUser.name, func.count(Booking.id),
                func.sum(case((Booking.status == "COMPLETED", 1), else_=0)),
                func.sum(case((Booking.status.in_(CANCELLED), 1), else_=0)),
                func.coalesce(func.sum(case((BookingDetail.payment_status == "PAID", BookingDetail.partner_payout), else_=0)), 0),
            )
            .join(Booking, Booking.partner_id == Partner.id)
            .join(PartnerUser, PartnerUser.id == Partner.user_id)
            .outerjoin(BookingDetail, BookingDetail.booking_id == Booking.id)
            .group_by(Partner.id, PartnerUser.name)
            .order_by(func.sum(case((Booking.status == "COMPLETED", 1), else_=0)).desc(), func.count(Booking.id).desc())
            .limit(10)
        )
    ]

    ratings = dict(
        db.query(Booking.partner_id, func.avg(Review.rating))
        .join(Review, Review.booking_id == Booking.id)
        .filter(Booking.partner_id.in_([row["partner_id"] for row in performance] or [None]))
        .group_by(Booking.partner_id).all()
    )

    for row in performance:
        avg = ratings.get(row["partner_id"])
        row["rating"] = round(float(avg), 2) if avg is not None else None

    Customer = aliased(User)
    recent_payments = [
        {
            "transaction_ref": txn.transaction_ref, "booking_id": txn.booking_id, "customer": name,
            "service": txn.service_title, "amount": money(txn.total_amount), "status": txn.status,
            "method": txn.payment_method or txn.channel.lower(), "failure_reason": txn.failure_reason,
            "at": iso(txn.captured_at or txn.failed_at or txn.created_at),
        }
        for txn, name in (
            db.query(PaymentTransaction, Customer.name)
            .outerjoin(Customer, Customer.id == PaymentTransaction.customer_id)
            .order_by(PaymentTransaction.created_at.desc()).limit(10)
        )
    ]

    return {
        "generated_at": iso(now),
        "days": days,
        "people": {
            "customers": int(customers or 0),
            "partners": len(partner_rows),
            "verified_partners": sum(1 for verified, *_ in partner_rows if verified),
            "pending_verifications": sum(
                1 for _, id_status, police in partner_rows if id_status == "UNDER_REVIEW" or police == "UNDER_REVIEW"
            ),
        },
        "bookings": {
            "total": int(sum(statuses.values())),
            "active": int(sum(statuses.get(status, 0) for status in ACTIVE)),
            "completed": int(statuses.get("COMPLETED", 0)),
            "cancelled": int(sum(statuses.get(status, 0) for status in CANCELLED)),
            "disputed": int(lifecycle_counts.get(lifecycle.DISPUTED, 0)),
            "refunded": int(lifecycle_counts.get(lifecycle.REFUNDED, 0)),
            "by_status": {status: int(count) for status, count in statuses.items()},
            "by_lifecycle": [
                {"status": status, "label": label, "count": int(lifecycle_counts.get(status, 0))}
                for status, label in lifecycle.LABELS.items()
            ],
            "per_day": [{"date": key, "bookings": bookings_per_day.get(key, 0)} for key in day_keys],
        },
        "money": {
            "paid_bookings": int(paid[0]),
            "customer_payments": money(paid[1]),
            "revenue": money(number(paid[2]) + number(paid[3])),
            "commission": money(paid[3]),
            "trust_fees": money(paid[2]),
            "gst": money(paid[4]),
            "partner_earnings": money(paid[5]),
            "partner_payouts": money(payouts_paid[1]),
            "partner_payouts_count": int(payouts_paid[0]),
            "pending_payouts": money(sum(value for value in balances.values() if value > 0) + number(payouts_open[1])),
            "open_withdrawals": int(payouts_open[0]),
            "failed_payouts": int(payouts_failed or 0),
            "refunds": money(refunds[1]),
            "refunds_count": int(refunds[0]),
            "refunds_open": int(refunds_open or 0),
            "failed_transactions": int(failed or 0),
            "failed_transactions_recent": int(failed_recent or 0),
        },
        "complaints": {
            "customer": int(customer_complaints or 0),
            "customer_open": int(customer_open or 0),
            "partner": int(partner_complaints or 0),
            "partner_open": int(partner_open or 0),
        },
        "revenue": {
            "daily": series(daily, day_keys),
            "weekly": [{"period": key, **{f: money(v) if f != "payments" else v for f, v in value.items()}}
                       for key, value in weekly.items()],
            "monthly": [{"period": key, **{f: money(v) if f != "payments" else v for f, v in value.items()}}
                        for key, value in monthly.items()],
        },
        "categories": categories,
        "partner_performance": performance,
        "recent_payments": recent_payments,
        "recent_activity": recent_activity(db, 15),
    }


# =========================================================
# REPORTS (added to the Reports & Exports list)
# =========================================================

def report_transactions(db, since, until):
    headers = ["Created (UTC)", "Reference", "Booking ID", "Customer", "Service", "Channel", "Method",
               "Razorpay order", "Razorpay payment", "Service amount", "Extras", "Discount", "Trust fee",
               "GST", "Total", "Commission", "Partner share", "Refunded", "Status", "Refund status",
               "Failure", "Captured (UTC)"]
    Customer = aliased(User)
    rows = (
        db.query(PaymentTransaction, Customer.name)
        .outerjoin(Customer, Customer.id == PaymentTransaction.customer_id)
        .filter(*_when(PaymentTransaction.created_at, since, until))
        .order_by(PaymentTransaction.created_at.desc())
    )

    def lines():
        for txn, name in rows.yield_per(500):
            yield [txn.created_at, txn.transaction_ref, str(txn.booking_id), name, txn.service_title, txn.channel,
                   txn.payment_method, txn.razorpay_order_id, txn.razorpay_payment_id, money(txn.service_amount),
                   money(txn.extras_amount), money(txn.discount_amount), money(txn.trust_fee), money(txn.tax_amount),
                   money(txn.total_amount), money(txn.commission_amount), money(txn.partner_amount),
                   money(txn.amount_refunded), txn.status, txn.refund_status, txn.failure_reason, txn.captured_at]

    return headers, lines()


def report_refunds(db, since, until):
    headers = ["Raised (UTC)", "Reference", "Booking ID", "Amount", "Recovered from partner", "Method", "Status",
               "Reason", "Requested by", "Decided by", "Decision note", "Razorpay refund", "Manual reference",
               "Processed (UTC)"]
    rows = db.query(Refund).filter(*_when(Refund.created_at, since, until)).order_by(Refund.created_at.desc())

    def lines():
        for refund in rows.yield_per(500):
            yield [refund.created_at, refund.refund_ref, str(refund.booking_id), money(refund.amount),
                   money(refund.recover_from_partner), refund.method, refund.status, refund.reason,
                   refund.requested_by, refund.decided_by, refund.decision_note, refund.razorpay_refund_id,
                   refund.manual_reference, refund.processed_at]

    return headers, lines()


def report_ledger(db, since, until):
    headers = ["Posted (UTC)", "Journal", "Line", "Type", "Account", "Debit", "Credit", "Booking ID",
               "Partner ID", "Description", "By"]
    rows = (
        db.query(LedgerEntry).filter(*_when(LedgerEntry.created_at, since, until))
        .order_by(LedgerEntry.created_at, LedgerEntry.journal_ref, LedgerEntry.entry_ref)
    )

    def lines():
        for entry in rows.yield_per(1000):
            yield [entry.created_at, entry.journal_ref, entry.entry_ref, entry.entry_type, entry.account,
                   money(entry.debit), money(entry.credit), str(entry.booking_id or ""),
                   str(entry.partner_id or ""), entry.description, entry.created_by]

    return headers, lines()


def report_verification(db, since, until):
    headers = ["When (UTC)", "Booking ID", "Stage", "Action", "Outcome", "By", "Staff email", "IP address", "Detail"]
    rows = (
        db.query(VerificationAttempt).filter(*_when(VerificationAttempt.created_at, since, until))
        .order_by(VerificationAttempt.created_at.desc())
    )

    def lines():
        for row in rows.yield_per(1000):
            yield [row.created_at, str(row.booking_id), row.stage, row.action, row.outcome, row.actor_role,
                   row.actor_email, row.ip_address, row.detail]

    return headers, lines()


def report_evidence(db, since, until):
    headers = ["Uploaded (UTC)", "Evidence ID", "Booking ID", "Stage", "Category", "Type", "Size (bytes)",
               "SHA-256", "Uploaded by", "Has location", "Review status", "Reviewed by", "Review note",
               "Keep until", "Purged"]
    rows = (
        db.query(ServiceEvidence).filter(*_when(ServiceEvidence.created_at, since, until))
        .order_by(ServiceEvidence.created_at.desc())
    )

    def lines():
        for row in rows.yield_per(1000):
            yield [row.created_at, str(row.id), str(row.booking_id), row.stage, row.category, row.file_type,
                   row.size_bytes, row.sha256, row.uploader_role, row.latitude is not None, row.status,
                   row.reviewed_by, row.review_note, row.retain_until, row.purged_at]

    return headers, lines()


def report_disputes(db, since, until):
    headers = ["Raised (UTC)", "Raised by", "Complaint ID", "Booking ID", "Category", "Priority", "Status",
               "Assigned to", "Description", "Resolution", "Closed (UTC)"]
    customer = db.query(Complaint).filter(*_when(Complaint.created_at, since, until)).all()
    partner = db.query(PartnerComplaint).filter(*_when(PartnerComplaint.created_at, since, until)).all()

    def lines():
        rows = [("Customer", c) for c in customer] + [("Partner", c) for c in partner]
        rows.sort(key=lambda pair: pair[1].created_at, reverse=True)

        for who, c in rows:
            category = c.category or ("OTHER" if who == "Partner" else None)
            yield [c.created_at, who, str(c.id), str(c.booking_id), CATEGORIES.get(category, category),
                   getattr(c, "priority", None), c.status, c.assigned_to, c.description,
                   c.resolution_notes or getattr(c, "admin_note", None), c.closed_at]

    return headers, lines()


def _money_by(db, since, until, key_of, label):
    daily = daily_money(db, since or datetime(2000, 1, 1))
    if until:
        daily = {k: v for k, v in daily.items() if k < until.date().isoformat()}
    buckets = rolled(daily, key_of)
    headers = [label, "Payments", "Customer payments (₹)", "GigEzee revenue (₹)", "Refunds (₹)"]

    def lines():
        for key, value in buckets.items():
            yield [key, value["payments"], money(value["collected"]), money(value["revenue"]), money(value["refunds"])]

    return headers, lines()


def report_revenue_daily(db, since, until):
    return _money_by(db, since, until, lambda d: d.isoformat(), "Day")


def report_revenue_monthly(db, since, until):
    return _money_by(db, since, until, lambda d: d.strftime("%Y-%m"), "Month")


def report_revenue_annual(db, since, until):
    return _money_by(db, since, until, lambda d: d.strftime("%Y"), "Year")


def report_service_earnings(db, since, until):
    headers = ["Service", "Category", "Bookings", "Completed", "Paid", "Customer payments (₹)",
               "GigEzee revenue (₹)", "Partner share (₹)"]
    rows = (
        db.query(
            Service.title, Service.category, func.count(Booking.id),
            func.sum(case((Booking.status == "COMPLETED", 1), else_=0)),
            func.sum(case((BookingDetail.payment_status == "PAID", 1), else_=0)),
            func.coalesce(func.sum(case((BookingDetail.payment_status == "PAID", BookingDetail.amount_paid), else_=0)), 0),
            func.coalesce(func.sum(case((BookingDetail.payment_status == "PAID",
                                         func.coalesce(BookingDetail.trust_fee, 0) + func.coalesce(BookingDetail.commission_amount, 0)),
                                        else_=0)), 0),
            func.coalesce(func.sum(case((BookingDetail.payment_status == "PAID", BookingDetail.partner_payout), else_=0)), 0),
        )
        .join(Booking, Booking.service_id == Service.id)
        .outerjoin(BookingDetail, BookingDetail.booking_id == Booking.id)
        .filter(*_when(Booking.created_at, since, until))
        .group_by(Service.title, Service.category)
        .order_by(Service.category, Service.title)
        .all()
    )

    return headers, ([title, category, int(n), int(done or 0), int(paid or 0), money(c), money(r), money(p)]
                     for title, category, n, done, paid, c, r, p in rows)


def report_partner_performance(db, since, until):
    headers = ["Partner", "Phone", "Verified", "Jobs", "Completed", "Cancelled or declined", "Completion rate %",
               "Average rating", "Reviews", "Earnings (₹)", "Customer complaints"]
    PartnerUser = aliased(User)
    rows = (
        db.query(
            Partner.id, PartnerUser.name, PartnerUser.phone, Partner.is_verified, func.count(Booking.id),
            func.sum(case((Booking.status == "COMPLETED", 1), else_=0)),
            func.sum(case((Booking.status.in_(CANCELLED), 1), else_=0)),
            func.coalesce(func.sum(case((BookingDetail.payment_status == "PAID", BookingDetail.partner_payout), else_=0)), 0),
        )
        .join(PartnerUser, PartnerUser.id == Partner.user_id)
        .outerjoin(Booking, Booking.partner_id == Partner.id)
        .outerjoin(BookingDetail, BookingDetail.booking_id == Booking.id)
        .filter(*_when(Booking.created_at, since, until))
        .group_by(Partner.id, PartnerUser.name, PartnerUser.phone, Partner.is_verified)
        .all()
    )
    ratings = {pid: (avg, n) for pid, avg, n in db.query(
        Booking.partner_id, func.avg(Review.rating), func.count(Review.id)
    ).join(Review, Review.booking_id == Booking.id).group_by(Booking.partner_id)}
    complaints = dict(db.query(Complaint.partner_id, func.count(Complaint.id)).group_by(Complaint.partner_id).all())

    def lines():
        for pid, name, phone, verified, jobs, done, cancelled, earnings in rows:
            done, cancelled = int(done or 0), int(cancelled or 0)
            avg, n = ratings.get(pid, (None, 0))
            yield [name, phone, bool(verified), int(jobs), done, cancelled,
                   round(100 * done / max(done + cancelled, 1)), round(float(avg), 2) if avg else None,
                   int(n), money(earnings), int(complaints.get(pid, 0))]

    return headers, lines()


def report_customer_growth(db, since, until):
    headers = ["Month", "New customers", "Customers so far", "Customers who booked"]
    joined = defaultdict(int)
    booked = defaultdict(set)

    for (created,) in db.query(User.created_at).filter(User.role != "PARTNER", not_deleted()):
        if created:
            joined[created.strftime("%Y-%m")] += 1

    for user_id, created in db.query(Booking.user_id, Booking.created_at):
        if created:
            booked[created.strftime("%Y-%m")].add(user_id)

    months = sorted(set(joined) | set(booked))
    start = since.strftime("%Y-%m") if since else None
    end = until.strftime("%Y-%m") if until else None

    def lines():
        total = 0
        for month in months:
            total += joined.get(month, 0)
            if (start and month < start) or (end and month > end):
                continue
            yield [month, joined.get(month, 0), total, len(booked.get(month, ()))]

    return headers, lines()


def report_booking_rates(db, since, until):
    headers = ["Month", "Bookings", "Completed", "Cancelled or declined", "Complaints",
               "Completion rate %", "Cancellation rate %", "Complaint rate %"]
    stats = defaultdict(lambda: [0, 0, 0, 0])

    for status, created in db.query(Booking.status, Booking.created_at).filter(*_when(Booking.created_at, since, until)):
        if not created:
            continue
        row = stats[created.strftime("%Y-%m")]
        row[0] += 1
        row[1] += status == "COMPLETED"
        row[2] += status in CANCELLED

    for (created,) in db.query(Complaint.created_at).filter(*_when(Complaint.created_at, since, until)):
        if created:
            stats[created.strftime("%Y-%m")][3] += 1

    def lines():
        for month in sorted(stats):
            total, done, cancelled, complaints = stats[month]
            yield [month, total, done, cancelled, complaints,
                   round(100 * done / total, 1) if total else 0,
                   round(100 * cancelled / total, 1) if total else 0,
                   round(100 * complaints / total, 1) if total else 0]

    return headers, lines()


REPORTS.update({
    "transactions": ("Payment transactions", "Every payment attempt: captured, failed, refunded, duplicates", report_transactions),
    "refunds": ("Refunds", "Refunds raised, approved and paid, with partner recoveries", report_refunds),
    "ledger": ("Financial ledger", "Every journal line: debits and credits by account", report_ledger),
    "revenue_daily": ("Daily revenue", "Payments, GigEzee revenue and refunds per day", report_revenue_daily),
    "revenue_monthly": ("Monthly revenue", "Payments, GigEzee revenue and refunds per month", report_revenue_monthly),
    "revenue_annual": ("Annual revenue", "Payments, GigEzee revenue and refunds per year", report_revenue_annual),
    "service_earnings": ("Service-wise earnings", "Bookings, payments and earnings per service", report_service_earnings),
    "partner_performance": ("Partner performance", "Jobs, completion rate, rating, earnings and complaints per partner", report_partner_performance),
    "customer_growth": ("Customer growth", "New and active customers per month", report_customer_growth),
    "booking_rates": ("Booking rates", "Completion, cancellation and complaint rates per month", report_booking_rates),
    "verification": ("OTP verification log", "Every code issued, checked and overridden (never the codes)", report_verification),
    "evidence": ("Service evidence", "Every photo and video's metadata and review", report_evidence),
    "disputes": ("Complaints and disputes", "Customer and partner complaints with their resolution", report_disputes),
})
