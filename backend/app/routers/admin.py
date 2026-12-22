"""Admin-only user management and system statistics routes."""

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pymongo.errors import DuplicateKeyError

from app.db import get_db
from app.deps import parse_object_id, require_roles
from app.models import CreateUserRequest, RoleEnum, UpdateUserStatusRequest, serialize_doc
from app.security import hash_password
from app.services.audit import log_audit

router = APIRouter(
    prefix="/admin",
    tags=["Admin"],
    dependencies=[Depends(require_roles("ADMIN"))],
)


@router.get("/users")
async def list_users(
    role: str | None = Query(default=None),
    is_active: bool | None = Query(default=None),
) -> dict[str, Any]:
    db = get_db()
    query: dict[str, Any] = {}
    if role:
        query["role"] = role.upper()
    if is_active is not None:
        query["is_active"] = is_active

    users = await db["users"].find(query).sort("created_at", -1).to_list(length=500)
    return {
        "users": [
            serialize_doc(
                u,
                exclude={"password_hash", "activation_token_hash", "activation_expires_at"},
            )
            for u in users
        ]
    }


@router.post("/users", status_code=status.HTTP_201_CREATED)
async def create_user(
    payload: CreateUserRequest,
    current_user: dict[str, Any] = Depends(require_roles("ADMIN")),
) -> dict[str, Any]:
    if payload.role == RoleEnum.ADMIN:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin accounts can only be provisioned via environment configuration.",
        )

    db = get_db()
    email = payload.email.strip().lower()
    existing = await db["users"].find_one({"email": email})
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A user with this email already exists.",
        )

    now = datetime.now(timezone.utc)
    doc = {
        "email": email,
        "full_name": payload.full_name.strip(),
        "password_hash": hash_password(payload.password),
        "role": payload.role.value,
        "is_active": True,
        "created_at": now,
        "updated_at": now,
    }
    try:
        res = await db["users"].insert_one(doc)
    except DuplicateKeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A user with this email already exists.",
        ) from exc

    created = await db["users"].find_one({"_id": res.inserted_id})
    created_out = serialize_doc(
        created,
        exclude={"password_hash", "activation_token_hash", "activation_expires_at"},
    )

    await log_audit(
        db,
        actor_id=current_user["id"],
        actor_email=current_user["email"],
        actor_role=current_user["role"],
        action="ADMIN_CREATE_USER",
        target_type="user",
        target_id=created_out["id"],
        details={"email": email, "role": payload.role.value},
    )
    return {"user": created_out}


@router.patch("/users/{user_id}/status")
async def update_user_status(
    user_id: str,
    payload: UpdateUserStatusRequest,
    current_user: dict[str, Any] = Depends(require_roles("ADMIN")),
) -> dict[str, Any]:
    if user_id == current_user["id"] and not payload.is_active:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Administrators cannot deactivate their own account.",
        )

    db = get_db()
    oid = parse_object_id(user_id, "user ID")
    existing = await db["users"].find_one({"_id": oid})
    if not existing:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found.")

    await db["users"].update_one(
        {"_id": oid},
        {"$set": {"is_active": payload.is_active, "updated_at": datetime.now(timezone.utc)}},
    )
    updated = await db["users"].find_one({"_id": oid})
    updated_out = serialize_doc(
        updated,
        exclude={"password_hash", "activation_token_hash", "activation_expires_at"},
    )

    await log_audit(
        db,
        actor_id=current_user["id"],
        actor_email=current_user["email"],
        actor_role=current_user["role"],
        action="ADMIN_UPDATE_USER_STATUS",
        target_type="user",
        target_id=user_id,
        details={"is_active": payload.is_active},
    )
    return {"user": updated_out}


@router.get("/stats")
async def get_system_stats() -> dict[str, Any]:
    db = get_db()
    users = await db["users"].find({}).to_list(length=1000)

    by_role = {"ADMIN": 0, "HR": 0, "MANAGER": 0, "EMPLOYEE": 0}
    active_users = 0
    for user in users:
        role = user.get("role", "EMPLOYEE")
        by_role[role] = by_role.get(role, 0) + 1
        if user.get("is_active", False):
            active_users += 1

    total_users = len(users)
    inactive_users = total_users - active_users

    employees = await db["employees"].find({}).to_list(length=1000)
    pending_docs = await db["documents"].find(
        {"status": {"$in": ["pending", "PENDING", "Pending"]}}
    ).to_list(length=5000)

    employees_count = len(employees)
    tasks_count = await db["onboarding_tasks"].count_documents({})
    documents_count = await db["documents"].count_documents({})
    policies_count = await db["policies"].count_documents({})
    audit_count = await db["audit_logs"].count_documents({})
    recent_logs = await db["audit_logs"].find({}).sort("created_at", -1).limit(15).to_list(length=15)

    emp_hr_map = {str(e["_id"]): (e.get("hr_id") or "").strip() for e in employees}
    assigned_counts: dict[str, int] = {}
    unassigned_employees = 0
    for emp in employees:
        hid = (emp.get("hr_id") or "").strip()
        if hid:
            assigned_counts[hid] = assigned_counts.get(hid, 0) + 1
        else:
            unassigned_employees += 1

    pending_docs_by_hr: dict[str, int] = {}
    unassigned_pending_docs = 0
    for doc in pending_docs:
        hid = emp_hr_map.get(doc.get("employee_id") or "", "")
        if hid:
            pending_docs_by_hr[hid] = pending_docs_by_hr.get(hid, 0) + 1
        else:
            unassigned_pending_docs += 1

    hr_users = sorted(
        [u for u in users if u.get("role") == "HR"],
        key=lambda u: (u.get("full_name") or "").lower(),
    )
    hr_representatives = [
        {
            "id": str(u["_id"]),
            "full_name": u.get("full_name", ""),
            "email": u.get("email", ""),
            "is_active": bool(u.get("is_active", False)),
            "assigned_employees": assigned_counts.get(str(u["_id"]), 0),
            "pending_documents": pending_docs_by_hr.get(str(u["_id"]), 0),
        }
        for u in hr_users
    ]

    return {
        "users": {
            "total": total_users,
            "active": active_users,
            "inactive": inactive_users,
            "by_role": by_role,
        },
        "collections": {
            "employees": employees_count,
            "onboarding_tasks": tasks_count,
            "documents": documents_count,
            "policies": policies_count,
            "audit_logs": audit_count,
        },
        "hr_workload": {
            "unassigned_employees": unassigned_employees,
            "unassigned_pending_documents": unassigned_pending_docs,
            "hr_representatives": hr_representatives,
        },
        "recent_audit_logs": [serialize_doc(log) for log in recent_logs],
    }
