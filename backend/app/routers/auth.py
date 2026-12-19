"""Authentication routes: login, current user profile, and logout."""

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status

from app.db import get_db
from app.deps import get_current_user
from app.models import LoginRequest, SetupPasswordRequest, TokenResponse, UserOut, serialize_doc
from app.security import create_access_token, hash_password, verify_password
from app.services.audit import log_audit
from app.services.onboarding import hash_setup_token

router = APIRouter(prefix="/auth", tags=["Authentication"])


@router.post("/login", response_model=TokenResponse)
async def login(payload: LoginRequest) -> dict[str, Any]:
    db = get_db()
    email = payload.email.strip().lower()
    user_doc = await db["users"].find_one({"email": email})
    if not user_doc or not verify_password(payload.password, user_doc.get("password_hash", "")):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
        )

    if not user_doc.get("is_active", False):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your account has been deactivated. Please contact an administrator.",
        )

    user_out = serialize_doc(
        user_doc,
        exclude={"password_hash", "activation_token_hash", "activation_expires_at"},
    )
    token = create_access_token(
        user_id=user_out["id"],
        email=user_out["email"],
        role=user_out["role"],
    )

    await log_audit(
        db,
        actor_id=user_out["id"],
        actor_email=user_out["email"],
        actor_role=user_out["role"],
        action="USER_LOGIN",
        target_type="user",
        target_id=user_out["id"],
    )

    return {
        "access_token": token,
        "token_type": "bearer",
        "user": user_out,
    }


@router.get("/me")
async def get_me(current_user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    db = get_db()
    employee_profile = None
    if current_user.get("role") == "EMPLOYEE":
        emp_doc = await db["employees"].find_one({"user_id": current_user["id"]})
        employee_profile = serialize_doc(emp_doc)
    return {
        "user": UserOut(**current_user).model_dump(),
        "employee": employee_profile,
    }


@router.post("/setup-password")
async def setup_password(payload: SetupPasswordRequest) -> dict[str, str]:
    """Activate an employee account and set their password using a single-use setup token."""
    db = get_db()
    token_hash = hash_setup_token(payload.token.strip())
    user_doc = await db["users"].find_one({"activation_token_hash": token_hash})
    if not user_doc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or already used activation token.",
        )

    expires_at = user_doc.get("activation_expires_at")
    if isinstance(expires_at, datetime):
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)
        if expires_at < datetime.now(timezone.utc):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Activation token has expired. Ask HR to issue a new setup.",
            )

    now = datetime.now(timezone.utc)
    await db["users"].update_one(
        {"_id": user_doc["_id"]},
        {
            "$set": {
                "password_hash": hash_password(payload.password),
                "is_active": True,
                "activation_token_hash": None,
                "activation_expires_at": None,
                "updated_at": now,
            }
        },
    )
    await log_audit(
        db,
        actor_id=str(user_doc["_id"]),
        actor_email=user_doc["email"],
        actor_role=user_doc["role"],
        action="USER_ACTIVATE_PASSWORD",
        target_type="user",
        target_id=str(user_doc["_id"]),
    )
    return {"message": "Password set and account activated successfully. You can now sign in."}


@router.post("/logout")
async def logout(current_user: dict[str, Any] = Depends(get_current_user)) -> dict[str, str]:
    db = get_db()
    await log_audit(
        db,
        actor_id=current_user["id"],
        actor_email=current_user["email"],
        actor_role=current_user["role"],
        action="USER_LOGOUT",
        target_type="user",
        target_id=current_user["id"],
    )
    return {"message": "Logged out successfully."}
