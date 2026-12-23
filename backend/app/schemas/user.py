from pydantic import BaseModel, EmailStr, Field, field_validator
from typing import Optional
from uuid import UUID
from datetime import datetime

from app.phone_numbers import mobile_digits

# The only accounts the apps create. Staff access is never a user role: it
# comes from GIGEZEE_ADMIN_EMAILS and the admin_staff table (app/authz.py).
SIGN_UP_ROLES = ("MEMBER", "PARTNER")


class UserUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=100)
    phone: Optional[str] = Field(default=None, max_length=20)
    avatar: Optional[str] = Field(default=None, max_length=2048)


class UserCreate(BaseModel):
    firebase_uid: str = Field(min_length=1, max_length=128)
    name: str
    email: EmailStr
    phone: Optional[str] = Field(default=None, max_length=20)
    avatar: Optional[str] = Field(default=None, max_length=2048)
    role: str = "MEMBER"

    @field_validator("name")
    @classmethod
    def tidy_name(cls, value: str) -> str:
        # Sign-in sends the Google display name; a very long one is cut
        # short rather than refusing the sign-in
        return (value or "").strip()[:100] or "GigEzee User"

    @field_validator("phone")
    @classmethod
    def usable_phone(cls, value: Optional[str]) -> Optional[str]:
        # Google sign-in sends none, and a bad one must not stop somebody
        # signing in: the app asks for the number before it opens
        return mobile_digits(value)

    @field_validator("role")
    @classmethod
    def known_role(cls, value: str) -> str:
        role = (value or "MEMBER").strip().upper()

        if role not in SIGN_UP_ROLES:
            raise ValueError("role must be MEMBER or PARTNER")

        return role


class UserResponse(BaseModel):
    id: UUID
    firebase_uid: str
    name: str
    email: EmailStr
    phone: Optional[str] = None
    avatar: Optional[str] = None
    role: str
    # ACTIVE or SUSPENDED; the app stops a suspended account from booking
    account_status: Optional[str] = "ACTIVE"
    suspension_reason: Optional[str] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    class Config:
        from_attributes = True
