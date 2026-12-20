"""End-to-end API, RBAC, onboarding checklist, document security, and workflow tests."""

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
os.environ["DATABASE_NAME"] = "intelligent_onboarding_test"
os.environ["JWT_SECRET"] = "test-secret-key-for-pytest-only-123456"
os.environ["ADMIN_EMAIL"] = "admin@example.com"
os.environ["ADMIN_PASSWORD"] = "AdminTest!2026"
os.environ["ADMIN_NAME"] = "Test Admin"
os.environ["UPLOAD_DIR"] = str(BACKEND_DIR / ".test_uploads")
os.environ["CHROMA_DIR"] = str(BACKEND_DIR / ".test_chroma")
os.environ["GROQ_API_KEY"] = ""

from app.config import get_settings

get_settings.cache_clear()

from app.main import app


@pytest.fixture(scope="module")
def client():
    os.environ["MONGODB_URI"] = ""
    os.environ["DATABASE_NAME"] = "intelligent_onboarding_test"
    os.environ["JWT_SECRET"] = "test-secret-key-for-pytest-only-123456"
    os.environ["ADMIN_EMAIL"] = "admin@example.com"
    os.environ["ADMIN_PASSWORD"] = "AdminTest!2026"
    os.environ["ADMIN_NAME"] = "Test Admin"
    os.environ["UPLOAD_DIR"] = str(BACKEND_DIR / ".test_uploads")
    os.environ["CHROMA_DIR"] = str(BACKEND_DIR / ".test_chroma")
    os.environ["GROQ_API_KEY"] = ""
    get_settings.cache_clear()
    with TestClient(app) as c:
        yield c


def login_as(client: TestClient, email: str, password: str) -> dict:
    res = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert res.status_code == 200, res.text
    return res.json()


def auth_headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_health_and_unauthenticated_rejection(client: TestClient):
    health = client.get("/api/v1/health")
    assert health.status_code == 200
    body = health.json()
    assert body["status"] == "ok"
    assert len(body["collections"]) == 9
    assert "policy_acknowledgements" in body["collections"]

    assert client.get("/api/v1/auth/me").status_code == 401
    assert client.get("/api/v1/admin/stats").status_code == 401
    assert client.get("/api/v1/employees").status_code == 401
    assert client.get("/api/v1/onboarding/my-tasks").status_code == 401
    assert client.get("/api/v1/documents").status_code == 401
    assert client.get("/api/v1/manager/employees").status_code == 401


def test_full_onboarding_and_document_workflows(client: TestClient):
    # Admin logs in & creates HR + 2 Managers
    admin_hdrs = auth_headers(login_as(client, "admin@example.com", "AdminTest!2026")["access_token"])

    assert (
        client.post(
            "/api/v1/admin/users",
            headers=admin_hdrs,
            json={
                "email": "rogue@example.com",
                "full_name": "Rogue Admin",
                "password": "Password123!",
                "role": "ADMIN",
            },
        ).status_code
        == 403
    )

    hr_res = client.post(
        "/api/v1/admin/users",
        headers=admin_hdrs,
        json={"email": "hr@example.com", "full_name": "Hannah HR", "password": "HrPassword!1", "role": "HR"},
    )
    assert hr_res.status_code == 201, hr_res.text

    mgr1_res = client.post(
        "/api/v1/admin/users",
        headers=admin_hdrs,
        json={"email": "mgr1@example.com", "full_name": "Marcus Manager", "password": "MgrPassword!1", "role": "MANAGER"},
    )
    assert mgr1_res.status_code == 201
    mgr1_id = mgr1_res.json()["user"]["id"]

    mgr2_res = client.post(
        "/api/v1/admin/users",
        headers=admin_hdrs,
        json={"email": "mgr2@example.com", "full_name": "Other Manager", "password": "MgrPassword!1", "role": "MANAGER"},
    )
    assert mgr2_res.status_code == 201

    hr_hdrs = auth_headers(login_as(client, "hr@example.com", "HrPassword!1")["access_token"])

    # 1. HR creates an employee WITHOUT initial_password -> generates setup token & 6 tasks
    emp_res = client.post(
        "/api/v1/employees",
        headers=hr_hdrs,
        json={
            "full_name": "Elena Employee",
            "email": "elena@example.com",
            "phone": "+1-555-0199",
            "department": "Engineering",
            "designation": "Backend Engineer",
            "joining_date": "2026-12-20",
            "location": "Remote",
            "manager_id": mgr1_id,
            "employment_status": "onboarding",
        },
    )
    assert emp_res.status_code == 201, emp_res.text
    emp_payload = emp_res.json()
    emp_id = emp_payload["employee"]["id"]
    assert emp_payload["tasks_generated"] == 6
    assert "password" not in emp_payload["employee"]
    assert "password_hash" not in emp_payload["employee"]
    setup_token = emp_payload["dev_setup_token"]

    # Duplicate email prevention
    dup_res = client.post(
        "/api/v1/employees",
        headers=hr_hdrs,
        json={
            "full_name": "Duplicate Elena",
            "email": "elena@example.com",
            "department": "Engineering",
            "designation": "Engineer",
            "joining_date": "2026-12-20",
        },
    )
    assert dup_res.status_code == 409

    # Search and edit employee via HR
    search_res = client.get("/api/v1/employees?search=elena", headers=hr_hdrs)
    assert search_res.status_code == 200
    assert len(search_res.json()["employees"]) == 1

    upd_emp = client.put(
        f"/api/v1/employees/{emp_id}",
        headers=hr_hdrs,
        json={"designation": "Senior Backend Engineer", "employment_status": "probation"},
    )
    assert upd_emp.status_code == 200
    assert upd_emp.json()["employee"]["designation"] == "Senior Backend Engineer"

    # 2. Employee activates account using setup token & logs in
    assert (
        client.post(
            "/api/v1/auth/login",
            json={"email": "elena@example.com", "password": "EmpPassword!1"},
        ).status_code
        == 401
    )

    setup_res = client.post(
        "/api/v1/auth/setup-password",
        json={"token": setup_token, "password": "EmpPassword!1"},
    )
    assert setup_res.status_code == 200, setup_res.text

    emp_hdrs = auth_headers(login_as(client, "elena@example.com", "EmpPassword!1")["access_token"])

    # Unauthorized role checks
    assert client.get("/api/v1/employees", headers=emp_hdrs).status_code == 403
    assert client.get("/api/v1/documents", headers=emp_hdrs).status_code == 403
    assert client.get("/api/v1/admin/stats", headers=emp_hdrs).status_code == 403

    # 3. Verify 6 auto-generated onboarding tasks exist
    my_tasks_res = client.get("/api/v1/onboarding/my-tasks", headers=emp_hdrs)
    assert my_tasks_res.status_code == 200
    tasks = my_tasks_res.json()["tasks"]
    titles = [t["title"] for t in tasks]
    assert titles == [
        "Complete personal information",
        "Upload identity proof",
        "Upload address proof",
        "Upload educational certificates",
        "Submit bank details",
        "Read and acknowledge company policies",
    ]

    # Security: Employee must NOT be able to mark HR-verified document task completed directly
    id_proof_task = next(t for t in tasks if t["title"] == "Upload identity proof")
    blocked_complete = client.put(
        f"/api/v1/onboarding/tasks/{id_proof_task['id']}",
        headers=emp_hdrs,
        json={"status": "completed"},
    )
    assert blocked_complete.status_code == 403

    # Employee updates personal info & completes non-document task -> progress increases from 0%
    pi_res = client.put(
        "/api/v1/employees/me/personal-info",
        headers=emp_hdrs,
        json={"address": "42 Park Lane", "emergency_contact": "Sam +1-555-0111"},
    )
    assert pi_res.status_code == 200

    personal_task = next(t for t in tasks if t["title"] == "Complete personal information")
    t_complete = client.put(
        f"/api/v1/onboarding/tasks/{personal_task['id']}",
        headers=emp_hdrs,
        json={"status": "completed", "submission_notes": "Updated profile"},
    )
    assert t_complete.status_code == 200
    assert t_complete.json()["onboarding_progress"] == 17  # 1/6 tasks

    # 4. File security validation: spoofed PDF magic bytes and path traversal rejected
    spoof_pdf = client.post(
        "/api/v1/documents/upload",
        headers=emp_hdrs,
        data={"title": "Fake PDF", "doc_type": "Identity Proof"},
        files={"file": ("id.pdf", b"NOT_A_REAL_PDF_HEADER", "application/pdf")},
    )
    assert spoof_pdf.status_code == 400

    traversal = client.post(
        "/api/v1/documents/upload",
        headers=emp_hdrs,
        data={"title": "Bad Path", "doc_type": "Identity Proof"},
        files={"file": ("../../etc/passwd.txt", b"hello", "text/plain")},
    )
    assert traversal.status_code == 400

    # 5. Employee uploads valid PDF document -> status pending, linked task becomes submitted
    pdf = pymupdf.open()
    pdf.new_page().insert_text((72, 72), "Valid Identity Proof PDF")
    valid_pdf_bytes = pdf.tobytes()
    pdf.close()

    up_res = client.post(
        "/api/v1/documents/upload",
        headers=emp_hdrs,
        data={"title": "Passport Copy", "doc_type": "Identity Proof"},
        files={"file": ("passport.pdf", valid_pdf_bytes, "application/pdf")},
    )
    assert up_res.status_code == 201, up_res.text
    doc_id = up_res.json()["document"]["id"]
    assert up_res.json()["document"]["status"] == "pending"

    # Linked task should now be 'submitted'
    tasks_after_up = client.get("/api/v1/onboarding/my-tasks", headers=emp_hdrs).json()["tasks"]
    id_task_after = next(t for t in tasks_after_up if t["title"] == "Upload identity proof")
    assert id_task_after["status"] == "submitted"

    # 6. HR views and downloads submitted document
    hr_docs = client.get("/api/v1/documents", headers=hr_hdrs).json()["documents"]
    assert any(d["id"] == doc_id for d in hr_docs)
    dl_res = client.get(f"/api/v1/documents/{doc_id}/download", headers=hr_hdrs)
    assert dl_res.status_code == 200
    assert dl_res.content.startswith(b"%PDF-")

    # 7. Reject without reason -> 422; reject with reason -> rejected; re-upload -> pending; approve -> approved + task completed
    assert (
        client.put(
            f"/api/v1/documents/{doc_id}/verify",
            headers=hr_hdrs,
            json={"status": "rejected", "reason": ""},
        ).status_code
        == 422
    )

    rej_res = client.put(
        f"/api/v1/documents/{doc_id}/verify",
        headers=hr_hdrs,
        json={"status": "rejected", "reason": "Image blurry, please re-upload"},
    )
    assert rej_res.status_code == 200
    assert rej_res.json()["document"]["status"] == "rejected"

    reup_res = client.post(
        "/api/v1/documents/upload",
        headers=emp_hdrs,
        data={
            "title": "Passport Copy Clear",
            "doc_type": "Identity Proof",
            "replace_document_id": doc_id,
        },
        files={"file": ("passport_v2.pdf", valid_pdf_bytes, "application/pdf")},
    )
    assert reup_res.status_code == 201
    assert reup_res.json()["document"]["status"] == "pending"

    app_res = client.put(
        f"/api/v1/documents/{doc_id}/verify",
        headers=hr_hdrs,
        json={"status": "approved", "reason": "Verified clearly"},
    )
    assert app_res.status_code == 200
    assert app_res.json()["document"]["status"] == "approved"

    # 8. Employee sees approved status, 33% progress (2/6 tasks), and notifications
    my_docs = client.get("/api/v1/documents/my-documents", headers=emp_hdrs).json()["documents"]
    assert my_docs[0]["status"] == "approved"

    dash = client.get("/api/v1/employee/dashboard", headers=emp_hdrs).json()
    assert dash["employee"]["onboarding_progress"] == 33

    notifs = client.get("/api/v1/notifications", headers=emp_hdrs).json()["notifications"]
    assert len(notifs) >= 2
    mark_res = client.put(f"/api/v1/notifications/{notifs[0]['id']}/read", headers=emp_hdrs)
    assert mark_res.status_code == 200

    # 9. Manager views assigned employee progress; unassigned manager denied 403
    mgr1_hdrs = auth_headers(login_as(client, "mgr1@example.com", "MgrPassword!1")["access_token"])
    mgr2_hdrs = auth_headers(login_as(client, "mgr2@example.com", "MgrPassword!1")["access_token"])

    mgr1_emps = client.get("/api/v1/manager/employees", headers=mgr1_hdrs).json()["employees"]
    assert len(mgr1_emps) == 1
    assert mgr1_emps[0]["onboarding_progress"] == 33
    assert mgr1_emps[0]["document_stats"]["verification_progress"] == 100
    assert client.get(f"/api/v1/employees/{emp_id}", headers=mgr1_hdrs).status_code == 200

    assert client.get("/api/v1/manager/employees", headers=mgr2_hdrs).json()["employees"] == []
    assert client.get(f"/api/v1/employees/{emp_id}", headers=mgr2_hdrs).status_code == 403
    assert client.get(f"/api/v1/onboarding/{emp_id}/tasks", headers=mgr2_hdrs).status_code == 403

    # 10. Additional RBAC, file size/extension, notification deduplication & Phase 1 AI compatibility checks
    # Bad extension rejected (400) and >5MB rejected (400)
    assert (
        client.post(
            "/api/v1/documents/upload",
            headers=emp_hdrs,
            data={"title": "Exe File", "doc_type": "Identity Proof"},
            files={"file": ("script.exe", b"MZ123", "application/octet-stream")},
        ).status_code
        == 400
    )
    assert (
        client.post(
            "/api/v1/documents/upload",
            headers=emp_hdrs,
            data={"title": "Huge PDF", "doc_type": "Identity Proof"},
            files={"file": ("huge.pdf", b"%PDF-1.4 " + (b"0" * (5 * 1024 * 1024 + 10)), "application/pdf")},
        ).status_code
        == 400
    )

    # Admin can access /api/v1/employees and /api/v1/documents
    assert client.get("/api/v1/employees", headers=admin_hdrs).status_code == 200
    assert client.get("/api/v1/documents", headers=admin_hdrs).status_code == 200
    assert client.get("/api/v1/employees/managers", headers=admin_hdrs).status_code == 200

    # Notification deduplication: calling my-tasks twice does not duplicate deadline notifications
    notif_count_before = len(client.get("/api/v1/notifications", headers=emp_hdrs).json()["notifications"])
    assert client.get("/api/v1/onboarding/my-tasks", headers=emp_hdrs).status_code == 200
    assert client.get("/api/v1/onboarding/my-tasks", headers=emp_hdrs).status_code == 200
    notif_count_after = len(client.get("/api/v1/notifications", headers=emp_hdrs).json()["notifications"])
    assert notif_count_after == notif_count_before

    # Phase 1 policy upload + AI assistant query still work
    pol_pdf = pymupdf.open()
    pol_pdf.new_page().insert_text((72, 72), "Company PTO Policy: 20 PTO days per year.")
    pol_bytes = pol_pdf.tobytes()
    pol_pdf.close()
    assert (
        client.post(
            "/api/v1/hr/policies/upload-pdf",
            headers=hr_hdrs,
            data={"title": "PTO Policy", "category": "Leave"},
            files={"file": ("pto.pdf", pol_bytes, "application/pdf")},
        ).status_code
        == 201
    )
    ai_res = client.post("/api/v1/ai/chat", headers=emp_hdrs, json={"message": "What is the PTO policy?"})
    assert ai_res.status_code == 200
    assert "PTO" in ai_res.json()["reply"]
