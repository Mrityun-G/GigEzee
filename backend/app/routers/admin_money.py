"""
Admin dashboard: money (payments, GigEzee's share, partner payouts and
withdrawals) and the report downloads (CSV and Excel).
"""

import csv
import io
from collections import defaultdict
from datetime import datetime, timedelta
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy import case, func
from sqlalchemy.orm import Session, aliased, defer

from app import audit
from app.admin_common import (
    by_day, day_keys, iso, money, number, page_of, paginate, paging, parse_day,
    text_search, user_brief,
)
from app.authz import has_permission, require_admin, require_permission
from app.config import RAZORPAY_KEY_ID, RAZORPAY_TEST_MODE, RAZORPAYX_ACCOUNT_NUMBER
from app.database import get_db
from app.models.booking import Booking
from app.models.booking_detail import BookingDetail
from app.models.diagnosis import Diagnosis
from app.models.emergency import EmergencyRequest
from app.models.escalation import Complaint
from app.models.notification import Notification
from app.models.partner import Partner
from app.models.partner_service import PartnerService
from app.models.payout import BookingPayout, PartnerWithdrawal
from app.models.service import Service
from app.models.staff import AdminAuditLog, UserSignIn
from app.models.user import User
from app.routers.admin_core import money_totals
from app.routers.payouts import (
    CASH_COLLECTED, FAILED, WAITING_FOR_ACCOUNT, partner_share,
)
from app.sign_ins import provider_label
from app.xlsx import build_xlsx


router = APIRouter(prefix="/admin", tags=["Admin dashboard"])


# =========================================================
# FINANCE
# =========================================================

def partner_balances(db: Session) -> dict:
    """
    What each partner could withdraw right now, worked out the way the
    partner app does it (routers/payouts.withdrawable_jobs): their share
    of online jobs still held by GigEzee, minus GigEzee's share of the
    jobs they were paid for in cash.
    """
    rows = (
        db.query(Booking.partner_id, BookingDetail, BookingPayout)
        .join(Booking, Booking.id == BookingDetail.booking_id)
        .outerjoin(BookingPayout, BookingPayout.booking_id == Booking.id)
        .filter(
            BookingDetail.payment_status == "PAID",
            BookingPayout.razorpay_transfer_id.is_(None),
            BookingPayout.withdrawal_id.is_(None),
            (BookingPayout.booking_id.is_(None))
            | (BookingPayout.status.in_([WAITING_FOR_ACCOUNT, FAILED, CASH_COLLECTED])),
        )
        .all()
    )

    balances = defaultdict(float)

    for partner_id, detail, payout in rows:
        share = partner_share(detail)

        if payout and payout.status == CASH_COLLECTED:
            balances[partner_id] -= (detail.amount_paid or 0.0) - share
        else:
            balances[partner_id] += share

    return {partner_id: round(value, 2) for partner_id, value in balances.items()}


@router.get("/finance")
def finance(
    days: int = Query(30, ge=7, le=365),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    now = datetime.utcnow()
    since = (now - timedelta(days=days - 1)).replace(hour=0, minute=0, second=0, microsecond=0)
    paid = BookingDetail.payment_status == "PAID"

    methods = [
        {"method": method, "payments": int(count), "amount": money(amount)}
        for method, count, amount in (
            db.query(
                func.coalesce(BookingDetail.payment_method, "ONLINE"),
                func.count(BookingDetail.booking_id),
                func.coalesce(func.sum(BookingDetail.amount_paid), 0),
            )
            .filter(paid, BookingDetail.paid_at >= since)
            .group_by(func.coalesce(BookingDetail.payment_method, "ONLINE"))
        )
    ]

    unpaid = db.query(
        func.count(Booking.id), func.coalesce(func.sum(Booking.total_amount), 0)
    ).join(BookingDetail, BookingDetail.booking_id == Booking.id).filter(
        Booking.status == "COMPLETED", BookingDetail.payment_status != "PAID"
    ).one()

    payout_states = [
        {"status": status, "jobs": int(count), "amount": money(amount)}
        for status, count, amount in (
            db.query(
                BookingPayout.status,
                func.count(BookingPayout.booking_id),
                func.coalesce(func.sum(BookingDetail.partner_payout), 0),
            )
            .join(BookingDetail, BookingDetail.booking_id == BookingPayout.booking_id)
            .group_by(BookingPayout.status)
        )
    ]

    withdrawal_states = [
        {"status": status, "count": int(count), "amount": money(amount)}
        for status, count, amount in (
            db.query(
                PartnerWithdrawal.status,
                func.count(PartnerWithdrawal.id),
                func.coalesce(func.sum(PartnerWithdrawal.amount), 0),
            )
            .group_by(PartnerWithdrawal.status)
        )
    ]

    collected = by_day(
        db.query(func.date(BookingDetail.paid_at), func.sum(BookingDetail.amount_paid))
        .filter(paid, BookingDetail.paid_at >= since)
        .group_by(func.date(BookingDetail.paid_at)).all()
    )
    revenue = by_day(
        db.query(
            func.date(BookingDetail.paid_at),
            func.sum(func.coalesce(BookingDetail.trust_fee, 0) + func.coalesce(BookingDetail.commission_amount, 0)),
        )
        .filter(paid, BookingDetail.paid_at >= since)
        .group_by(func.date(BookingDetail.paid_at)).all()
    )
    shares = by_day(
        db.query(func.date(BookingDetail.paid_at), func.sum(BookingDetail.partner_payout))
        .filter(paid, BookingDetail.paid_at >= since)
        .group_by(func.date(BookingDetail.paid_at)).all()
    )

    series = [
        {
            "date": day,
            "collected": money(collected.get(day, 0)),
            "revenue": money(revenue.get(day, 0)),
            "partner_share": money(shares.get(day, 0)),
        }
        for day in day_keys(since, now)
    ]

    PartnerUser = aliased(User)

    top_partners = [
        {"id": partner_id, "name": name, "jobs": int(jobs), "partner_share": money(share), "collected": money(total)}
        for partner_id, name, jobs, share, total in (
            db.query(
                Partner.id, PartnerUser.name,
                func.count(BookingDetail.booking_id),
                func.coalesce(func.sum(BookingDetail.partner_payout), 0),
                func.coalesce(func.sum(BookingDetail.amount_paid), 0),
            )
            .join(Booking, Booking.id == BookingDetail.booking_id)
            .join(Partner, Partner.id == Booking.partner_id)
            .join(PartnerUser, PartnerUser.id == Partner.user_id)
            .filter(paid, BookingDetail.paid_at >= since)
            .group_by(Partner.id, PartnerUser.name)
            .order_by(func.sum(BookingDetail.partner_payout).desc())
            .limit(10)
        )
    ]

    balances = partner_balances(db)
    names = dict(
        db.query(Partner.id, User.name).join(User, User.id == Partner.user_id)
        .filter(Partner.id.in_(list(balances))).all()
    ) if balances else {}

    owed = sorted(
        ({"id": partner_id, "name": names.get(partner_id), "balance": value}
         for partner_id, value in balances.items() if abs(value) >= 0.01),
        key=lambda item: -abs(item["balance"]),
    )

    return {
        "days": days,
        "since": iso(since),
        "all_time": money_totals(db),
        "period": money_totals(db, BookingDetail.paid_at >= since),
        "methods": methods,
        "unpaid_bills": {"count": int(unpaid[0] or 0), "amount": money(unpaid[1])},
        "payouts": payout_states,
        "withdrawals": withdrawal_states,
        "balances": {
            "owed_to_partners": money(sum(value for value in balances.values() if value > 0)),
            "owed_by_partners": money(-sum(value for value in balances.values() if value < 0)),
            "partners": owed[:20],
        },
        "series": series,
        "top_partners": top_partners,
        "razorpay": {
            "configured": bool(RAZORPAY_KEY_ID),
            "mode": ("test" if RAZORPAY_TEST_MODE else "live") if RAZORPAY_KEY_ID else None,
            "razorpayx": bool(RAZORPAYX_ACCOUNT_NUMBER),
        },
        "can_manage_withdrawals": has_permission(admin, "finance"),
    }


def payment_query(db: Session):
    Customer = aliased(User)
    PartnerUser = aliased(User)

    query = (
        db.query(BookingDetail, Booking, Service, Customer, PartnerUser)
        .join(Booking, Booking.id == BookingDetail.booking_id)
        .join(Service, Service.id == Booking.service_id)
        .join(Customer, Customer.id == Booking.user_id)
        .join(Partner, Partner.id == Booking.partner_id)
        .join(PartnerUser, PartnerUser.id == Partner.user_id)
    )

    return query, Customer, PartnerUser


def payment_row(detail, booking, service, customer, partner_user) -> dict:
    tax = money(number(detail.cgst_amount) + number(detail.sgst_amount))

    return {
        "booking_id": booking.id,
        "firebase_order_id": detail.firebase_order_id,
        "service": service.title,
        "customer": user_brief(customer),
        "partner": {"id": booking.partner_id, "name": partner_user.name},
        "status": detail.payment_status,
        "booking_status": booking.status,
        "method": detail.payment_method or "ONLINE",
        "source": detail.source or "APP",
        "total_amount": money(booking.total_amount),
        "amount_paid": money(detail.amount_paid),
        "trust_fee": money(detail.trust_fee) if detail.trust_fee is not None else None,
        "commission": money(detail.commission_amount) if detail.commission_amount is not None else None,
        "partner_share": money(detail.partner_payout) if detail.partner_payout is not None else None,
        "gst": tax,
        "razorpay_order_id": detail.razorpay_order_id,
        "razorpay_payment_id": detail.razorpay_payment_id,
        "paid_at": iso(detail.paid_at),
        "completed_at": iso(detail.completed_at),
    }


@router.get("/payments")
def list_payments(
    status: Optional[Literal["PAID", "UNPAID", "ALL"]] = "PAID",
    method: Optional[Literal["ONLINE", "CASH"]] = None,
    q: Optional[str] = None,
    date_from: Optional[str] = Query(None, alias="from"),
    date_to: Optional[str] = Query(None, alias="to"),
    pages: tuple = Depends(paging),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    page, page_size = pages
    query, Customer, PartnerUser = payment_query(db)

    if status == "PAID":
        query = query.filter(BookingDetail.payment_status == "PAID")
    elif status == "UNPAID":
        query = query.filter(Booking.status == "COMPLETED", BookingDetail.payment_status != "PAID")

    if method == "CASH":
        query = query.filter(BookingDetail.payment_method == "CASH")
    elif method == "ONLINE":
        query = query.filter(
            (BookingDetail.payment_method.is_(None)) | (BookingDetail.payment_method != "CASH")
        )

    since = parse_day(date_from)
    until = parse_day(date_to, end=True)
    when = BookingDetail.paid_at if status == "PAID" else Booking.created_at

    if since:
        query = query.filter(when >= since)

    if until:
        query = query.filter(when < until)

    search = text_search(
        q, Customer.name, Customer.email, PartnerUser.name, Service.title,
        BookingDetail.razorpay_payment_id, BookingDetail.razorpay_order_id,
        BookingDetail.firebase_order_id,
    )

    if search is not None:
        query = query.filter(search)

    order = BookingDetail.paid_at.desc() if status == "PAID" else Booking.created_at.desc()
    rows, total = paginate(query.order_by(order), page, page_size)

    return page_of([payment_row(*row) for row in rows], total, page, page_size)


@router.get("/payouts")
def list_payouts(
    status: Optional[str] = None,
    q: Optional[str] = None,
    pages: tuple = Depends(paging),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """The partner's share of each paid job, and where that money is."""
    page, page_size = pages
    PartnerUser = aliased(User)

    query = (
        db.query(BookingPayout, BookingDetail, Booking, Service, PartnerUser, PartnerWithdrawal)
        .join(BookingDetail, BookingDetail.booking_id == BookingPayout.booking_id)
        .join(Booking, Booking.id == BookingPayout.booking_id)
        .join(Service, Service.id == Booking.service_id)
        .join(Partner, Partner.id == Booking.partner_id)
        .join(PartnerUser, PartnerUser.id == Partner.user_id)
        .outerjoin(PartnerWithdrawal, PartnerWithdrawal.id == BookingPayout.withdrawal_id)
    )

    if status:
        query = query.filter(BookingPayout.status == status)

    search = text_search(q, PartnerUser.name, Service.title, BookingPayout.utr,
                         BookingPayout.razorpay_transfer_id)

    if search is not None:
        query = query.filter(search)

    rows, total = paginate(query.order_by(BookingDetail.paid_at.desc()), page, page_size)

    return page_of(
        [
            {
                "booking_id": booking.id,
                "service": service.title,
                "partner": {"id": booking.partner_id, "name": partner_user.name},
                "status": payout.status,
                "partner_share": money(partner_share(detail)),
                "method": detail.payment_method or "ONLINE",
                "paid_at": iso(detail.paid_at),
                "razorpay_transfer_id": payout.razorpay_transfer_id,
                "utr": payout.utr,
                "error": payout.error,
                "sent_at": iso(payout.sent_at),
                "settled_at": iso(payout.settled_at),
                "withdrawal": {
                    "id": withdrawal.id, "status": withdrawal.status,
                    "amount": money(withdrawal.amount), "utr": withdrawal.utr,
                } if withdrawal else None,
            }
            for payout, detail, booking, service, partner_user, withdrawal in rows
        ],
        total, page, page_size,
    )


# =========================================================
# REPORTS
# Every report can be downloaded as CSV (opens in any spreadsheet) or as
# a real Excel workbook. The printable PDF summary is made by the
# dashboard itself (the browser's "Save as PDF").
# =========================================================

MAX_REPORT_ROWS = 50000


def _when(column, since, until):
    filters = []

    if since:
        filters.append(column >= since)

    if until:
        filters.append(column < until)

    return filters


def report_bookings(db, since, until):
    Customer = aliased(User)
    PartnerUser = aliased(User)

    rows = (
        db.query(Booking, BookingDetail, Service, Customer, PartnerUser)
        .outerjoin(BookingDetail, BookingDetail.booking_id == Booking.id)
        .join(Service, Service.id == Booking.service_id)
        .join(Customer, Customer.id == Booking.user_id)
        .join(Partner, Partner.id == Booking.partner_id)
        .join(PartnerUser, PartnerUser.id == Partner.user_id)
        .filter(*_when(Booking.created_at, since, until))
        .order_by(Booking.created_at.desc())
        .limit(MAX_REPORT_ROWS)
    )

    headers = [
        "Booking ID", "Created (UTC)", "Booked for (UTC)", "Status", "Service",
        "Customer", "Customer email", "Customer phone", "Partner", "Partner phone",
        "Address", "Source", "Total (₹)", "Extra parts (₹)", "Payment status",
        "Payment method", "Paid (₹)", "Paid at (UTC)", "Razorpay payment ID",
    ]

    def lines():
        for booking, detail, service, customer, partner_user in rows:
            yield [
                str(booking.id), booking.created_at, booking.booking_time, booking.status,
                service.title, customer.name, customer.email, customer.phone,
                partner_user.name, partner_user.phone, booking.address,
                (detail.source if detail else None) or "APP",
                money(booking.total_amount), money(detail.extra_amount) if detail else 0.0,
                detail.payment_status if detail else "PENDING",
                (detail.payment_method if detail else None) or "ONLINE",
                money(detail.amount_paid) if detail else 0.0,
                detail.paid_at if detail else None,
                detail.razorpay_payment_id if detail else None,
            ]

    return headers, lines()


def report_payments(db, since, until):
    query, _, _ = payment_query(db)
    rows = (
        query.filter(BookingDetail.payment_status == "PAID", *_when(BookingDetail.paid_at, since, until))
        .order_by(BookingDetail.paid_at.desc())
        .limit(MAX_REPORT_ROWS)
    )

    headers = [
        "Paid at (UTC)", "Booking ID", "Service", "Customer", "Customer email", "Partner",
        "Method", "Amount paid (₹)", "Trust fee (₹)", "Commission (₹)", "GigEzee share (₹)",
        "Partner share (₹)", "CGST (₹)", "SGST (₹)", "GSTIN", "Razorpay order ID",
        "Razorpay payment ID",
    ]

    def lines():
        for detail, booking, service, customer, partner_user in rows:
            yield [
                detail.paid_at, str(booking.id), service.title, customer.name, customer.email,
                partner_user.name, detail.payment_method or "ONLINE", money(detail.amount_paid),
                money(detail.trust_fee), money(detail.commission_amount),
                money(number(detail.trust_fee) + number(detail.commission_amount)),
                money(partner_share(detail)), money(detail.cgst_amount), money(detail.sgst_amount),
                detail.gstin, detail.razorpay_order_id, detail.razorpay_payment_id,
            ]

    return headers, lines()


def report_payouts(db, since, until):
    PartnerUser = aliased(User)
    rows = (
        db.query(BookingPayout, BookingDetail, Booking, PartnerUser)
        .join(BookingDetail, BookingDetail.booking_id == BookingPayout.booking_id)
        .join(Booking, Booking.id == BookingPayout.booking_id)
        .join(Partner, Partner.id == Booking.partner_id)
        .join(PartnerUser, PartnerUser.id == Partner.user_id)
        .filter(*_when(BookingDetail.paid_at, since, until))
        .order_by(BookingDetail.paid_at.desc())
        .limit(MAX_REPORT_ROWS)
    )

    headers = [
        "Booking ID", "Partner", "Paid at (UTC)", "Method", "Partner share (₹)", "Payout status",
        "Razorpay transfer ID", "UTR", "Sent at (UTC)", "Settled at (UTC)", "Withdrawal ID", "Error",
    ]

    def lines():
        for payout, detail, booking, partner_user in rows:
            yield [
                str(booking.id), partner_user.name, detail.paid_at, detail.payment_method or "ONLINE",
                money(partner_share(detail)), payout.status, payout.razorpay_transfer_id,
                payout.utr, payout.sent_at, payout.settled_at,
                str(payout.withdrawal_id) if payout.withdrawal_id else None, payout.error,
            ]

    return headers, lines()


def report_withdrawals(db, since, until):
    PartnerUser = aliased(User)
    rows = (
        db.query(PartnerWithdrawal, PartnerUser)
        .join(Partner, Partner.id == PartnerWithdrawal.partner_id)
        .join(PartnerUser, PartnerUser.id == Partner.user_id)
        .filter(*_when(PartnerWithdrawal.requested_at, since, until))
        .order_by(PartnerWithdrawal.requested_at.desc())
        .limit(MAX_REPORT_ROWS)
    )

    # Never the full account number: reports get forwarded
    headers = [
        "Requested at (UTC)", "Withdrawal ID", "Partner", "Partner phone", "Amount (₹)", "Method",
        "UPI ID", "Account ends", "IFSC", "Status", "UTR", "Decided at (UTC)", "Reason",
    ]

    def lines():
        for row, partner_user in rows:
            yield [
                row.requested_at, str(row.id), partner_user.name, partner_user.phone,
                money(row.amount), row.method, row.upi_id, row.account_last4, row.ifsc,
                row.status, row.utr, row.decided_at, row.rejection_reason,
            ]

    return headers, lines()


def report_users(db, since, until):
    rows = (
        db.query(User)
        .filter(~User.firebase_uid.startswith("deleted:"), *_when(User.created_at, since, until))
        .order_by(User.created_at.desc())
        .limit(MAX_REPORT_ROWS)
        .all()
    )

    ids = [user.id for user in rows]
    stats = {}

    for start in range(0, len(ids), 1000):
        for user_id, count, spent in (
            db.query(
                Booking.user_id, func.count(Booking.id),
                func.coalesce(func.sum(case(
                    (BookingDetail.payment_status == "PAID", BookingDetail.amount_paid), else_=0
                )), 0),
            )
            .outerjoin(BookingDetail, BookingDetail.booking_id == Booking.id)
            .filter(Booking.user_id.in_(ids[start:start + 1000]))
            .group_by(Booking.user_id)
        ):
            stats[user_id] = (count, spent)

    headers = [
        "Joined (UTC)", "User ID", "Name", "Email", "Phone", "Role", "Sign-in method",
        "Email verified", "Last sign-in (UTC)", "Language", "Notifications on",
        "Bookings", "Spent (₹)",
    ]

    def lines():
        for user in rows:
            count, spent = stats.get(user.id, (0, 0))
            provider = "ivr" if (user.firebase_uid or "").startswith("phone:") else user.sign_in_provider

            yield [
                user.created_at, str(user.id), user.name, user.email, user.phone, user.role,
                provider_label(provider), bool(user.email_verified), user.last_sign_in_at,
                user.language, bool(user.notifications_enabled), int(count or 0), money(spent),
            ]

    return headers, lines()


def report_partners(db, since, until):
    rows = (
        db.query(Partner, User)
        .join(User, User.id == Partner.user_id)
        .filter(*_when(User.created_at, since, until))
        .order_by(User.created_at.desc())
        .limit(MAX_REPORT_ROWS)
        .all()
    )

    skills = defaultdict(list)

    for partner_id, title in (
        db.query(PartnerService.partner_id, Service.title)
        .join(Service, Service.id == PartnerService.service_id)
        .filter(PartnerService.is_active.is_(True))
    ):
        skills[partner_id].append(title)

    jobs = {
        partner_id: (count, earned)
        for partner_id, count, earned in (
            db.query(
                Booking.partner_id, func.count(Booking.id),
                func.coalesce(func.sum(case(
                    (BookingDetail.payment_status == "PAID", BookingDetail.partner_payout), else_=0
                )), 0),
            )
            .outerjoin(BookingDetail, BookingDetail.booking_id == Booking.id)
            .group_by(Booking.partner_id)
        )
    }

    headers = [
        "Joined (UTC)", "Partner ID", "Name", "Email", "Phone", "Verified", "ID check",
        "Police check", "Deactivated", "Suspended until (UTC)", "Rating", "Reviews",
        "Completion rate (%)", "Reliability", "Jobs", "Earned (₹)", "Services", "Radius (km)",
    ]

    def lines():
        for partner, user in rows:
            count, earned = jobs.get(partner.id, (0, 0))

            yield [
                user.created_at, str(partner.id), user.name, user.email, user.phone,
                bool(partner.is_verified), partner.id_check_status, partner.police_verification_status,
                partner.deactivated_at is not None, partner.suspended_until,
                round(number(partner.rating), 2), int(partner.reviews_count or 0),
                number(partner.completion_rate), number(partner.reliability_score),
                int(count or 0), money(earned), ", ".join(sorted(skills.get(partner.id, []))),
                partner.service_radius_km,
            ]

    return headers, lines()


def report_complaints(db, since, until):
    Customer = aliased(User)
    PartnerUser = aliased(User)
    rows = (
        db.query(Complaint, Service.title, Customer.name, PartnerUser.name)
        .join(Booking, Booking.id == Complaint.booking_id)
        .join(Service, Service.id == Booking.service_id)
        .join(Customer, Customer.id == Complaint.customer_id)
        .join(Partner, Partner.id == Complaint.partner_id)
        .join(PartnerUser, PartnerUser.id == Partner.user_id)
        .filter(*_when(Complaint.created_at, since, until))
        .order_by(Complaint.created_at.desc())
        .limit(MAX_REPORT_ROWS)
    )

    headers = [
        "Raised (UTC)", "Complaint ID", "Booking ID", "Service", "Customer", "Partner", "Reason",
        "Status", "Description", "Partner's reply", "GigEzee note", "Reply due (UTC)",
        "Closed (UTC)",
    ]

    def lines():
        for complaint, title, customer, partner in rows:
            yield [
                complaint.created_at, str(complaint.id), str(complaint.booking_id), title,
                customer, partner, complaint.reason, complaint.status, complaint.description,
                complaint.partner_response, complaint.admin_note, complaint.respond_by,
                complaint.closed_at,
            ]

    return headers, lines()


def report_emergencies(db, since, until):
    Customer = aliased(User)
    PartnerUser = aliased(User)
    rows = (
        db.query(EmergencyRequest, Customer, PartnerUser)
        .outerjoin(Customer, Customer.id == EmergencyRequest.user_id)
        .outerjoin(Partner, Partner.id == EmergencyRequest.assigned_partner_id)
        .outerjoin(PartnerUser, PartnerUser.id == Partner.user_id)
        .filter(*_when(EmergencyRequest.created_at, since, until))
        .order_by(EmergencyRequest.created_at.desc())
        .limit(MAX_REPORT_ROWS)
    )

    headers = [
        "Raised (UTC)", "Request ID", "Service", "Priority", "Status", "Customer",
        "Customer phone", "Address", "Description", "Assigned partner",
    ]

    def lines():
        for row, customer, partner in rows:
            yield [
                row.created_at, str(row.id), row.service_type, row.priority, row.status,
                customer.name if customer else None, customer.phone if customer else None,
                row.address, row.description, partner.name if partner else None,
            ]

    return headers, lines()


def report_notifications(db, since, until):
    rows = (
        db.query(Notification, User)
        .join(User, User.id == Notification.user_id)
        .filter(*_when(Notification.created_at, since, until))
        .order_by(Notification.created_at.desc())
        .limit(MAX_REPORT_ROWS)
    )

    headers = ["Sent (UTC)", "User", "Email", "App", "Title", "Text", "Read"]

    def lines():
        for row, user in rows:
            yield [row.created_at, user.name, user.email, row.target, row.title,
                   row.description, not row.unread]

    return headers, lines()


def report_diagnoses(db, since, until):
    rows = (
        db.query(Diagnosis)
        .options(defer(Diagnosis.photo))
        .filter(*_when(Diagnosis.created_at, since, until))
        .order_by(Diagnosis.created_at.desc())
        .limit(MAX_REPORT_ROWS)
        .all()
    )

    emails = dict(
        db.query(User.firebase_uid, User.email)
        .filter(User.firebase_uid.in_({row.created_by for row in rows}))
        .all()
    ) if rows else {}

    headers = [
        "Created (UTC)", "Diagnosis ID", "Member email", "Service suggested", "Urgency",
        "Safety warning", "Language", "Booked (order ID)", "Member's note", "Canned test answer",
    ]

    def lines():
        for row in rows:
            summary = str((row.result or {}).get("summary_for_partner") or "")

            yield [
                row.created_at, str(row.id), emails.get(row.created_by), row.service_title,
                row.urgency, bool(row.has_safety_warning), row.language, row.firebase_order_id,
                row.member_note, "[DEV FAKE]" in summary,
            ]

    return headers, lines()


def report_sign_ins(db, since, until):
    rows = (
        db.query(UserSignIn, User)
        .join(User, User.id == UserSignIn.user_id)
        .filter(*_when(UserSignIn.created_at, since, until))
        .order_by(UserSignIn.created_at.desc())
        .limit(MAX_REPORT_ROWS)
    )

    headers = ["Signed in (UTC)", "Name", "Email", "Method", "App", "Email verified", "Device"]

    def lines():
        for row, user in rows:
            yield [row.created_at, user.name, user.email, provider_label(row.provider),
                   row.portal, row.email_verified, row.user_agent]

    return headers, lines()


def report_audit(db, since, until):
    rows = (
        db.query(AdminAuditLog)
        .filter(*_when(AdminAuditLog.created_at, since, until))
        .order_by(AdminAuditLog.created_at.desc())
        .limit(MAX_REPORT_ROWS)
    )

    headers = ["When (UTC)", "Staff", "Role", "Action", "Target", "Target ID", "Summary", "IP address"]

    def lines():
        for row in rows:
            yield [row.created_at, row.staff_email, row.staff_role, row.action,
                   row.target_type, row.target_id, row.summary, row.ip_address]

    return headers, lines()


REPORTS = {
    "bookings": ("Bookings", "Every booking with customer, partner, status and bill", report_bookings),
    "payments": ("Payments", "Paid bills with GigEzee's share, the partner's share and GST", report_payments),
    "payouts": ("Partner payouts", "Each paid job's partner share and where it is", report_payouts),
    "withdrawals": ("Withdrawals", "Partners' withdrawal requests and how they were paid", report_withdrawals),
    "users": ("Users", "Every account with sign-in method, bookings and spend", report_users),
    "partners": ("Partners", "Partners with verification, ratings, jobs and earnings", report_partners),
    "complaints": ("Complaints", "Customer complaints, replies and decisions", report_complaints),
    "emergencies": ("Emergencies", "Emergency requests and who was sent", report_emergencies),
    "notifications": ("Notifications", "In-app notifications and whether they were read", report_notifications),
    "diagnoses": ("AI diagnoses", "Photos GigEzee AI read and what it suggested", report_diagnoses),
    "sign_ins": ("Sign-ins", "Who signed in, how and on which app", report_sign_ins),
    "audit": ("Staff audit trail", "Everything staff changed or opened", report_audit),
}


@router.get("/reports")
def list_reports(admin: User = Depends(require_admin)):
    return {
        "items": [
            {"kind": kind, "title": title, "description": description,
             "allowed": has_permission(admin, "export")
             and (kind != "audit" or has_permission(admin, "audit"))}
            for kind, (title, description, _) in REPORTS.items()
        ],
        "max_rows": MAX_REPORT_ROWS,
    }


# A cell starting with one of these runs as a formula when a CSV is opened
# in Excel; the apostrophe makes it plain text instead
FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


def csv_safe(value):
    if value is None:
        return ""

    if isinstance(value, bool):
        return "Yes" if value else "No"

    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d %H:%M:%S")

    if isinstance(value, str) and value.startswith(FORMULA_START):
        return "'" + value

    return value


@router.get("/reports/{kind}")
def download_report(
    kind: str,
    format: Literal["csv", "xlsx"] = "csv",
    date_from: Optional[str] = Query(None, alias="from"),
    date_to: Optional[str] = Query(None, alias="to"),
    admin: User = Depends(require_permission("export")),
    db: Session = Depends(get_db),
):
    if kind not in REPORTS:
        raise HTTPException(status_code=404, detail="Unknown report")

    if kind == "audit" and not has_permission(admin, "audit"):
        raise HTTPException(status_code=403, detail="Your role can't see the staff audit trail.")

    title, _, build = REPORTS[kind]
    since = parse_day(date_from)
    until = parse_day(date_to, end=True)

    headers, lines = build(db, since, until)
    rows = list(lines)

    stamp = datetime.utcnow().strftime("%Y%m%d-%H%M")
    filename = f"gigezee-{kind}-{stamp}.{format}"

    audit.record(
        db, admin, "report.export", "report", kind,
        f"Downloaded the {title.lower()} report ({len(rows)} rows, {format.upper()})",
        {"format": format, "from": date_from, "to": date_to, "rows": len(rows)},
    )
    db.commit()

    if format == "xlsx":
        content = build_xlsx(headers, rows, sheet_name=title)
        media_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    else:
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow(headers)

        for row in rows:
            writer.writerow([csv_safe(value) for value in row])

        # The byte-order mark tells Excel the file is UTF-8 (₹, Tamil names)
        content = ("﻿" + buffer.getvalue()).encode("utf-8")
        media_type = "text/csv; charset=utf-8"

    return Response(
        content=content,
        media_type=media_type,
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "X-Report-Rows": str(len(rows)),
            "Access-Control-Expose-Headers": "Content-Disposition, X-Report-Rows",
        },
    )
