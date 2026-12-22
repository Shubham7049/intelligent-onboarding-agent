"""Tests for the improved Admin/HR Employee Detail View backend data, statistics, policy disambiguation, audit logs, and RBAC."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any

import pymupdf
import pytest
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

os.environ["MONGODB_URI"] = ""
os.environ["DATABASE_NAME"] = "intelligent_onboarding_detail_view_test"
os.environ["JWT_SECRET"] = "test-secret-key-for-detail-view-pytest-123456"
os.environ["ADMIN_EMAIL"] = "admin.detail@example.com"
os.environ["ADMIN_PASSWORD"] = "AdminTest!2026"
os.environ["ADMIN_NAME"] = "Detail Admin"
os.environ["UPLOAD_DIR"] = str(BACKEND_DIR / ".test_uploads_detail")
os.environ["CHROMA_DIR"] = str(BACKEND_DIR / ".test_chroma_detail")
os.environ["GROQ_API_KEY"] = ""

from app.config import get_settings

get_settings.cache_clear()

from app.main import app


@pytest.fixture(scope="module")
def client():
    os.environ["MONGODB_URI"] = ""
    os.environ["DATABASE_NAME"] = "intelligent_onboarding_detail_view_test"
    os.environ["JWT_SECRET"] = "test-secret-key-for-detail-view-pytest-123456"
    os.environ["ADMIN_EMAIL"] = "admin.detail@example.com"
    os.environ["ADMIN_PASSWORD"] = "AdminTest!2026"
    os.environ["ADMIN_NAME"] = "Detail Admin"
    os.environ["UPLOAD_DIR"] = str(BACKEND_DIR / ".test_uploads_detail")
    os.environ["CHROMA_DIR"] = str(BACKEND_DIR / ".test_chroma_detail")
    os.environ["GROQ_API_KEY"] = ""
    get_settings.cache_clear()
    with TestClient(app) as c:
        yield c


def login_as(client: TestClient, email: str, password: str) -> dict[str, Any]:
    res = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert res.status_code == 200, res.text
    return res.json()


def hdrs(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def make_pdf(text: str) -> bytes:
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 72), text)
    return doc.tobytes()


def test_employee_detail_view_statistics_policies_audit_and_rbac(client: TestClient):
    adm_h = hdrs(login_as(client, "admin.detail@example.com", "AdminTest!2026")["access_token"])

    hr1 = client.post(
        "/api/v1/admin/users",
        headers=adm_h,
        json={"email": "hr1.dv@example.com", "full_name": "HR One", "role": "HR", "password": "HrPass!2026"},
    ).json()["user"]
    hr2 = client.post(
        "/api/v1/admin/users",
        headers=adm_h,
        json={"email": "hr2.dv@example.com", "full_name": "HR Two", "role": "HR", "password": "HrPass!2026"},
    ).json()["user"]
    mgr = client.post(
        "/api/v1/admin/users",
        headers=adm_h,
        json={"email": "mgr.dv@example.com", "full_name": "Manager One", "role": "MANAGER", "password": "MgrPass!2026"},
    ).json()["user"]

    hr1_h = hdrs(login_as(client, "hr1.dv@example.com", "HrPass!2026")["access_token"])
    hr2_h = hdrs(login_as(client, "hr2.dv@example.com", "HrPass!2026")["access_token"])
    mgr_h = hdrs(login_as(client, "mgr.dv@example.com", "MgrPass!2026")["access_token"])

    # Create two distinct published policies sharing title "Leave" (mimicking distinct DB entries)
    pol1 = client.post(
        "/api/v1/hr/policies",
        headers=hr1_h,
        json={
            "title": "Leave",
            "category": "HR Policy",
            "content": "Standard annual leave policy for full-time staff.",
            "is_published": True,
        },
    ).json()["policy"]
    pol2 = client.post(
        "/api/v1/hr/policies",
        headers=hr1_h,
        json={
            "title": "Leave",
            "category": "Regional Addendum",
            "content": "Regional statutory leave addendum for engineers.",
            "is_published": True,
        },
    ).json()["policy"]
    assert pol1["id"] != pol2["id"]

    # Admin creates employee without HR, then assigns to HR1
    emp = client.post(
        "/api/v1/employees",
        headers=adm_h,
        json={
            "full_name": "Nikhil Rao",
            "email": "nikhil.dv@example.com",
            "department": "Engineering",
            "designation": "Staff Engineer",
            "joining_date": "2026-12-28",
            "location": "Bengaluru",
            "manager_id": mgr["id"],
            "initial_password": "EmpPass!2026",
        },
    ).json()["employee"]

    assert (
        client.put(f"/api/v1/employees/{emp['id']}", headers=adm_h, json={"hr_id": hr1["id"]}).status_code
        == 200
    )

    emp_h = hdrs(login_as(client, "nikhil.dv@example.com", "EmpPass!2026")["access_token"])

    # Employee submits bank details, acknowledges one policy, uploads two docs (one approved, one pending)
    assert (
        client.put(
            "/api/v1/employees/me/bank-details",
            headers=emp_h,
            json={
                "account_holder_name": "Nikhil Rao",
                "bank_name": "HDFC Bank",
                "account_number": "12345678901234",
                "confirm_account_number": "12345678901234",
                "ifsc_code": "HDFC0001234",
                "account_type": "savings",
                "branch_name": "Indiranagar",
            },
        ).status_code
        == 200
    )
    assert (
        client.post(
            "/api/v1/employee/policies/acknowledge",
            headers=emp_h,
            json={"policy_id": pol1["id"], "acknowledged": True},
        ).status_code
        == 200
    )

    doc_id = client.post(
        "/api/v1/documents/upload",
        headers=emp_h,
        data={"title": "Nikhil Passport", "doc_type": "Identity Proof"},
        files={"file": ("passport.pdf", make_pdf("Passport"), "application/pdf")},
    ).json()["document"]["id"]
    client.post(
        "/api/v1/documents/upload",
        headers=emp_h,
        data={"title": "Address Utility Bill", "doc_type": "Address Proof"},
        files={"file": ("bill.pdf", make_pdf("Bill"), "application/pdf")},
    )
    assert (
        client.put(
            f"/api/v1/documents/{doc_id}/verify",
            headers=hr1_h,
            json={"status": "approved", "review_notes": "Clear passport scan"},
        ).status_code
        == 200
    )

    # Admin fetches enriched detail view
    detail_res = client.get(f"/api/v1/employees/{emp['id']}", headers=adm_h)
    assert detail_res.status_code == 200
    detail = detail_res.json()

    # 1. Overview & Bank masking
    assert detail["employee"]["hr_id"] == hr1["id"]
    assert detail["employee"]["hr_name"] == "HR One"
    assert detail["employee"]["location"] == "Bengaluru"
    assert detail["employee"]["bank_details"]["account_number_masked"] == "XXXXXXXXXX1234"
    assert "12345678901234" not in str(detail)

    # 2. Exact backend statistics (Submit bank details + approved Identity Proof => 2/6 completed => 33%)
    stats = detail["statistics"]
    assert stats["total_tasks"] == 6
    assert stats["completed_tasks"] == 2
    assert stats["submitted_tasks"] == 1
    assert detail["employee"]["onboarding_progress"] == 33
    assert stats["total_documents"] == 2
    assert stats["documents_approved"] == 1
    assert stats["documents_pending"] == 1
    assert stats["documents_rejected"] == 0
    assert stats["policies_total"] == 2
    assert stats["policies_acknowledged"] == 1
    assert stats["policies_pending"] == 1

    # Admin updates a task status -> progress & audit history reflect update
    pending_task = next(t for t in detail["tasks"] if t["status"] == "pending")
    assert (
        client.put(
            f"/api/v1/onboarding/tasks/{pending_task['id']}",
            headers=adm_h,
            json={"status": "completed"},
        ).status_code
        == 200
    )
    detail_after = client.get(f"/api/v1/employees/{emp['id']}", headers=adm_h).json()
    assert detail_after["statistics"]["completed_tasks"] == 3
    assert detail_after["employee"]["onboarding_progress"] == 50
    detail = detail_after

    # 3. Policies preserve both distinct records, expose metadata, and sort pending first
    pol_acks = detail["policy_acknowledgements"]
    assert len(pol_acks) == 2
    assert pol_acks[0]["acknowledged"] is False
    assert pol_acks[0]["policy_id"] == pol2["id"]
    assert pol_acks[0]["category"] == "Regional Addendum"
    assert pol_acks[1]["acknowledged"] is True
    assert pol_acks[1]["policy_id"] == pol1["id"]
    assert pol_acks[1]["acknowledged_at"] is not None

    # 4. Audit logs capture key employee lifecycle actions
    actions = {entry["action"] for entry in detail["audit_logs"]}
    assert "CREATE_EMPLOYEE" in actions
    assert "UPDATE_EMPLOYEE" in actions
    assert "EMPLOYEE_SUBMIT_BANK_DETAILS" in actions
    assert "EMPLOYEE_UPLOAD_DOCUMENT" in actions
    assert "VERIFY_DOCUMENT" in actions
    assert "UPDATE_ONBOARDING_TASK" in actions
    assert "EMPLOYEE_ACKNOWLEDGE_POLICY" in actions

    # 5. RBAC enforcement: HR1 allowed, HR2 denied, Manager gets team-safe view without bank/audit logs, Employee has no audit_logs
    assert client.get(f"/api/v1/employees/{emp['id']}", headers=hr1_h).status_code == 200
    assert client.get(f"/api/v1/employees/{emp['id']}", headers=hr2_h).status_code == 403

    mgr_detail = client.get(f"/api/v1/employees/{emp['id']}", headers=mgr_h).json()
    assert "audit_logs" not in mgr_detail
    assert "bank_details" not in mgr_detail["employee"]

    emp_detail = client.get(f"/api/v1/employees/{emp['id']}", headers=emp_h).json()
    assert "audit_logs" not in emp_detail
