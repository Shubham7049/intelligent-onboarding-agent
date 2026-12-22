"""Stage 1 tests: Employee HR ownership schema, indexes, helpers, creation rules, and idempotent migration."""

from __future__ import annotations

import asyncio
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

from bson import ObjectId
from fastapi import HTTPException
import pytest
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

os.environ["MONGODB_URI"] = ""
os.environ["DATABASE_NAME"] = "intelligent_onboarding_hr_stage1_test"
os.environ["JWT_SECRET"] = "test-secret-key-for-pytest-only-123456"
os.environ["ADMIN_EMAIL"] = "admin.hrstage1@example.com"
os.environ["ADMIN_PASSWORD"] = "AdminTest!2026"
os.environ["ADMIN_NAME"] = "Stage1 Admin"
os.environ["UPLOAD_DIR"] = str(BACKEND_DIR / ".test_uploads_hrstage1")
os.environ["CHROMA_DIR"] = str(BACKEND_DIR / ".test_chroma_hrstage1")
os.environ["GROQ_API_KEY"] = ""

from app.config import get_settings

get_settings.cache_clear()

from app.db import get_db
from app.main import app
from app.services.onboarding import (
    assert_hr_or_admin_employee_access,
    get_assigned_hr_recipients,
    validate_active_hr_user,
)
from scripts.migrate_assign_hr_ownership import migrate_hr_ownership


@pytest.fixture(scope="module")
def client():
    os.environ["MONGODB_URI"] = ""
    os.environ["DATABASE_NAME"] = "intelligent_onboarding_hr_stage1_test"
    os.environ["JWT_SECRET"] = "test-secret-key-for-pytest-only-123456"
    os.environ["ADMIN_EMAIL"] = "admin.hrstage1@example.com"
    os.environ["ADMIN_PASSWORD"] = "AdminTest!2026"
    os.environ["ADMIN_NAME"] = "Stage1 Admin"
    os.environ["UPLOAD_DIR"] = str(BACKEND_DIR / ".test_uploads_hrstage1")
    os.environ["CHROMA_DIR"] = str(BACKEND_DIR / ".test_chroma_hrstage1")
    os.environ["GROQ_API_KEY"] = ""
    get_settings.cache_clear()
    with TestClient(app) as c:
        yield c


def login_as(client: TestClient, email: str, password: str) -> dict:
    res = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert res.status_code == 200, res.text
    return res.json()


def hdrs(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_stage1_hr_ownership_creation_and_helpers(client: TestClient):
    admin_login = login_as(client, "admin.hrstage1@example.com", "AdminTest!2026")
    admin_id = admin_login["user"]["id"]
    admin_tok = admin_login["access_token"]

    # Create two HR accounts and one Manager account
    hr1 = client.post(
        "/api/v1/admin/users",
        headers=hdrs(admin_tok),
        json={"email": "hr1.s1@example.com", "full_name": "HR One", "role": "HR", "password": "HrPass!2026"},
    ).json()["user"]
    hr2 = client.post(
        "/api/v1/admin/users",
        headers=hdrs(admin_tok),
        json={"email": "hr2.s1@example.com", "full_name": "HR Two", "role": "HR", "password": "HrPass!2026"},
    ).json()["user"]
    mgr = client.post(
        "/api/v1/admin/users",
        headers=hdrs(admin_tok),
        json={"email": "mgr.s1@example.com", "full_name": "Mgr One", "role": "MANAGER", "password": "MgrPass!2026"},
    ).json()["user"]

    hr1_tok = login_as(client, "hr1.s1@example.com", "HrPass!2026")["access_token"]

    # 1. Employee created by HR1 automatically gets hr_id = HR1.id + metadata
    res_hr1_emp = client.post(
        "/api/v1/employees",
        headers=hdrs(hr1_tok),
        json={
            "full_name": "Emp By HR1",
            "email": "emp.hr1@example.com",
            "department": "Engineering",
            "designation": "Developer",
            "joining_date": "2026-12-28",
        },
    )
    assert res_hr1_emp.status_code == 201, res_hr1_emp.text
    emp1 = res_hr1_emp.json()["employee"]
    assert emp1["hr_id"] == hr1["id"]
    assert emp1["hr_assigned_by"] == hr1["id"]
    assert emp1["hr_assigned_at"] is not None

    # HR1 creating via /hr/employees also gets hr_id = HR1.id
    res_hr1_alt = client.post(
        "/api/v1/hr/employees",
        headers=hdrs(hr1_tok),
        json={
            "full_name": "Emp Alt HR1",
            "email": "emp.alt.hr1@example.com",
            "department": "Product",
            "designation": "Analyst",
            "joining_date": "2026-12-29",
        },
    )
    assert res_hr1_alt.status_code == 201
    assert res_hr1_alt.json()["employee"]["hr_id"] == hr1["id"]

    # 2. HR1 cannot assign a new employee to HR2
    blocked_cross_hr = client.post(
        "/api/v1/employees",
        headers=hdrs(hr1_tok),
        json={
            "full_name": "Rogue Cross HR",
            "email": "rogue.cross@example.com",
            "department": "Sales",
            "designation": "Executive",
            "joining_date": "2026-12-30",
            "hr_id": hr2["id"],
        },
    )
    assert blocked_cross_hr.status_code == 403

    # 3. Admin creates employee WITHOUT hr_id -> remains unassigned
    res_admin_unassigned = client.post(
        "/api/v1/employees",
        headers=hdrs(admin_tok),
        json={
            "full_name": "Emp Admin Unassigned",
            "email": "emp.unassigned@example.com",
            "department": "Finance",
            "designation": "Accountant",
            "joining_date": "2026-12-28",
        },
    )
    assert res_admin_unassigned.status_code == 201
    emp_unassigned = res_admin_unassigned.json()["employee"]
    assert emp_unassigned["hr_id"] is None
    assert emp_unassigned["hr_assigned_at"] is None
    assert emp_unassigned["hr_assigned_by"] is None

    # 4. Admin creates employee WITH explicit active HR2 -> assigned to HR2
    res_admin_hr2 = client.post(
        "/api/v1/employees",
        headers=hdrs(admin_tok),
        json={
            "full_name": "Emp Admin HR2",
            "email": "emp.hr2@example.com",
            "department": "Ops",
            "designation": "Coordinator",
            "joining_date": "2026-12-28",
            "hr_id": hr2["id"],
        },
    )
    assert res_admin_hr2.status_code == 201
    emp_hr2 = res_admin_hr2.json()["employee"]
    assert emp_hr2["hr_id"] == hr2["id"]
    assert emp_hr2["hr_assigned_by"] == admin_id
    assert emp_hr2["hr_assigned_at"] is not None

    # Admin passing non-HR user (Manager) as hr_id -> 400
    bad_hr = client.post(
        "/api/v1/employees",
        headers=hdrs(admin_tok),
        json={
            "full_name": "Bad HR Assignment",
            "email": "bad.hr@example.com",
            "department": "Ops",
            "designation": "Coordinator",
            "joining_date": "2026-12-28",
            "hr_id": mgr["id"],
        },
    )
    assert bad_hr.status_code == 400

    # 5. Verify reusable helpers + MongoDB indexes
    async def check_helpers_and_indexes() -> None:
        db = get_db()
        emp_col = db["employees"]
        if hasattr(emp_col, "_collection"):
            idx_info = emp_col._collection.index_information()
        else:
            idx_info = await emp_col.index_information()
        idx_keys = [list(v["key"]) for v in idx_info.values()]
        assert [("hr_id", 1)] in idx_keys
        assert [("hr_id", 1), ("onboarding_status", 1)] in idx_keys

        # validate_active_hr_user accepts active HR, rejects manager
        found_hr = await validate_active_hr_user(db, hr1["id"])
        assert str(found_hr["_id"]) == hr1["id"]
        with pytest.raises(HTTPException) as exc_info:
            await validate_active_hr_user(db, mgr["id"])
        assert exc_info.value.status_code == 400

        # assert_hr_or_admin_employee_access
        assert_hr_or_admin_employee_access(emp1, {"id": admin_id, "role": "ADMIN"})
        assert_hr_or_admin_employee_access(emp1, {"id": hr1["id"], "role": "HR"})
        with pytest.raises(HTTPException) as exc2:
            assert_hr_or_admin_employee_access(emp1, {"id": hr2["id"], "role": "HR"})
        assert exc2.value.status_code == 403
        with pytest.raises(HTTPException) as exc3:
            assert_hr_or_admin_employee_access(emp_unassigned, {"id": hr1["id"], "role": "HR"})
        assert exc3.value.status_code == 403

        # get_assigned_hr_recipients
        rec_hr1 = await get_assigned_hr_recipients(db, emp1)
        assert [str(r["_id"]) for r in rec_hr1] == [hr1["id"]]
        rec_unassigned = await get_assigned_hr_recipients(db, emp_unassigned)
        assert all(r["role"] == "ADMIN" for r in rec_unassigned)
        assert any(str(r["_id"]) == admin_id for r in rec_unassigned)

    asyncio.run(check_helpers_and_indexes())


def test_stage1_idempotent_hr_ownership_migration(client: TestClient):
    admin_login = login_as(client, "admin.hrstage1@example.com", "AdminTest!2026")
    admin_id = admin_login["user"]["id"]
    admin_tok = admin_login["access_token"]

    hr_active = client.post(
        "/api/v1/admin/users",
        headers=hdrs(admin_tok),
        json={"email": "hr.mig.active@example.com", "full_name": "HR Mig Active", "role": "HR", "password": "HrPass!2026"},
    ).json()["user"]
    hr_other = client.post(
        "/api/v1/admin/users",
        headers=hdrs(admin_tok),
        json={"email": "hr.mig.other@example.com", "full_name": "HR Mig Other", "role": "HR", "password": "HrPass!2026"},
    ).json()["user"]
    hr_inactive = client.post(
        "/api/v1/admin/users",
        headers=hdrs(admin_tok),
        json={"email": "hr.mig.inactive@example.com", "full_name": "HR Mig Inactive", "role": "HR", "password": "HrPass!2026"},
    ).json()["user"]
    assert (
        client.patch(
            f"/api/v1/admin/users/{hr_inactive['id']}/status",
            headers=hdrs(admin_tok),
            json={"is_active": False},
        ).status_code
        == 200
    )

    async def seed_and_migrate() -> None:
        db = get_db()
        now = datetime.now(timezone.utc)

        # Insert 4 legacy employee shapes (no hr_id on first 3, explicit hr_id on 4th)
        e_active_hr = (
            await db["employees"].insert_one(
                {
                    "user_id": str(ObjectId()),
                    "full_name": "Legacy Active HR Created",
                    "email": "legacy.activehr@example.com",
                    "department": "Eng",
                    "designation": "Dev",
                    "joining_date": "2026-10-01",
                    "onboarding_progress": 50,
                    "created_by": hr_active["id"],
                    "created_at": now,
                    "updated_at": now,
                }
            )
        ).inserted_id
        await db["onboarding_tasks"].insert_one(
            {
                "employee_id": str(e_active_hr),
                "title": "Preserved Task",
                "status": "completed",
                "due_date": "2026-10-05",
            }
        )

        e_admin_created = (
            await db["employees"].insert_one(
                {
                    "user_id": str(ObjectId()),
                    "full_name": "Legacy Admin Created",
                    "email": "legacy.admin@example.com",
                    "department": "Eng",
                    "designation": "Dev",
                    "joining_date": "2026-10-01",
                    "onboarding_progress": 17,
                    "created_by": admin_id,
                    "created_at": now,
                    "updated_at": now,
                }
            )
        ).inserted_id

        e_inactive_hr = (
            await db["employees"].insert_one(
                {
                    "user_id": str(ObjectId()),
                    "full_name": "Legacy Inactive HR Created",
                    "email": "legacy.inactivehr@example.com",
                    "department": "Eng",
                    "designation": "Dev",
                    "joining_date": "2026-10-01",
                    "onboarding_progress": 0,
                    "created_by": hr_inactive["id"],
                    "created_at": now,
                    "updated_at": now,
                }
            )
        ).inserted_id

        e_preassigned = (
            await db["employees"].insert_one(
                {
                    "user_id": str(ObjectId()),
                    "full_name": "Already Assigned Employee",
                    "email": "legacy.preassigned@example.com",
                    "department": "Eng",
                    "designation": "Dev",
                    "joining_date": "2026-10-01",
                    "onboarding_progress": 33,
                    "hr_id": hr_other["id"],
                    "created_by": hr_active["id"],
                    "created_at": now,
                    "updated_at": now,
                }
            )
        ).inserted_id

        # Dry run must NOT modify DB
        dry = await migrate_hr_ownership(db, dry_run=True)
        assert dry["dry_run"] is True
        assert dry["matched_for_assignment"] >= 1
        assert dry["updated"] == 0
        before_doc = await db["employees"].find_one({"_id": e_active_hr})
        assert "hr_id" not in before_doc

        # Apply run assigns matched active-HR employee, leaves unmatched unassigned, preserves existing hr_id
        applied = await migrate_hr_ownership(db, dry_run=False)
        assert applied["dry_run"] is False
        assert applied["updated"] == applied["matched_for_assignment"] == 1

        doc_active = await db["employees"].find_one({"_id": e_active_hr})
        assert doc_active["hr_id"] == hr_active["id"]
        assert doc_active["hr_assigned_by"] == "migration:created_by"
        assert doc_active["onboarding_progress"] == 50

        task_check = await db["onboarding_tasks"].find_one({"employee_id": str(e_active_hr)})
        assert task_check["status"] == "completed"

        doc_admin = await db["employees"].find_one({"_id": e_admin_created})
        assert doc_admin.get("hr_id") is None

        doc_inactive = await db["employees"].find_one({"_id": e_inactive_hr})
        assert doc_inactive.get("hr_id") is None

        doc_pre = await db["employees"].find_one({"_id": e_preassigned})
        assert doc_pre["hr_id"] == hr_other["id"]  # Never overwritten!

        # Re-running apply is 100% idempotent (0 updates)
        rerun = await migrate_hr_ownership(db, dry_run=False)
        assert rerun["matched_for_assignment"] == 0
        assert rerun["updated"] == 0

    asyncio.run(seed_and_migrate())
