"""
The staff audit trail.

Call record() in the same transaction as the change it describes, before
the endpoint's commit, so the change and its entry are saved together or
not at all. Sensitive reads (documents, chats, raw tables, exports) are
recorded too: who looked at personal data matters as much as who changed it.
"""

from datetime import date, datetime
from decimal import Decimal
from typing import Any, Optional
from uuid import UUID

from sqlalchemy.orm import Session

from app.authz import staff_role
from app.models.staff import AdminAuditLog
from app.models.user import User


def _plain(value: Any) -> Any:
    """Make a value storable as JSON."""
    if isinstance(value, dict):
        return {str(key): _plain(item) for key, item in value.items()}

    if isinstance(value, (list, tuple, set)):
        return [_plain(item) for item in value]

    if isinstance(value, (datetime, date)):
        return value.isoformat()

    if isinstance(value, (UUID, Decimal)):
        return str(value)

    return value


def record(
    db: Session,
    staff: User,
    action: str,
    target_type: Optional[str] = None,
    target_id: Any = None,
    summary: Optional[str] = None,
    details: Optional[dict] = None,
) -> AdminAuditLog:
    entry = AdminAuditLog(
        staff_email=(staff.email or "").strip().lower(),
        staff_role=staff_role(staff),
        action=action,
        target_type=target_type,
        target_id=str(target_id) if target_id is not None else None,
        summary=(summary or "")[:1000] or None,
        details=_plain(details) if details else None,
        # Set by the staff dependency in app.authz
        ip_address=getattr(staff, "audit_ip", None),
    )

    db.add(entry)

    return entry
