"""
Small helpers shared by the admin dashboard's routers (app/routers/admin_*).

Times in the database are naive UTC; iso() marks them with a Z so the
browser shows them in the staff member's own time zone.
"""

import math
import re
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Optional
from uuid import UUID

from fastapi import HTTPException, Query
from sqlalchemy import or_

from app.models.user import User


MAX_PAGE_SIZE = 100

# What a booking's current_step means (it mirrors the live Firebase order)
STEP_LABELS = {
    0: "Not started",
    1: "Requested",
    2: "Confirmed",
    3: "Accepted · on the way",
    4: "Work started",
    5: "Completed",
}

# Indian PIN codes: six digits, never starting with 0
PINCODE = re.compile(r"\b([1-9]\d{5})\b")


def iso(value) -> Optional[str]:
    if value is None:
        return None

    if isinstance(value, datetime):
        return f"{value.isoformat()}Z" if value.tzinfo is None else value.isoformat()

    if isinstance(value, date):
        return value.isoformat()

    return str(value)


def money(value) -> float:
    try:
        return round(float(value or 0), 2)
    except (TypeError, ValueError):
        return 0.0


def number(value) -> float:
    if isinstance(value, Decimal):
        return float(value)

    return float(value or 0)


def paging(
    page: int = Query(1, ge=1, le=100000),
    page_size: int = Query(25, ge=1, le=MAX_PAGE_SIZE),
) -> tuple:
    """FastAPI dependency: (page, page_size) from the query string."""
    return page, page_size


def paginate(query, page: int, page_size: int):
    """The rows on one page, and how many there are in all."""
    total = query.order_by(None).count()
    rows = query.offset((page - 1) * page_size).limit(page_size).all()

    return rows, total


def page_of(items: list, total: int, page: int, page_size: int, **extra) -> dict:
    return {
        "items": items,
        "total": total,
        "page": page,
        "page_size": page_size,
        "pages": max(1, math.ceil(total / page_size)) if page_size else 1,
        **extra,
    }


def text_search(q: Optional[str], *columns):
    """A case-insensitive "contains" filter over the columns, or None."""
    q = (q or "").strip()

    if not q:
        return None

    # % and _ typed by staff are matched literally
    escaped = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    pattern = f"%{escaped}%"

    return or_(*[column.ilike(pattern, escape="\\") for column in columns])


def parse_day(value: Optional[str], end: bool = False) -> Optional[datetime]:
    """
    A YYYY-MM-DD filter as a datetime. `end` gives the start of the next
    day, so "to 2026-11-30" includes all of the 30th.
    """
    if not value:
        return None

    try:
        day = datetime.strptime(value[:10], "%Y-%m-%d")
    except ValueError:
        raise HTTPException(status_code=422, detail=f"{value} isn't a date (use YYYY-MM-DD)")

    return day + timedelta(days=1) if end else day


def as_uuid(value: Optional[str]) -> Optional[UUID]:
    try:
        return UUID(str(value)) if value else None
    except ValueError:
        return None


def day_keys(since: datetime, until: datetime) -> list:
    """Every day from `since` to `until`, as YYYY-MM-DD strings."""
    days = []
    current = since.date()

    while current <= until.date():
        days.append(current.isoformat())
        current += timedelta(days=1)

    return days


def by_day(rows) -> dict:
    """{YYYY-MM-DD: value} from (day, value) rows of a GROUP BY date()."""
    result = {}

    for day, value in rows:
        if day is None:
            continue

        key = day.isoformat() if isinstance(day, (date, datetime)) else str(day)[:10]
        result[key] = number(value)

    return result


def is_deleted(user: Optional[User]) -> bool:
    return bool(user and (user.firebase_uid or "").startswith("deleted:"))


def user_brief(user: Optional[User]) -> Optional[dict]:
    if user is None:
        return None

    return {
        "id": user.id,
        "name": user.name,
        "email": user.email,
        "phone": user.phone,
        "avatar": user.avatar,
        "role": user.role,
        "deleted": is_deleted(user),
    }


def partner_brief(partner, user: Optional[User]) -> Optional[dict]:
    if partner is None:
        return None

    return {
        "id": partner.id,
        "user_id": partner.user_id,
        "name": user.name if user else None,
        "email": user.email if user else None,
        "phone": user.phone if user else None,
        "avatar": user.avatar if user else None,
        "is_verified": bool(partner.is_verified),
    }


def pincode_of(address: Optional[str]) -> Optional[str]:
    match = PINCODE.search(address or "")
    return match.group(1) if match else None
