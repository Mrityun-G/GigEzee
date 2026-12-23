"""
The mobile number every customer and partner has to have.

The same rule as src/lib/validators.js: ten digits starting 6-9, however
they are spaced, with or without +91 or a leading 0.
"""

import re
from typing import Optional

from sqlalchemy.orm import Session

from app.models.user import User

PHONE_NEEDED = "Enter a valid 10-digit mobile number."


def mobile_digits(phone: Optional[str]) -> Optional[str]:
    """The ten digits of an Indian mobile number, or None if it isn't one."""
    digits = re.sub(r"[^0-9]", "", phone or "")

    for length, prefix in ((12, "91"), (13, "091"), (11, "0")):
        if len(digits) == length and digits.startswith(prefix):
            digits = digits[len(prefix):]
            break

    return digits if re.fullmatch(r"[6-9][0-9]{9}", digits) else None


def users_without_phone(db: Session) -> list:
    """
    App accounts with no usable mobile number, as (id, role, email,
    notifications_enabled) rows. Leaves out deleted accounts, people who book
    by phone call, and suspended accounts, which can't change their profile.
    """
    rows = db.query(
        User.id, User.role, User.email, User.notifications_enabled, User.phone
    ).filter(
        ~User.firebase_uid.startswith("deleted:"),
        ~User.firebase_uid.startswith("phone:"),
        User.account_status != "SUSPENDED",
    )

    return [row for row in rows if mobile_digits(row.phone) is None]
