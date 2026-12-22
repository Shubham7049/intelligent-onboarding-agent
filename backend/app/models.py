"""Pydantic schemas and MongoDB document serialization helpers."""

from datetime import datetime
from enum import Enum
import re
from typing import Any

from bson import ObjectId
from pydantic import BaseModel, EmailStr, Field, field_validator, model_validator


class RoleEnum(str, Enum):
    ADMIN = "ADMIN"
    HR = "HR"
    MANAGER = "MANAGER"
    EMPLOYEE = "EMPLOYEE"


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1)


class SetupPasswordRequest(BaseModel):
    token: str = Field(min_length=16, max_length=256)
    password: str = Field(min_length=8, max_length=128)


class UserOut(BaseModel):
    id: str
    email: EmailStr
    full_name: str
    role: RoleEnum
    is_active: bool
    created_at: str | None = None
    updated_at: str | None = None


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut


class CreateUserRequest(BaseModel):
    """Admin-only user creation. Public Admin registration is forbidden."""

    email: EmailStr
    full_name: str = Field(min_length=2, max_length=120)
    password: str = Field(min_length=8, max_length=128)
    role: RoleEnum


class UpdateUserStatusRequest(BaseModel):
    is_active: bool


class CreateEmployeeRequest(BaseModel):
    full_name: str = Field(min_length=2, max_length=120)
    email: EmailStr
    phone: str = Field(default="", max_length=30)
    department: str = Field(min_length=2, max_length=80)
    designation: str | None = Field(default=None, min_length=2, max_length=100)
    job_title: str | None = Field(default=None, min_length=2, max_length=100)
    joining_date: str | None = Field(default=None, min_length=4, max_length=32)
    start_date: str | None = Field(default=None, min_length=4, max_length=32)
    location: str = Field(default="Remote", max_length=100)
    hr_id: str | None = Field(default=None, max_length=64)
    manager_id: str | None = None
    employment_status: str = Field(default="onboarding", max_length=40)
    initial_password: str | None = Field(default=None, min_length=8, max_length=128)


class UpdateEmployeeRequest(BaseModel):
    full_name: str | None = Field(default=None, min_length=2, max_length=120)
    phone: str | None = Field(default=None, max_length=30)
    department: str | None = Field(default=None, min_length=2, max_length=80)
    designation: str | None = Field(default=None, min_length=2, max_length=100)
    job_title: str | None = Field(default=None, min_length=2, max_length=100)
    location: str | None = Field(default=None, max_length=100)
    joining_date: str | None = Field(default=None, min_length=4, max_length=32)
    start_date: str | None = Field(default=None, min_length=4, max_length=32)
    hr_id: str | None = Field(default=None, max_length=64)
    manager_id: str | None = None
    employment_status: str | None = Field(default=None, max_length=40)
    onboarding_status: str | None = Field(default=None, pattern="^(not_started|in_progress|completed)$")


class UpdatePersonalInfoRequest(BaseModel):
    full_name: str | None = Field(default=None, min_length=2, max_length=120)
    personal_email: str | None = Field(default=None, max_length=160)
    phone: str | None = Field(default=None, max_length=30)
    date_of_birth: str | None = Field(default=None, max_length=32)
    location: str | None = Field(default=None, max_length=100)
    address: str | None = Field(default=None, max_length=300)
    current_address: str | None = Field(default=None, max_length=300)
    permanent_address: str | None = Field(default=None, max_length=300)
    emergency_contact: str | None = Field(default=None, max_length=120)
    emergency_contact_name: str | None = Field(default=None, max_length=120)
    emergency_contact_relationship: str | None = Field(default=None, max_length=60)
    emergency_contact_phone: str | None = Field(default=None, max_length=30)
    bank_name: str | None = Field(default=None, max_length=100)
    bank_account_last4: str | None = Field(default=None, max_length=4)
    submission_notes: str | None = Field(default=None, max_length=1000)

    @field_validator("personal_email")
    @classmethod
    def validate_personal_email(cls, v: str | None) -> str | None:
        if v is None or not v.strip():
            return v
        cleaned = v.strip().lower()
        if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", cleaned):
            raise ValueError("Personal email must be a valid email address.")
        return cleaned

    @field_validator("date_of_birth")
    @classmethod
    def validate_dob(cls, v: str | None) -> str | None:
        if v is None or not v.strip():
            return v
        cleaned = v.strip()[:10]
        try:
            datetime.strptime(cleaned, "%Y-%m-%d")
        except ValueError as exc:
            raise ValueError("Date of birth must be in YYYY-MM-DD format.") from exc
        return cleaned


class SubmitBankDetailsRequest(BaseModel):
    account_holder_name: str = Field(min_length=2, max_length=120)
    bank_name: str = Field(min_length=2, max_length=100)
    account_number: str = Field(min_length=6, max_length=34)
    confirm_account_number: str = Field(min_length=6, max_length=34)
    ifsc_code: str = Field(min_length=6, max_length=20)
    account_type: str = Field(default="savings")
    branch_name: str = Field(min_length=2, max_length=120)
    submission_notes: str | None = Field(default=None, max_length=1000)

    @field_validator("account_number", "confirm_account_number")
    @classmethod
    def validate_account_digits(cls, v: str) -> str:
        digits = re.sub(r"[\s-]+", "", v.strip())
        if not digits.isdigit() or not (6 <= len(digits) <= 24):
            raise ValueError("Account number must contain 6 to 24 numeric digits.")
        return digits

    @field_validator("ifsc_code")
    @classmethod
    def validate_ifsc(cls, v: str) -> str:
        cleaned = v.strip().upper()
        if not re.match(r"^[A-Z]{4}0[A-Z0-9]{6}$", cleaned):
            raise ValueError("IFSC code must be 11 characters in standard format (e.g. HDFC0001234).")
        return cleaned

    @field_validator("account_type")
    @classmethod
    def validate_account_type(cls, v: str) -> str:
        norm = v.strip().lower()
        if norm not in {"savings", "current", "salary"}:
            raise ValueError("Account type must be 'savings', 'current', or 'salary'.")
        return norm

    @model_validator(mode="after")
    def validate_matching_account_numbers(self) -> "SubmitBankDetailsRequest":
        if self.account_number != self.confirm_account_number:
            raise ValueError("Account number and confirm account number do not match.")
        return self


class AcknowledgePolicyRequest(BaseModel):
    policy_id: str = Field(min_length=1, max_length=64)
    acknowledged: bool = True
    submission_notes: str | None = Field(default=None, max_length=1000)

    @field_validator("acknowledged")
    @classmethod
    def must_be_true(cls, v: bool) -> bool:
        if not v:
            raise ValueError("Explicit acknowledgement checkbox confirmation is required.")
        return v


class CreateTaskRequest(BaseModel):
    employee_id: str | None = Field(default=None, max_length=64)
    title: str = Field(min_length=2, max_length=150)
    description: str = Field(default="", max_length=1000)
    category: str = Field(default="General", max_length=60)
    priority: str = Field(default="medium")
    due_date: str = Field(min_length=4, max_length=32)
    task_type: str = Field(default="general", max_length=40)
    doc_type: str | None = Field(default=None, max_length=60)
    requires_hr_verification: bool = False

    @field_validator("priority")
    @classmethod
    def normalize_priority(cls, v: str) -> str:
        norm = v.strip().lower()
        if norm not in {"low", "medium", "high"}:
            raise ValueError("Priority must be 'low', 'medium', or 'high'.")
        return norm

    @field_validator("due_date")
    @classmethod
    def validate_due_date(cls, v: str) -> str:
        cleaned = v.strip()[:10]
        try:
            datetime.strptime(cleaned, "%Y-%m-%d")
        except ValueError as exc:
            raise ValueError("Due date must be in YYYY-MM-DD format.") from exc
        return cleaned


class UpdateTaskStatusRequest(BaseModel):
    status: str
    submission_notes: str | None = Field(default=None, max_length=1000)
    rejection_reason: str | None = Field(default=None, max_length=500)

    @field_validator("status")
    @classmethod
    def normalize_status(cls, v: str) -> str:
        normalized = v.strip().lower().replace(" ", "_")
        allowed = {"pending", "in_progress", "submitted", "completed", "rejected"}
        if normalized not in allowed:
            raise ValueError(f"Status must be one of: {', '.join(sorted(allowed))}")
        return normalized


class ReviewDocumentRequest(BaseModel):
    status: str
    review_notes: str = Field(default="", max_length=500)
    reason: str | None = Field(default=None, max_length=500)

    @field_validator("status")
    @classmethod
    def normalize_doc_status(cls, v: str) -> str:
        normalized = v.strip().lower()
        if normalized not in {"approved", "rejected"}:
            raise ValueError("Document verification status must be 'approved' or 'rejected'.")
        return normalized


class CreatePolicyRequest(BaseModel):
    title: str = Field(min_length=2, max_length=160)
    category: str = Field(default="General", max_length=80)
    content: str = Field(min_length=10)
    version: int = Field(default=1, ge=1, le=1000)
    is_published: bool = True


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    conversation_id: str | None = None


def serialize_value(val: Any) -> Any:
    if isinstance(val, ObjectId):
        return str(val)
    if isinstance(val, datetime):
        return val.isoformat()
    if isinstance(val, list):
        return [serialize_value(item) for item in val]
    if isinstance(val, dict):
        return {k: serialize_value(v) for k, v in val.items()}
    return val


def serialize_doc(doc: dict[str, Any] | None, *, exclude: set[str] | None = None) -> dict[str, Any] | None:
    if doc is None:
        return None
    skip = exclude or set()
    out: dict[str, Any] = {}
    for key, value in doc.items():
        if key in skip:
            continue
        if key == "_id":
            out["id"] = str(value)
        else:
            out[key] = serialize_value(value)
    return out
