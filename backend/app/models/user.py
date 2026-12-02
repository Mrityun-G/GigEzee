from sqlalchemy import Boolean, Column, String, DateTime
from sqlalchemy.dialects.postgresql import UUID
from datetime import datetime
import uuid

from app.database import Base


class User(Base):
    __tablename__ = "users"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)

    firebase_uid = Column(String, unique=True, nullable=False)

    name = Column(String, nullable=False)

    email = Column(String, unique=True, nullable=False)

    phone = Column(String, nullable=True)

    avatar = Column(String, nullable=True)

    role = Column(String, nullable=False, default="MEMBER")

    # App settings that follow the user to any device
    # "en", "ta" or "kn"
    language = Column(String, nullable=False, default="en", server_default="en")

    notifications_enabled = Column(
        Boolean,
        nullable=False,
        default=True,
        server_default="true"
    )

    # Copied from the sign-in token each time they sign in. Staff access
    # needs a verified email: anyone can create a Firebase account with
    # an address they don't own, but they can't verify it.
    email_verified = Column(
        Boolean,
        nullable=False,
        default=False,
        server_default="false"
    )

    # How they last signed in ("google.com", "password", ...); see
    # user_sign_ins for every sign-in
    sign_in_provider = Column(String, nullable=True)

    last_sign_in_at = Column(DateTime, nullable=True)

    # ACTIVE or SUSPENDED. A suspended account can sign in and read its
    # own data but can't change anything (see app/authz.py).
    account_status = Column(
        String,
        nullable=False,
        default="ACTIVE",
        server_default="ACTIVE"
    )

    suspended_at = Column(DateTime, nullable=True)

    suspension_reason = Column(String, nullable=True)

    # Email of the staff member who suspended the account
    suspended_by = Column(String, nullable=True)

    created_at = Column(DateTime, default=datetime.utcnow)

    updated_at = Column(
        DateTime,
        default=datetime.utcnow,
        onupdate=datetime.utcnow
    )


# Staff roles, the audit trail and sign-in history sit next to users, so
# any database that has the users table gets them too (the tests build
# their databases from whatever models were imported)
from app.models import staff as _staff  # noqa: E402,F401