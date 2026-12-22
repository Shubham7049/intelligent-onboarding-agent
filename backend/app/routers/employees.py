"""Employee management REST APIs (/api/v1/employees)."""

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.db import get_db
from app.deps import get_current_user, parse_object_id, require_roles
from app.models import (
    CreateEmployeeRequest,
    SubmitBankDetailsRequest,
    UpdateEmployeeRequest,
    UpdatePersonalInfoRequest,
    serialize_doc,
)
from app.services.audit import create_notification, log_audit, recalculate_employee_progress
from app.services.onboarding import (
    assert_hr_or_admin_employee_access,
    create_employee_with_account,
    enrich_task_metadata,
    get_assigned_hr_recipients,
    hash_sensitive_value,
    mask_account_number,
    recompute_doc_task_status,
    redact_employee_for_role,
    validate_active_hr_user,
)

router = APIRouter(prefix="/employees", tags=["Employees"])


async def _enrich_employee_list(
    db: Any,
    employees: list[dict[str, Any]],
    viewer_role: str | None = None,
) -> list[dict[str, Any]]:
    managers = await db["users"].find({"role": "MANAGER"}).to_list(length=200)
    manager_map = {str(m["_id"]): m["full_name"] for m in managers}
    hr_users = await db["users"].find({"role": "HR"}).to_list(length=200)
    hr_map = {str(h["_id"]): h for h in hr_users}
    users = await db["users"].find({"role": "EMPLOYEE"}).to_list(length=1000)
    user_map = {str(u["_id"]): u for u in users}
    emp_ids = [str(e["_id"]) for e in employees]
    tasks = (
        await db["onboarding_tasks"].find({"employee_id": {"$in": emp_ids}}).to_list(length=3000)
        if emp_ids
        else []
    )
    docs = (
        await db["documents"].find({"employee_id": {"$in": emp_ids}}).to_list(length=3000)
        if emp_ids
        else []
    )

    results = []
    for emp in employees:
        item = serialize_doc(emp)
        eid = item["id"]
        e_tasks = [t for t in tasks if t.get("employee_id") == eid]
        e_docs = [d for d in docs if d.get("employee_id") == eid]
        linked_user = user_map.get(item.get("user_id") or "")
        if linked_user:
            if linked_user.get("is_active"):
                account_status = "active"
            elif linked_user.get("activation_token_hash"):
                account_status = "pending_activation"
            else:
                account_status = "inactive"
        else:
            account_status = "unknown"
        item["account_status"] = account_status
        item["designation"] = item.get("designation") or item.get("job_title", "")
        item["joining_date"] = item.get("joining_date") or item.get("start_date", "")
        item["employment_status"] = item.get("employment_status") or "onboarding"
        prog_val = int(item.get("onboarding_progress") or 0)
        if not item.get("onboarding_status"):
            item["onboarding_status"] = (
                "completed" if prog_val >= 100 else ("in_progress" if prog_val > 0 else "not_started")
            )
        item["manager_name"] = manager_map.get(item.get("manager_id") or "", "Unassigned")
        assigned_hr = hr_map.get(item.get("hr_id") or "")
        item["hr_name"] = assigned_hr["full_name"] if assigned_hr else "Unassigned"
        item["hr_email"] = assigned_hr["email"] if assigned_hr else ""
        item["task_stats"] = {
            "total": len(e_tasks),
            "completed": sum(1 for t in e_tasks if t.get("status") == "completed"),
            "pending": sum(1 for t in e_tasks if t.get("status") != "completed"),
        }
        item["document_stats"] = {
            "total": len(e_docs),
            "pending": sum(1 for d in e_docs if d.get("status") == "pending"),
            "approved": sum(1 for d in e_docs if d.get("status") == "approved"),
            "rejected": sum(1 for d in e_docs if d.get("status") == "rejected"),
        }
        results.append(redact_employee_for_role(item, viewer_role))
    return results


@router.get("/managers")
async def list_available_managers(
    _current_user: dict[str, Any] = Depends(require_roles("HR", "ADMIN")),
) -> dict[str, Any]:
    db = get_db()
    managers = await db["users"].find({"role": "MANAGER", "is_active": True}).sort("full_name", 1).to_list(length=200)
    return {
        "managers": [
            {"id": str(m["_id"]), "full_name": m["full_name"], "email": m["email"]}
            for m in managers
        ]
    }


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_employee_endpoint(
    payload: CreateEmployeeRequest,
    current_user: dict[str, Any] = Depends(require_roles("HR", "ADMIN")),
) -> dict[str, Any]:
    designation = (payload.designation or payload.job_title or "").strip()
    joining_date = (payload.joining_date or payload.start_date or "").strip()
    if not designation:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Designation (or job_title) is required.",
        )
    if not joining_date:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Joining date (or start_date) is required.",
        )

    db = get_db()
    return await create_employee_with_account(
        db,
        actor=current_user,
        full_name=payload.full_name,
        email=payload.email,
        phone=payload.phone,
        department=payload.department,
        designation=designation,
        joining_date=joining_date,
        location=payload.location,
        hr_id=payload.hr_id,
        manager_id=payload.manager_id,
        employment_status=payload.employment_status,
        initial_password=payload.initial_password,
    )


@router.get("")
async def list_employees_endpoint(
    search: str | None = Query(default=None),
    department: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    hr_id: str | None = Query(default=None),
    current_user: dict[str, Any] = Depends(require_roles("HR", "ADMIN")),
) -> dict[str, Any]:
    db = get_db()
    base_query: dict[str, Any] = {}
    if current_user.get("role") == "HR":
        # Never trust client-supplied hr_id for HR callers; derive ownership from JWT identity.
        base_query["hr_id"] = current_user["id"]
    elif hr_id and hr_id.strip():
        clean_hr = hr_id.strip()
        if clean_hr.lower() == "unassigned":
            base_query["$or"] = [{"hr_id": {"$exists": False}}, {"hr_id": None}, {"hr_id": ""}]
        else:
            base_query["hr_id"] = clean_hr

    employees = await db["employees"].find(base_query).sort("created_at", -1).to_list(length=1000)

    if search and search.strip():
        q = search.strip().lower()
        employees = [
            e
            for e in employees
            if q in (e.get("full_name") or "").lower() or q in (e.get("email") or "").lower()
        ]
    if department and department.strip():
        dept_q = department.strip().lower()
        employees = [e for e in employees if (e.get("department") or "").lower() == dept_q]
    if status_filter and status_filter.strip():
        st_q = status_filter.strip().lower()
        employees = [
            e
            for e in employees
            if (e.get("employment_status") or "").lower() == st_q
            or (e.get("onboarding_status") or "").lower() == st_q
        ]

    return {"employees": await _enrich_employee_list(db, employees)}


@router.put("/me/personal-info")
async def update_my_personal_info(
    payload: UpdatePersonalInfoRequest,
    current_user: dict[str, Any] = Depends(require_roles("EMPLOYEE")),
) -> dict[str, Any]:
    db = get_db()
    emp = await db["employees"].find_one({"user_id": current_user["id"]})
    if not emp:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Employee profile not found.")

    now = datetime.now(timezone.utc)
    updates: dict[str, Any] = {}
    simple_fields = (
        "full_name",
        "personal_email",
        "phone",
        "date_of_birth",
        "location",
        "address",
        "current_address",
        "permanent_address",
        "emergency_contact",
        "emergency_contact_name",
        "emergency_contact_relationship",
        "emergency_contact_phone",
        "bank_name",
        "bank_account_last4",
    )
    for field in simple_fields:
        val = getattr(payload, field)
        if val is not None:
            updates[field] = val.strip()

    # Keep legacy address & structured current_address synchronized
    if updates.get("current_address") and not updates.get("address"):
        updates["address"] = updates["current_address"]
    elif updates.get("address") and not updates.get("current_address"):
        updates["current_address"] = updates["address"]

    # Keep legacy emergency_contact string & structured emergency fields synchronized
    if updates.get("emergency_contact_name") or updates.get("emergency_contact_phone"):
        em_name = updates.get("emergency_contact_name", emp.get("emergency_contact_name", ""))
        em_rel = updates.get("emergency_contact_relationship", emp.get("emergency_contact_relationship", ""))
        em_phone = updates.get("emergency_contact_phone", emp.get("emergency_contact_phone", ""))
        summary_parts = [p for p in [em_name, f"({em_rel})" if em_rel else "", em_phone] if p]
        if summary_parts and not updates.get("emergency_contact"):
            updates["emergency_contact"] = " ".join(summary_parts)

    if updates.get("full_name"):
        await db["users"].update_one(
            {"_id": parse_object_id(current_user["id"], "user ID")},
            {"$set": {"full_name": updates["full_name"], "updated_at": now}},
        )

    updates["personal_info_submitted"] = True
    updates["personal_info_submitted_at"] = now
    updates["updated_at"] = now
    await db["employees"].update_one({"_id": emp["_id"]}, {"$set": updates})

    emp_id = str(emp["_id"])
    updated = await db["employees"].find_one({"_id": emp["_id"]})

    # Sync "Complete personal information" task
    personal_task = await db["onboarding_tasks"].find_one(
        {"employee_id": emp_id, "task_type": "personal_info"}
    )
    if personal_task:
        has_address = bool((updated.get("current_address") or updated.get("address") or "").strip())
        has_emergency = bool(
            (updated.get("emergency_contact") or updated.get("emergency_contact_name") or "").strip()
            and (updated.get("emergency_contact_phone") or updated.get("emergency_contact") or "").strip()
        )
        has_phone = bool((updated.get("phone") or "").strip())
        has_rich_profile = bool(
            (updated.get("personal_email") or "").strip()
            and (updated.get("date_of_birth") or "").strip()
            and (updated.get("permanent_address") or "").strip()
            and has_phone
            and has_address
            and has_emergency
        )
        task_updates: dict[str, Any] = {"updated_at": now}
        if payload.submission_notes is not None:
            task_updates["submission_notes"] = payload.submission_notes.strip()
        if has_rich_profile:
            task_updates["status"] = "completed"
            task_updates["completed_at"] = now
            task_updates["rejection_reason"] = ""
        elif personal_task.get("status") == "pending":
            task_updates["status"] = "in_progress"
        await db["onboarding_tasks"].update_one({"_id": personal_task["_id"]}, {"$set": task_updates})
        await recalculate_employee_progress(db, emp_id)

    hr_recipients = await get_assigned_hr_recipients(db, emp)
    for hr_user in hr_recipients:
        target_link = "/hr" if hr_user.get("role") == "HR" else "/admin"
        await create_notification(
            db,
            user_id=str(hr_user["_id"]),
            title="Personal Information Updated",
            message=f"{updated['full_name']} submitted personal information details.",
            notif_type="profile",
            link=target_link,
            event_key=f"personal_info_submitted:{emp_id}:{now.strftime('%Y%m%d%H%M')}:{hr_user['_id']}",
        )

    await log_audit(
        db,
        actor_id=current_user["id"],
        actor_email=current_user["email"],
        actor_role=current_user["role"],
        action="EMPLOYEE_UPDATE_PERSONAL_INFO",
        target_type="employee",
        target_id=emp_id,
        details={"fields": sorted(updates.keys())},
    )
    updated_task = (
        await db["onboarding_tasks"].find_one({"employee_id": emp_id, "task_type": "personal_info"})
    )
    return {
        "employee": redact_employee_for_role(serialize_doc(updated), current_user.get("role")),
        "task": serialize_doc(updated_task),
        "onboarding_progress": updated.get("onboarding_progress", 0),
    }


@router.put("/me/bank-details")
async def submit_my_bank_details(
    payload: SubmitBankDetailsRequest,
    current_user: dict[str, Any] = Depends(require_roles("EMPLOYEE")),
) -> dict[str, Any]:
    db = get_db()
    emp = await db["employees"].find_one({"user_id": current_user["id"]})
    if not emp:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Employee profile not found.")

    emp_id = str(emp["_id"])
    now = datetime.now(timezone.utc)
    masked_number = mask_account_number(payload.account_number)
    last4 = payload.account_number[-4:]
    bank_record = {
        "account_holder_name": payload.account_holder_name.strip(),
        "bank_name": payload.bank_name.strip(),
        "account_number_masked": masked_number,
        "account_number_last4": last4,
        "account_number_hash": hash_sensitive_value(payload.account_number),
        "ifsc_code": payload.ifsc_code.strip().upper(),
        "account_type": payload.account_type,
        "branch_name": payload.branch_name.strip(),
        "submitted_at": now,
        "updated_at": now,
    }

    await db["employees"].update_one(
        {"_id": emp["_id"]},
        {
            "$set": {
                "bank_name": bank_record["bank_name"],
                "bank_account_last4": last4,
                "bank_account_masked": masked_number,
                "bank_details": bank_record,
                "bank_details_submitted": True,
                "updated_at": now,
            }
        },
    )

    bank_task = await db["onboarding_tasks"].find_one(
        {"employee_id": emp_id, "task_type": "bank_details"}
    )
    if bank_task:
        note = payload.submission_notes.strip() if payload.submission_notes is not None else None
        if note is not None:
            await db["onboarding_tasks"].update_one(
                {"_id": bank_task["_id"]},
                {"$set": {"submission_notes": note, "updated_at": now}},
            )
        await recompute_doc_task_status(
            db,
            employee_id=emp_id,
            doc_type="Bank Details",
            submission_notes=note,
        )

    hr_recipients = await get_assigned_hr_recipients(db, emp)
    for hr_user in hr_recipients:
        target_link = "/hr" if hr_user.get("role") == "HR" else "/admin"
        await create_notification(
            db,
            user_id=str(hr_user["_id"]),
            title="Bank Details Submitted",
            message=f"{emp['full_name']} submitted payroll bank details ({bank_record['bank_name']} · {masked_number}).",
            notif_type="payroll",
            link=target_link,
            event_key=f"bank_details_submitted:{emp_id}:{now.strftime('%Y%m%d%H%M')}:{hr_user['_id']}",
        )

    await log_audit(
        db,
        actor_id=current_user["id"],
        actor_email=current_user["email"],
        actor_role=current_user["role"],
        action="EMPLOYEE_SUBMIT_BANK_DETAILS",
        target_type="employee",
        target_id=emp_id,
        details={
            "bank_name": bank_record["bank_name"],
            "account_number_masked": masked_number,
            "ifsc_code": bank_record["ifsc_code"],
            "account_type": bank_record["account_type"],
        },
    )

    updated = await db["employees"].find_one({"_id": emp["_id"]})
    updated_task = await db["onboarding_tasks"].find_one(
        {"employee_id": emp_id, "task_type": "bank_details"}
    )
    return {
        "employee": redact_employee_for_role(serialize_doc(updated), current_user.get("role")),
        "task": serialize_doc(updated_task),
        "onboarding_progress": updated.get("onboarding_progress", 0),
    }


@router.get("/{employee_id}")
async def get_employee_detail_endpoint(
    employee_id: str,
    current_user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    db = get_db()
    emp_oid = parse_object_id(employee_id, "employee ID")
    emp = await db["employees"].find_one({"_id": emp_oid})
    if not emp:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Employee not found.")

    role = current_user.get("role")
    if role == "MANAGER" and emp.get("manager_id") != current_user["id"]:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Managers may only view assigned employees.",
        )
    if role == "EMPLOYEE" and emp.get("user_id") != current_user["id"]:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Employees may only view their own profile.",
        )
    if role in {"HR", "ADMIN"}:
        assert_hr_or_admin_employee_access(emp, current_user)

    enriched = (await _enrich_employee_list(db, [emp], viewer_role=role))[0]
    tasks = (
        await db["onboarding_tasks"]
        .find({"employee_id": employee_id})
        .sort("order_index", 1)
        .to_list(length=200)
    )
    docs = (
        await db["documents"]
        .find({"employee_id": employee_id})
        .sort("created_at", -1)
        .to_list(length=200)
    )
    if role == "MANAGER":
        safe_tasks = [
            enrich_task_metadata(serialize_doc(t, exclude={"submission_notes"}))
            for t in tasks
        ]
        safe_docs = [
            {
                "id": str(d["_id"]),
                "title": d.get("title"),
                "doc_type": d.get("doc_type"),
                "status": d.get("status"),
                "created_at": serialize_doc(d).get("created_at"),
            }
            for d in docs
        ]
        return {
            "employee": enriched,
            "tasks": safe_tasks,
            "documents": safe_docs,
        }

    published_policies = (
        await db["policies"].find({"is_published": {"$ne": False}}).sort("created_at", -1).to_list(length=200)
    )
    acks = await db["policy_acknowledgements"].find({"employee_id": employee_id}).to_list(length=500)
    ack_map = {(a.get("policy_id"), int(a.get("policy_version", 1))): a for a in acks}
    policy_acks = []
    for p in published_policies:
        pid = str(p["_id"])
        pver = int(p.get("version", 1))
        ack_doc = ack_map.get((pid, pver))
        ser_pol = serialize_doc(p, exclude={"stored_path"})
        policy_acks.append(
            {
                "policy_id": pid,
                "title": p.get("title"),
                "category": p.get("category", "General"),
                "source_type": p.get("source_type", "text"),
                "file_name": p.get("file_name") or "",
                "created_at": ser_pol.get("created_at"),
                "policy_version": pver,
                "acknowledged": ack_doc is not None,
                "acknowledged_at": serialize_doc(ack_doc).get("acknowledged_at") if ack_doc else None,
            }
        )

    # Sort deterministically: Pending policies first, then alphabetical by title, newest version/date first
    policy_acks.sort(
        key=lambda item: (
            1 if item["acknowledged"] else 0,
            str(item.get("title") or "").strip().lower(),
            -int(item.get("policy_version") or 1),
        )
    )

    serialized_tasks = [enrich_task_metadata(serialize_doc(t)) for t in tasks]
    serialized_docs = [serialize_doc(d, exclude={"stored_path"}) for d in docs]

    statistics = {
        "total_tasks": len(serialized_tasks),
        "completed_tasks": sum(1 for t in serialized_tasks if t.get("status") == "completed"),
        "in_progress_tasks": sum(1 for t in serialized_tasks if t.get("status") == "in_progress"),
        "submitted_tasks": sum(1 for t in serialized_tasks if t.get("status") == "submitted"),
        "rejected_tasks": sum(1 for t in serialized_tasks if t.get("status") == "rejected"),
        "pending_tasks": sum(1 for t in serialized_tasks if t.get("status") == "pending"),
        "overdue_tasks": sum(1 for t in serialized_tasks if t.get("is_overdue")),
        "total_documents": len(serialized_docs),
        "documents_pending": sum(1 for d in serialized_docs if d.get("status") == "pending"),
        "documents_approved": sum(1 for d in serialized_docs if d.get("status") == "approved"),
        "documents_rejected": sum(1 for d in serialized_docs if d.get("status") == "rejected"),
        "documents_reupload_requested": sum(
            1 for d in serialized_docs if d.get("status") == "reupload_requested"
        ),
        "policies_total": len(policy_acks),
        "policies_acknowledged": sum(1 for pa in policy_acks if pa.get("acknowledged")),
        "policies_pending": sum(1 for pa in policy_acks if not pa.get("acknowledged")),
    }

    audit_history: list[dict[str, Any]] = []
    if role in {"HR", "ADMIN"}:
        or_clauses: list[dict[str, Any]] = [
            {"target_type": "employee", "target_id": employee_id},
        ]
        task_ids = [t["id"] for t in serialized_tasks if t.get("id")]
        if task_ids:
            or_clauses.append({"target_type": "onboarding_task", "target_id": {"$in": task_ids}})
        doc_ids = [d["id"] for d in serialized_docs if d.get("id")]
        if doc_ids:
            or_clauses.append({"target_type": "document", "target_id": {"$in": doc_ids}})
        ack_ids = [str(a["_id"]) for a in acks if a.get("_id")]
        if ack_ids:
            or_clauses.append({"target_type": "policy_acknowledgement", "target_id": {"$in": ack_ids}})
        if emp.get("user_id"):
            or_clauses.append(
                {"target_type": "user", "target_id": emp["user_id"], "action": "USER_ACTIVATE_PASSWORD"}
            )
            or_clauses.append(
                {"target_type": "policy_acknowledgement", "actor_id": emp["user_id"]}
            )

        raw_logs = (
            await db["audit_logs"]
            .find({"$or": or_clauses})
            .sort("created_at", -1)
            .to_list(length=30)
        )
        seen_log_ids: set[str] = set()
        for entry in raw_logs:
            lid = str(entry.get("_id", ""))
            if lid in seen_log_ids:
                continue
            seen_log_ids.add(lid)
            ser = serialize_doc(entry)
            raw_details = ser.get("details") or {}
            safe_details: dict[str, Any] = {}
            for k in ("status", "title", "doc_type", "file_name", "reason", "review_notes", "policy_title", "policy_version"):
                if k in raw_details and raw_details[k]:
                    safe_details[k] = raw_details[k]
            if "hr_id" in raw_details:
                safe_details["hr_changed"] = True
                safe_details["hr_assigned"] = bool(raw_details["hr_id"])
            audit_history.append(
                {
                    "id": ser.get("id"),
                    "action": ser.get("action"),
                    "target_type": ser.get("target_type"),
                    "target_id": ser.get("target_id"),
                    "actor_email": ser.get("actor_email") or "System",
                    "actor_role": ser.get("actor_role") or "SYSTEM",
                    "details": safe_details,
                    "created_at": ser.get("created_at"),
                }
            )

    return {
        "employee": enriched,
        "statistics": statistics,
        "tasks": serialized_tasks,
        "documents": serialized_docs,
        "policy_acknowledgements": policy_acks,
        **({"audit_logs": audit_history} if role in {"HR", "ADMIN"} else {}),
    }


async def _apply_employee_update(
    db: Any,
    employee_id: str,
    payload: UpdateEmployeeRequest,
    current_user: dict[str, Any],
) -> dict[str, Any]:
    emp_oid = parse_object_id(employee_id, "employee ID")
    existing = await db["employees"].find_one({"_id": emp_oid})
    if not existing:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Employee not found.")

    assert_hr_or_admin_employee_access(existing, current_user)

    now = datetime.now(timezone.utc)
    updates: dict[str, Any] = {}
    if payload.hr_id is not None:
        hr_val = payload.hr_id.strip()
        if current_user.get("role") != "ADMIN":
            if hr_val != (existing.get("hr_id") or ""):
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Only Administrators can assign or reassign an employee's HR representative.",
                )
        else:
            if hr_val == "":
                prev_hr = existing.get("hr_id")
                updates["hr_id"] = None
                updates["hr_assigned_at"] = None
                updates["hr_assigned_by"] = current_user["id"]
                if prev_hr:
                    admins = await db["users"].find({"role": "ADMIN", "is_active": True}).to_list(length=25)
                    for adm in admins:
                        await create_notification(
                            db,
                            user_id=str(adm["_id"]),
                            title="Employee HR Unassigned",
                            message=f"{existing.get('full_name')} is now unassigned and future onboarding alerts will route to Admin.",
                            notif_type="hr_assignment",
                            link="/admin",
                            event_key=f"hr_unassigned:{employee_id}:{now.strftime('%Y%m%d%H%M%S')}:{adm['_id']}",
                        )
            else:
                hr_user = await validate_active_hr_user(db, hr_val)
                updates["hr_id"] = str(hr_user["_id"])
                if updates["hr_id"] != existing.get("hr_id"):
                    updates["hr_assigned_at"] = now
                    updates["hr_assigned_by"] = current_user["id"]
                    await create_notification(
                        db,
                        user_id=updates["hr_id"],
                        title="Employee Assigned to You",
                        message=f"{existing.get('full_name')} has been assigned to your HR onboarding queue.",
                        notif_type="hr_assignment",
                        link="/hr",
                        event_key=f"hr_assigned:{updates['hr_id']}:{employee_id}:{now.strftime('%Y%m%d%H%M%S')}",
                    )
    if payload.full_name is not None:
        updates["full_name"] = payload.full_name.strip()
        await db["users"].update_one(
            {"_id": parse_object_id(existing["user_id"], "user ID")},
            {"$set": {"full_name": updates["full_name"], "updated_at": datetime.now(timezone.utc)}},
        )
    if payload.phone is not None:
        updates["phone"] = payload.phone.strip()
    if payload.department is not None:
        updates["department"] = payload.department.strip()
    if payload.location is not None:
        updates["location"] = payload.location.strip()
    if payload.employment_status is not None:
        updates["employment_status"] = payload.employment_status.strip()
    if payload.onboarding_status is not None:
        updates["onboarding_status"] = payload.onboarding_status

    desig = payload.designation if payload.designation is not None else payload.job_title
    if desig is not None:
        updates["designation"] = desig.strip()
        updates["job_title"] = desig.strip()

    jdate = payload.joining_date if payload.joining_date is not None else payload.start_date
    if jdate is not None:
        updates["joining_date"] = jdate.strip()
        updates["start_date"] = jdate.strip()

    new_manager_assigned = None
    if payload.manager_id is not None:
        mgr_val = payload.manager_id.strip()
        if mgr_val == "":
            updates["manager_id"] = None
        else:
            mgr_oid = parse_object_id(mgr_val, "manager ID")
            mgr = await db["users"].find_one({"_id": mgr_oid, "role": "MANAGER", "is_active": True})
            if not mgr:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Assigned manager not found or not an active MANAGER.",
                )
            updates["manager_id"] = mgr_val
            if mgr_val != existing.get("manager_id"):
                new_manager_assigned = mgr_val

    if updates:
        updates["updated_at"] = datetime.now(timezone.utc)
        await db["employees"].update_one({"_id": emp_oid}, {"$set": updates})

    if new_manager_assigned:
        await create_notification(
            db,
            user_id=new_manager_assigned,
            title="New Team Member Assigned",
            message=f"{existing.get('full_name')} has been assigned to your team.",
            notif_type="team",
            link="/manager",
            event_key=f"manager_assigned:{new_manager_assigned}:{employee_id}",
        )

    await log_audit(
        db,
        actor_id=current_user["id"],
        actor_email=current_user["email"],
        actor_role=current_user["role"],
        action="UPDATE_EMPLOYEE",
        target_type="employee",
        target_id=employee_id,
        details=updates,
    )
    updated = await db["employees"].find_one({"_id": emp_oid})
    return {"employee": (await _enrich_employee_list(db, [updated]))[0]}


@router.put("/{employee_id}")
async def put_employee_endpoint(
    employee_id: str,
    payload: UpdateEmployeeRequest,
    current_user: dict[str, Any] = Depends(require_roles("HR", "ADMIN")),
) -> dict[str, Any]:
    return await _apply_employee_update(get_db(), employee_id, payload, current_user)


@router.patch("/{employee_id}")
async def patch_employee_endpoint(
    employee_id: str,
    payload: UpdateEmployeeRequest,
    current_user: dict[str, Any] = Depends(require_roles("HR", "ADMIN")),
) -> dict[str, Any]:
    return await _apply_employee_update(get_db(), employee_id, payload, current_user)
