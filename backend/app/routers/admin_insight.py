"""
Admin dashboard: support tickets (complaints), GigEzee AI, marketing and
the database explorer.
"""

import re
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import (
    LargeBinary, MetaData, String, Table, Text, case, cast, func, inspect,
    literal, or_, select, union_all,
)
from sqlalchemy.orm import Session, aliased, defer

from app import audit
from app.admin_common import (
    by_day, day_keys, iso, money, number, page_of, paginate, paging, text_search,
    user_brief,
)
from app.ai_diagnosis import MODEL
from app.authz import require_admin, require_permission
from app.config import (
    ANTHROPIC_API_KEY, COHERE_API_KEY, FAKE_AI, active_ai_model, active_ai_provider,
)
from app.database import Base, get_db
from app.models.booking import Booking
from app.models.booking_detail import BookingDetail, BookingRecipient
from app.models.diagnosis import Diagnosis
from app.models.escalation import Complaint
from app.models.partner import Partner
from app.models.service import Service
from app.models.user import User
from app.routers.escalations import reason_label


router = APIRouter(prefix="/admin", tags=["Admin dashboard"])


# =========================================================
# SUPPORT CENTER
# Customers raise a complaint about a job; that is GigEzee's support
# ticket. The partner has COMPLAINT_RESPONSE_HOURS to reply, then the
# customer accepts the reply or sends it to staff.
# =========================================================

OPEN_STATUSES = ("OPEN", "RESPONDED", "NEEDS_REVIEW")


@router.get("/complaints")
def list_complaints(
    status: Optional[str] = None,
    q: Optional[str] = None,
    overdue: Optional[bool] = None,
    pages: tuple = Depends(paging),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    page, page_size = pages
    now = datetime.utcnow()
    Customer = aliased(User)
    PartnerUser = aliased(User)

    query = (
        db.query(Complaint, Service.title, Customer, PartnerUser, Booking)
        .join(Booking, Booking.id == Complaint.booking_id)
        .join(Service, Service.id == Booking.service_id)
        .join(Customer, Customer.id == Complaint.customer_id)
        .join(Partner, Partner.id == Complaint.partner_id)
        .join(PartnerUser, PartnerUser.id == Partner.user_id)
    )

    if status == "open":
        query = query.filter(Complaint.status.in_(OPEN_STATUSES))
    elif status == "closed":
        query = query.filter(Complaint.status.notin_(OPEN_STATUSES))
    elif status:
        query = query.filter(Complaint.status == status)

    if overdue:
        query = query.filter(Complaint.status == "OPEN", Complaint.respond_by < now)

    search = text_search(
        q, Customer.name, Customer.email, PartnerUser.name, Service.title,
        Complaint.description, Complaint.partner_response,
    )

    if search is not None:
        query = query.filter(search)

    # Waiting for GigEzee first, then anything still open, newest first
    priority = case(
        (Complaint.status == "NEEDS_REVIEW", 0),
        (Complaint.status.in_(("OPEN", "RESPONDED")), 1),
        else_=2,
    )

    rows, total = paginate(query.order_by(priority, Complaint.created_at.desc()), page, page_size)

    counts = dict(
        db.query(Complaint.status, func.count(Complaint.id)).group_by(Complaint.status).all()
    )
    overdue_count = db.query(func.count(Complaint.id)).filter(
        Complaint.status == "OPEN", Complaint.respond_by < now
    ).scalar() or 0

    items = []

    for complaint, title, customer, partner_user, booking in rows:
        hours_left = None

        if complaint.status == "OPEN" and complaint.respond_by:
            hours_left = round((complaint.respond_by - now).total_seconds() / 3600, 1)

        items.append({
            "id": complaint.id,
            "booking_id": complaint.booking_id,
            "service": title,
            "booking_time": iso(booking.booking_time),
            "customer": user_brief(customer),
            "partner": {"id": complaint.partner_id, "name": partner_user.name,
                        "phone": partner_user.phone},
            "reason": complaint.reason,
            "reason_label": reason_label(complaint.reason),
            "description": complaint.description,
            "status": complaint.status,
            "partner_response": complaint.partner_response,
            "admin_note": complaint.admin_note,
            "created_at": iso(complaint.created_at),
            "respond_by": iso(complaint.respond_by),
            "responded_at": iso(complaint.responded_at),
            "closed_at": iso(complaint.closed_at),
            "hours_left": hours_left,
            "overdue": hours_left is not None and hours_left < 0,
        })

    return page_of(
        items, total, page, page_size,
        counts={"statuses": counts, "overdue": overdue_count,
                "open": sum(counts.get(status, 0) for status in OPEN_STATUSES)},
    )


# =========================================================
# AI MANAGEMENT
# =========================================================

def is_fake(result) -> bool:
    return "[DEV FAKE]" in str((result or {}).get("summary_for_partner") or "")


@router.get("/ai")
def ai_diagnoses(
    service: Optional[str] = None,
    urgency: Optional[Literal["routine", "soon", "urgent"]] = None,
    booked: Optional[bool] = None,
    safety: Optional[bool] = None,
    q: Optional[str] = None,
    pages: tuple = Depends(paging),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    page, page_size = pages
    # The photo stays in the database: the dashboard loads it by its link
    query = db.query(Diagnosis).options(defer(Diagnosis.photo))

    if service == "none":
        query = query.filter(Diagnosis.service_title.is_(None))
    elif service:
        query = query.filter(Diagnosis.service_title == service)

    if urgency:
        query = query.filter(Diagnosis.urgency == urgency)

    if booked is True:
        query = query.filter(Diagnosis.firebase_order_id.isnot(None))
    elif booked is False:
        query = query.filter(Diagnosis.firebase_order_id.is_(None))

    if safety is not None:
        query = query.filter(Diagnosis.has_safety_warning.is_(safety))

    search = text_search(q, Diagnosis.member_note, Diagnosis.service_title)

    if search is not None:
        query = query.filter(search)

    rows, total = paginate(query.order_by(Diagnosis.created_at.desc()), page, page_size)

    members = {
        user.firebase_uid: user
        for user in db.query(User).filter(User.firebase_uid.in_({row.created_by for row in rows}))
    } if rows else {}

    order_ids = {row.firebase_order_id for row in rows if row.firebase_order_id}
    bookings = {
        detail.firebase_order_id: (booking.id, booking.status)
        for detail, booking in (
            db.query(BookingDetail, Booking)
            .join(Booking, Booking.id == BookingDetail.booking_id)
            .filter(BookingDetail.firebase_order_id.in_(order_ids))
        )
    } if order_ids else {}

    items = []

    for row in rows:
        result = row.result or {}
        booking = bookings.get(row.firebase_order_id)

        items.append({
            "id": row.id,
            "created_at": iso(row.created_at),
            "member": user_brief(members.get(row.created_by)),
            "member_note": row.member_note,
            "language": row.language,
            "service_title": row.service_title,
            "urgency": row.urgency,
            "confidence": result.get("confidence"),
            "appliance": result.get("appliance"),
            "summary_for_partner": result.get("summary_for_partner"),
            "has_safety_warning": bool(row.has_safety_warning),
            "photo_path": f"/diagnosis/{row.id}/photo",
            "photo_size_bytes": row.photo_size_bytes,
            "booked": bool(row.firebase_order_id),
            "booking": {"id": booking[0], "status": booking[1]} if booking else None,
            "fake": is_fake(result),
        })

    totals = db.query(
        func.count(Diagnosis.id),
        func.sum(case((Diagnosis.firebase_order_id.isnot(None), 1), else_=0)),
        func.sum(case((Diagnosis.has_safety_warning.is_(True), 1), else_=0)),
        func.sum(case((Diagnosis.service_title.is_(None), 1), else_=0)),
    ).one()

    total_count = int(totals[0] or 0)
    booked_count = int(totals[1] or 0)

    def grouped(column):
        return [
            {"value": value, "count": int(count)}
            for value, count in (
                db.query(func.coalesce(column, "none"), func.count(Diagnosis.id))
                .group_by(func.coalesce(column, "none"))
                .order_by(func.count(Diagnosis.id).desc())
                .limit(12)
            )
        ]

    since = (datetime.utcnow() - timedelta(days=29)).replace(hour=0, minute=0, second=0, microsecond=0)
    daily = by_day(
        db.query(func.date(Diagnosis.created_at), func.count(Diagnosis.id))
        .filter(Diagnosis.created_at >= since)
        .group_by(func.date(Diagnosis.created_at)).all()
    )
    booked_daily = by_day(
        db.query(func.date(Diagnosis.created_at), func.count(Diagnosis.id))
        .filter(Diagnosis.created_at >= since, Diagnosis.firebase_order_id.isnot(None))
        .group_by(func.date(Diagnosis.created_at)).all()
    )

    # Answers marked [DEV FAKE] came from the canned stand-in, not Claude
    fake_count = sum(
        1 for (result,) in db.query(Diagnosis.result).order_by(Diagnosis.created_at.desc()).limit(2000)
        if is_fake(result)
    )

    return page_of(
        items, total, page, page_size,
        stats={
            "total": total_count,
            "booked": booked_count,
            "conversion_rate": round(100 * booked_count / total_count, 1) if total_count else None,
            "safety_warnings": int(totals[2] or 0),
            "no_service_matched": int(totals[3] or 0),
            "fake_answers": fake_count,
            "by_service": grouped(Diagnosis.service_title),
            "by_urgency": grouped(Diagnosis.urgency),
            "by_language": grouped(Diagnosis.language),
            "per_day": [
                {"date": day, "diagnoses": int(daily.get(day, 0)), "booked": int(booked_daily.get(day, 0))}
                for day in day_keys(since, datetime.utcnow())
            ],
        },
        model={
            "name": active_ai_model() or MODEL,
            "provider": active_ai_provider(),
            "api_key_set": bool(COHERE_API_KEY or ANTHROPIC_API_KEY),
            "fake_mode": bool(FAKE_AI),
            "status": (
                "live" if (COHERE_API_KEY or ANTHROPIC_API_KEY)
                else ("canned answers" if FAKE_AI else "off")
            ),
        },
    )


@router.get("/ai/{diagnosis_id}")
def ai_diagnosis_detail(
    diagnosis_id: UUID,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    row = db.query(Diagnosis).options(defer(Diagnosis.photo)).filter(Diagnosis.id == diagnosis_id).first()

    if row is None:
        raise HTTPException(status_code=404, detail="Diagnosis not found")

    member = db.query(User).filter(User.firebase_uid == row.created_by).first()
    booking = None

    if row.firebase_order_id:
        found = (
            db.query(Booking)
            .join(BookingDetail, BookingDetail.booking_id == Booking.id)
            .filter(BookingDetail.firebase_order_id == row.firebase_order_id)
            .first()
        )

        if found:
            booking = {"id": found.id, "status": found.status}

    return {
        "id": row.id,
        "created_at": iso(row.created_at),
        "member": user_brief(member),
        "member_note": row.member_note,
        "language": row.language,
        "photo_path": f"/diagnosis/{row.id}/photo",
        "photo_type": row.photo_type,
        "photo_size_bytes": row.photo_size_bytes,
        "result": row.result,
        "fake": is_fake(row.result),
        "firebase_order_id": row.firebase_order_id,
        "booking": booking,
    }


# =========================================================
# MARKETING & REWARDS
# GigEzee has no coupons, referral codes or rewards yet (nothing in the
# database or the app). This section shows what the existing data says
# about growth and loyalty, and says plainly what isn't built.
# =========================================================

@router.get("/marketing")
def marketing(
    days: int = Query(90, ge=7, le=730),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    now = datetime.utcnow()
    since = (now - timedelta(days=days - 1)).replace(hour=0, minute=0, second=0, microsecond=0)
    real = ~User.firebase_uid.startswith("deleted:")
    customer = User.role != "PARTNER"

    customers = db.query(func.count(User.id)).filter(real, customer).scalar() or 0

    booked_customers = db.query(func.count(func.distinct(Booking.user_id))).scalar() or 0

    completed = (
        db.query(Booking.user_id, func.count(Booking.id).label("jobs"))
        .filter(Booking.status == "COMPLETED")
        .group_by(Booking.user_id)
        .subquery()
    )

    loyalty = db.query(
        func.sum(case((completed.c.jobs == 1, 1), else_=0)),
        func.sum(case((completed.c.jobs >= 2, 1), else_=0)),
        func.sum(case((completed.c.jobs >= 5, 1), else_=0)),
    ).one()

    one_time = int(loyalty[0] or 0)
    repeat = int(loyalty[1] or 0)

    signups = by_day(
        db.query(func.date(User.created_at), func.count(User.id))
        .filter(real, customer, User.created_at >= since)
        .group_by(func.date(User.created_at)).all()
    )
    partner_signups = by_day(
        db.query(func.date(User.created_at), func.count(User.id))
        .filter(real, User.role == "PARTNER", User.created_at >= since)
        .group_by(func.date(User.created_at)).all()
    )

    # Weekly buckets read better than daily ones over a quarter
    weeks = defaultdict(lambda: {"customers": 0, "partners": 0})

    for day in day_keys(since, now):
        week_start = (datetime.strptime(day, "%Y-%m-%d") - timedelta(
            days=datetime.strptime(day, "%Y-%m-%d").weekday()
        )).date().isoformat()
        weeks[week_start]["customers"] += int(signups.get(day, 0))
        weeks[week_start]["partners"] += int(partner_signups.get(day, 0))

    Customer = aliased(User)

    top_customers = [
        {"id": user_id, "name": name, "email": email, "bookings": int(count),
         "spent": money(spent), "last_booking_at": iso(last)}
        for user_id, name, email, count, spent, last in (
            db.query(
                Customer.id, Customer.name, Customer.email,
                func.count(Booking.id),
                func.coalesce(func.sum(case(
                    (BookingDetail.payment_status == "PAID", BookingDetail.amount_paid), else_=0
                )), 0),
                func.max(Booking.created_at),
            )
            .join(Booking, Booking.user_id == Customer.id)
            .outerjoin(BookingDetail, BookingDetail.booking_id == Booking.id)
            .group_by(Customer.id, Customer.name, Customer.email)
            .order_by(func.coalesce(func.sum(case(
                (BookingDetail.payment_status == "PAID", BookingDetail.amount_paid), else_=0
            )), 0).desc())
            .limit(10)
        )
    ]

    sources = [
        {"source": source, "bookings": int(count)}
        for source, count in (
            db.query(func.coalesce(BookingDetail.source, "APP"), func.count(BookingDetail.booking_id))
            .group_by(func.coalesce(BookingDetail.source, "APP"))
        )
    ]

    booked_for = [
        {"relation": relation, "bookings": int(count)}
        for relation, count in (
            db.query(BookingRecipient.relation, func.count(BookingRecipient.booking_id))
            .group_by(BookingRecipient.relation)
            .order_by(func.count(BookingRecipient.booking_id).desc())
        )
    ]

    languages = [
        {"language": language, "users": int(count)}
        for language, count in (
            db.query(func.coalesce(User.language, "en"), func.count(User.id))
            .filter(real).group_by(func.coalesce(User.language, "en"))
        )
    ]

    notifications_off = db.query(func.count(User.id)).filter(
        real, User.notifications_enabled.is_(False)
    ).scalar() or 0

    return {
        "days": days,
        "customers": customers,
        "booked_customers": int(booked_customers),
        "never_booked": max(customers - int(booked_customers), 0),
        "one_time_customers": one_time,
        "repeat_customers": repeat,
        "loyal_customers": int(loyalty[2] or 0),
        "repeat_rate": round(100 * repeat / (one_time + repeat), 1) if (one_time + repeat) else None,
        "signups_by_week": [
            {"week": week, **counts} for week, counts in sorted(weeks.items())
        ],
        "top_customers": top_customers,
        "sources": sources,
        "booked_for": booked_for,
        "languages": languages,
        "notifications_off": int(notifications_off),
        "programs": [
            {
                "key": "coupons", "title": "Coupons & discount codes", "built": False,
                "note": "There's no coupon table and the bill has no discount line, so a code can't be applied at payment yet.",
            },
            {
                "key": "referrals", "title": "Referrals",
                "built": False,
                "note": "The README promises customer-to-customer and partner-to-partner referrals, but no referral code, link or reward exists in the app or database.",
            },
            {
                "key": "rewards", "title": "Rewards & loyalty points", "built": False,
                "note": "Nothing earns or spends points. Repeat customers are counted above from their bookings.",
            },
        ],
    }


# =========================================================
# DATABASE EXPLORER (read-only)
# Every table in the database, its columns and rows. File contents are
# never sent (only their size), and the codes that open a job or the
# full bank numbers are masked.
# =========================================================

TABLE_NOTES = {
    "users": "Every account: customers, partners and phone-call customers",
    "partners": "Partner profiles: verification, location, radius, status",
    "services": "The service catalogue shown on Home",
    "partner_services": "Which services each partner offers, at what price",
    "bookings": "Every booking request and job",
    "job_requests": "Jobs customers asked nearby partners for, and how each ended",
    "job_offers": "Which partners each job was sent to, and what they answered",
    "booking_details": "Firebase order link, bill, payment and split for each booking",
    "booking_extra_charges": "Extra parts partners asked customers to approve",
    "booking_recipients": "Who a booking was for, when not the customer",
    "booking_payouts": "Partner share of each paid job and its transfer",
    "partner_withdrawals": "Partners' withdrawal requests",
    "partner_payout_accounts": "Partners' Razorpay payout accounts",
    "partner_documents": "ID and police documents (file contents hidden here)",
    "reviews": "Ratings customers gave",
    "complaints": "Customer complaints about jobs",
    "partner_escalations": "Warnings and strikes on partners",
    "notifications": "In-app bell notifications",
    "emergency_requests": "Emergency requests",
    "photos": "Job photos (file contents hidden here)",
    "diagnoses": "GigEzee AI photo diagnoses (photos hidden here)",
    "app_config": "Fees, GST, FAQ, terms and other app content",
    "client_errors": "Crashes reported by phones and browsers",
    "admin_staff": "Staff added from this dashboard and their roles",
    "admin_audit_log": "What staff changed or opened",
    "user_sign_ins": "Every sign-in: method, app and device",
}

MASKED_COLUMNS = {
    ("bookings", "safety_pin"),
}

LAST_FOUR_COLUMNS = {
    ("partner_withdrawals", "account_number"),
}

SECRET_NAME = re.compile(r"(password|secret|token|api_key|otp|private_key|_hash$|^salt$|_encrypted$)", re.IGNORECASE)


def is_hidden_column(table_name: str, column_name: str) -> bool:
    """
    Shown masked, so it can't be searched or sorted either: a search for
    "%12%" or an ordering by the column would give the value away one
    character at a time.
    """
    return (
        (table_name, column_name) in MASKED_COLUMNS
        or (table_name, column_name) in LAST_FOUR_COLUMNS
        or bool(SECRET_NAME.search(column_name))
    )


def table_object(db: Session, name: str) -> Table:
    known = Base.metadata.tables.get(name)

    if known is not None:
        return known

    return Table(name, MetaData(), autoload_with=db.get_bind())


def is_binary(column) -> bool:
    if isinstance(column.type, LargeBinary):
        return True

    try:
        return column.type.python_type is bytes
    except NotImplementedError:
        return False


def is_text(column) -> bool:
    return isinstance(column.type, (String, Text))


def table_names(db: Session) -> list:
    return sorted(inspect(db.get_bind()).get_table_names())


@router.get("/db/tables")
def database_tables(
    admin: User = Depends(require_permission("database")),
    db: Session = Depends(get_db),
):
    # Restrict database explorer to OWNER role only
    from app.authz import staff_role, OWNER
    if staff_role(admin) != OWNER:
        raise HTTPException(
            status_code=403,
            detail="Database explorer is restricted to Super Admins (OWNER role)."
        )

    names = table_names(db)
    tables = {name: table_object(db, name) for name in names}

    counts = {}

    if tables:
        # One round trip for every table's row count
        query = union_all(*[
            select(literal(name, type_=String).label("name"), func.count().label("rows")).select_from(table)
            for name, table in tables.items()
        ])
        counts = {name: rows for name, rows in db.execute(query)}

    audit.record(
        db, admin, "database.explorer.list_tables", "database", None,
        "Listed all tables in database explorer",
        {"table_count": len(names)}
    )
    db.commit()

    return {
        "items": [
            {
                "name": name,
                "rows": int(counts.get(name, 0)),
                "columns": len(table.columns),
                "note": TABLE_NOTES.get(name),
            }
            for name, table in tables.items()
        ],
    }


def column_info(table: Table) -> list:
    info = []

    for column in table.columns:
        references = [f"{key.column.table.name}.{key.column.name}" for key in column.foreign_keys]

        info.append({
            "name": column.name,
            "type": str(column.type),
            "nullable": bool(column.nullable),
            "primary_key": bool(column.primary_key),
            "references": references[0] if references else None,
            "binary": is_binary(column),
            "masked": (
                (table.name, column.name) in MASKED_COLUMNS
                or (table.name, column.name) in LAST_FOUR_COLUMNS
                or bool(SECRET_NAME.search(column.name))
            ),
        })

    return info


def plain(value, table_name: str, column_name: str, binary: bool):
    if value is None:
        return None

    if binary:
        return {"binary": True, "bytes": int(value or 0)}

    if (table_name, column_name) in MASKED_COLUMNS or SECRET_NAME.search(column_name):
        return "••••"

    if (table_name, column_name) in LAST_FOUR_COLUMNS:
        text = str(value)
        return f"••••{text[-4:]}" if len(text) > 4 else "••••"

    if isinstance(value, (datetime, date)):
        return iso(value)

    if isinstance(value, UUID):
        return str(value)

    if isinstance(value, Decimal):
        return float(value)

    if isinstance(value, str) and len(value) > 500:
        return value[:500] + "…"

    if isinstance(value, (bytes, bytearray, memoryview)):
        return {"binary": True, "bytes": len(value)}

    return value


# Tables with sensitive data that should be blocked entirely from database explorer
SENSITIVE_TABLES = {
    "payments",
    "payment_webhook_events",
    "refunds",
    "financial_ledger",
    "booking_payouts",
    "partner_payout_accounts",
    "diagnoses",
    "evidence_blobs",
    "service_evidence",
    "admin_staff",
    
    "admin_audit_log",
    "user_sign_ins",
    "booking_details",
    "booking_extra_charges",
    "booking_recipients",
    "partner_escalations",
    "complaints",
    "dispute_history",
    "partner_complaints",
    "verification_attempts",
    "booking_service_reports",
    "booking_status_history",
    "photos",
    "admin_sessions",
}


@router.get("/db/tables/{name}")
def database_rows(
    name: str,
    q: Optional[str] = None,
    sort: Optional[str] = None,
    direction: Literal["asc", "desc"] = "desc",
    pages: tuple = Depends(paging),
    admin: User = Depends(require_permission("database")),
    db: Session = Depends(get_db),
):
    # Restrict database explorer to OWNER role only
    from app.authz import staff_role, OWNER
    if staff_role(admin) != OWNER:
        raise HTTPException(
            status_code=403,
            detail="Database explorer is restricted to Super Admins (OWNER role)."
        )

    # Block access to sensitive tables entirely
    if name in SENSITIVE_TABLES:
        audit.record(
            db, admin, "database.view.blocked", "table", name,
            f"Attempted to access sensitive table {name} in database explorer",
            {"table": name, "blocked": True}
        )
        db.commit()
        raise HTTPException(
            status_code=403,
            detail=f"Table '{name}' contains sensitive data and cannot be browsed via database explorer."
        )

    page, page_size = pages

    # The name only ever selects one of the database's own tables
    if name not in table_names(db):
        raise HTTPException(status_code=404, detail="No such table")

    table = table_object(db, name)
    columns = list(table.columns)
    binary = {column.name for column in columns if is_binary(column)}

    selected = [
        func.length(column).label(column.name) if column.name in binary else column
        for column in columns
    ]

    condition = None

    if q and q.strip():
        searchable = [
            column for column in columns
            if is_text(column) and column.name not in binary and not is_hidden_column(name, column.name)
        ]

        # IDs aren't text columns, but searching by one is the common case
        searchable += [
            cast(column, String) for column in columns
            if column.name not in binary and not is_text(column)
            and column.name in ("id", "booking_id", "user_id", "partner_id")
        ]

        if searchable:
            escaped = q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            condition = or_(*[column.ilike(f"%{escaped}%", escape="\\") for column in searchable])

    names = {column.name: column for column in columns}

    if sort in names and sort not in binary and not is_hidden_column(name, sort):
        order_column = names[sort]
    elif "created_at" in names:
        order_column = names["created_at"]
    else:
        primary = [column for column in columns if column.primary_key]
        order_column = primary[0] if primary else columns[0]

    order = order_column.asc() if direction == "asc" else order_column.desc()

    count_query = select(func.count()).select_from(table)
    row_query = select(*selected).select_from(table)

    if condition is not None:
        count_query = count_query.where(condition)
        row_query = row_query.where(condition)

    total = db.execute(count_query).scalar() or 0
    rows = db.execute(
        row_query.order_by(order).offset((page - 1) * page_size).limit(page_size)
    ).all()

    audit.record(
        db, admin, "database.view", "table", name,
        f"Browsed the {name} table (page {page}" + (f", search \"{q.strip()}\"" if q and q.strip() else "") + ")",
        {"page": page, "page_size": page_size, "search": q}
    )
    db.commit()

    return page_of(
        [
            {column.name: plain(value, name, column.name, column.name in binary)
             for column, value in zip(columns, row)}
            for row in rows
        ],
        total, page, page_size,
        table=name,
        note=TABLE_NOTES.get(name),
        columns=column_info(table),
        sort=order_column.name,
        direction=direction,
    )
