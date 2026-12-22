"""Stage 3 tests: Admin HR workload overview, assign/reassign/unassign APIs, enrichment, and refresh consistency."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pymupdf
import pytest
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

os.environ["MONGODB_URI"] = ""
os.environ["DATABASE_NAME"] = "intelligent_onboarding_hr_stage3_test"
os.environ["JWT_SECRET"] = "test-secret-key-for-pytest-only-123456"
os.environ["ADMIN_EMAIL"] = "admin.hrstage3@example.com"
os.environ["ADMIN_PASSWORD"] = "AdminTest!2026"
os.environ["ADMIN_NAME"] = "Stage3 Admin"
os.environ["UPLOAD_DIR"] = str(BACKEND_DIR / ".test_uploads_hrstage3")
os.environ["CHROMA_DIR"] = str(BACKEND_DIR / ".test_chroma_hrstage3")
os.environ["GROQ_API_KEY"] = ""

from app.config import get_settings

get_settings.cache_clear()

from app.main import app


@pytest.fixture(scope="module")
def client():
    os.environ["MONGODB_URI"] = ""
    os.environ["DATABASE_NAME"] = "intelligent_onboarding_hr_stage3_test"
    os.environ["JWT_SECRET"] = "test-secret-key-for-pytest-only-123456"
    os.environ["ADMIN_EMAIL"] = "admin.hrstage3@example.com"
    os.environ["ADMIN_PASSWORD"] = "AdminTest!2026"
    os.environ["ADMIN_NAME"] = "Stage3 Admin"
    os.environ["UPLOAD_DIR"] = str(BACKEND_DIR / ".test_uploads_hrstage3")
    os.environ["CHROMA_DIR"] = str(BACKEND_DIR / ".test_chroma_hrstage3")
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


def make_pdf(text: str) -> bytes:
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 72), text)
    return doc.tobytes()


def test_stage3_admin_hr_workload_and_assignment_lifecycle(client: TestClient):
    admin_tok = login_as(client, "admin.hrstage3@example.com", "AdminTest!2026")["access_token"]
    adm_h = hdrs(admin_tok)

    hr1 = client.post(
        "/api/v1/admin/users",
        headers=adm_h,
        json={"email": "hr1.s3@example.com", "full_name": "HR Clara", "role": "HR", "password": "HrPass!2026"},
    ).json()["user"]
    hr2 = client.post(
        "/api/v1/admin/users",
        headers=adm_h,
        json={"email": "hr2.s3@example.com", "full_name": "HR Devon", "role": "HR", "password": "HrPass!2026"},
    ).json()["user"]

    hr1_h = hdrs(login_as(client, "hr1.s3@example.com", "HrPass!2026")["access_token"])
    hr2_h = hdrs(login_as(client, "hr2.s3@example.com", "HrPass!2026")["access_token"])

    # Admin creates an unassigned employee
    emp_res = client.post(
        "/api/v1/employees",
        headers=adm_h,
        json={
            "full_name": "Maya Patel",
            "email": "maya.s3@example.com",
            "department": "Engineering",
            "designation": "QA Engineer",
            "joining_date": "2026-12-30",
            "initial_password": "EmpPass!2026",
        },
    )
    assert emp_res.status_code == 201
    emp = emp_res.json()["employee"]

    maya_h = hdrs(login_as(client, "maya.s3@example.com", "EmpPass!2026")["access_token"])
    assert (
        client.post(
            "/api/v1/documents/upload",
            headers=maya_h,
            data={"title": "Maya ID", "doc_type": "Identity Proof"},
            files={"file": ("maya_id.pdf", make_pdf("Maya ID"), "application/pdf")},
        ).status_code
        == 201
    )

    # Admin workload shows 1 unassigned employee & 0 assigned to either HR
    stats_0 = client.get("/api/v1/admin/stats", headers=adm_h).json()
    wl_0 = stats_0["hr_workload"]
    assert wl_0["unassigned_employees"] == 1
    assert wl_0["unassigned_pending_documents"] == 1
    assert all(r["assigned_employees"] == 0 for r in wl_0["hr_representatives"])

    # HR cannot access /admin/users
    assert client.get("/api/v1/admin/users?role=HR", headers=hr1_h).status_code == 403

    # 1. Admin assigns Maya to HR1
    assign_res = client.put(
        f"/api/v1/employees/{emp['id']}",
        headers=adm_h,
        json={"hr_id": hr1["id"]},
    )
    assert assign_res.status_code == 200
    assert assign_res.json()["employee"]["hr_id"] == hr1["id"]
    assert assign_res.json()["employee"]["hr_name"] == "HR Clara"

    stats_1 = client.get("/api/v1/admin/stats", headers=adm_h).json()
    wl_1 = stats_1["hr_workload"]
    assert wl_1["unassigned_employees"] == 0
    hr1_row = next(r for r in wl_1["hr_representatives"] if r["id"] == hr1["id"])
    hr2_row = next(r for r in wl_1["hr_representatives"] if r["id"] == hr2["id"])
    assert hr1_row["assigned_employees"] == 1
    assert hr1_row["pending_documents"] == 1
    assert hr2_row["assigned_employees"] == 0
    assert len(client.get("/api/v1/employees", headers=hr1_h).json()["employees"]) == 1
    assert len(client.get("/api/v1/employees", headers=hr2_h).json()["employees"]) == 0

    # 2. Admin reassigns Maya from HR1 to HR2
    reassign_res = client.put(
        f"/api/v1/employees/{emp['id']}",
        headers=adm_h,
        json={"hr_id": hr2["id"]},
    )
    assert reassign_res.status_code == 200
    assert reassign_res.json()["employee"]["hr_id"] == hr2["id"]
    assert reassign_res.json()["employee"]["hr_name"] == "HR Devon"

    stats_2 = client.get("/api/v1/admin/stats", headers=adm_h).json()
    hr1_row_2 = next(r for r in stats_2["hr_workload"]["hr_representatives"] if r["id"] == hr1["id"])
    hr2_row_2 = next(r for r in stats_2["hr_workload"]["hr_representatives"] if r["id"] == hr2["id"])
    assert hr1_row_2["assigned_employees"] == 0
    assert hr1_row_2["pending_documents"] == 0
    assert hr2_row_2["assigned_employees"] == 1
    assert hr2_row_2["pending_documents"] == 1
    assert len(client.get("/api/v1/employees", headers=hr1_h).json()["employees"]) == 0
    assert len(client.get("/api/v1/employees", headers=hr2_h).json()["employees"]) == 1

    # 3. Admin unassigns Maya
    unassign_res = client.put(
        f"/api/v1/employees/{emp['id']}",
        headers=adm_h,
        json={"hr_id": ""},
    )
    assert unassign_res.status_code == 200
    assert unassign_res.json()["employee"]["hr_id"] is None
    assert unassign_res.json()["employee"]["hr_name"] == "Unassigned"

    stats_3 = client.get("/api/v1/admin/stats", headers=adm_h).json()
    assert stats_3["hr_workload"]["unassigned_employees"] == 1
    assert len(client.get("/api/v1/employees", headers=hr2_h).json()["employees"]) == 0
    assert len(client.get("/api/v1/employees?hr_id=unassigned", headers=adm_h).json()["employees"]) == 1
