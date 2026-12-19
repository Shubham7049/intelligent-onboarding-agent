"""Complete 18-step MVP demonstration workflow & security audit pytest suite."""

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

from app.config import get_settings
from app.main import app


@pytest.fixture(scope="module")
def client():
    os.environ["MONGODB_URI"] = ""
    os.environ["DATABASE_NAME"] = "intelligent_onboarding_mvp_e2e"
    os.environ["JWT_SECRET"] = "mvp-e2e-verification-secret-key-123456"
    os.environ["ADMIN_EMAIL"] = "admin@mvpdemo.com"
    os.environ["ADMIN_PASSWORD"] = "AdminMvp!2026"
    os.environ["ADMIN_NAME"] = "MVP Admin"
    os.environ["UPLOAD_DIR"] = str(BACKEND_DIR / ".test_mvp_uploads")
    os.environ["CHROMA_DIR"] = str(BACKEND_DIR / ".test_mvp_chroma")
    os.environ["GROQ_API_KEY"] = ""
    get_settings.cache_clear()
    with TestClient(app) as c:
        yield c


def _login(client: TestClient, email: str, password: str) -> dict[str, Any]:
    res = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert res.status_code == 200, res.text
    return res.json()


def _hdr(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _pdf_bytes(text: str) -> bytes:
    pdf = pymupdf.open()
    page = pdf.new_page()
    page.insert_textbox(pymupdf.Rect(50, 50, 545, 750), text, fontsize=11)
    raw = pdf.tobytes()
    pdf.close()
    return raw


def test_complete_18_step_mvp_workflow_and_security_audit(client: TestClient):
    # 1. Admin logs in
    admin_login = _login(client, "admin@mvpdemo.com", "AdminMvp!2026")
    admin_h = _hdr(admin_login["access_token"])
    assert admin_login["user"]["role"] == "ADMIN"

    # 2. Admin creates an HR account
    hr_create = client.post(
        "/api/v1/admin/users",
        headers=admin_h,
        json={"email": "hr@mvpdemo.com", "full_name": "Priya HR", "password": "HrMvp!2026", "role": "HR"},
    )
    assert hr_create.status_code == 201, hr_create.text

    # 3. Admin creates a Manager account
    mgr_create = client.post(
        "/api/v1/admin/users",
        headers=admin_h,
        json={"email": "mgr@mvpdemo.com", "full_name": "Alex Manager", "password": "MgrMvp!2026", "role": "MANAGER"},
    )
    assert mgr_create.status_code == 201, mgr_create.text
    mgr_id = mgr_create.json()["user"]["id"]

    # 4. HR logs in
    hr_h = _hdr(_login(client, "hr@mvpdemo.com", "HrMvp!2026")["access_token"])

    # 5 & 6. HR creates a new employee -> employee account & 6 onboarding tasks generated
    emp_res = client.post(
        "/api/v1/employees",
        headers=hr_h,
        json={
            "full_name": "Jordan Patel",
            "email": "jordan@mvpdemo.com",
            "phone": "+1-555-0123",
            "department": "Engineering",
            "designation": "Software Engineer",
            "joining_date": "2026-12-22",
            "manager_id": mgr_id,
            "employment_status": "onboarding",
        },
    )
    assert emp_res.status_code == 201, emp_res.text
    emp_data = emp_res.json()
    emp_id = emp_data["employee"]["id"]
    assert emp_data["tasks_generated"] == 6
    setup_token = emp_data["dev_setup_token"]

    # Activate & 7. Employee logs in
    assert (
        client.post(
            "/api/v1/auth/setup-password",
            json={"token": setup_token, "password": "JordanMvp!2026"},
        ).status_code
        == 200
    )
    emp_h = _hdr(_login(client, "jordan@mvpdemo.com", "JordanMvp!2026")["access_token"])

    # 8. Employee uploads identity proof
    up_doc = client.post(
        "/api/v1/documents/upload",
        headers=emp_h,
        data={"title": "Passport ID", "doc_type": "Identity Proof"},
        files={"file": ("passport.pdf", _pdf_bytes("Passport ID #12345"), "application/pdf")},
    )
    assert up_doc.status_code == 201, up_doc.text
    doc_id = up_doc.json()["document"]["id"]
    assert up_doc.json()["document"]["status"] == "pending"

    # 9. HR logs in and verifies the document
    assert client.get(f"/api/v1/documents/{doc_id}/download", headers=hr_h).status_code == 200
    verify_res = client.put(
        f"/api/v1/documents/{doc_id}/verify",
        headers=hr_h,
        json={"status": "approved", "reason": "Identity verified"},
    )
    assert verify_res.status_code == 200
    assert verify_res.json()["document"]["status"] == "approved"

    # 10. Employee sees the approved document status
    my_docs = client.get("/api/v1/documents/my-documents", headers=emp_h).json()["documents"]
    assert len(my_docs) == 1
    assert my_docs[0]["status"] == "approved"

    # 11. Manager logs in and views assigned employee progress
    mgr_h = _hdr(_login(client, "mgr@mvpdemo.com", "MgrMvp!2026")["access_token"])
    mgr_emps = client.get("/api/v1/manager/employees", headers=mgr_h).json()["employees"]
    assert len(mgr_emps) == 1
    assert mgr_emps[0]["id"] == emp_id
    assert mgr_emps[0]["onboarding_progress"] == 17  # 1/6 tasks completed

    # 12 & 13. Employee asks AI assistant about onboarding progress -> tool invoked
    ask_prog = client.post(
        "/api/v1/agent/chat",
        headers=emp_h,
        json={"message": "What is my onboarding status and progress?"},
    )
    assert ask_prog.status_code == 200, ask_prog.text
    assert "get_onboarding_status" in ask_prog.json()["tools_used"]
    assert "17%" in ask_prog.json()["reply"]

    # 14. HR uploads a company policy PDF
    pol_up = client.post(
        "/api/v1/hr/policies/upload-pdf",
        headers=hr_h,
        data={"title": "Remote Equipment & PTO Policy", "category": "Workplace", "is_published": "true"},
        files={
            "file": (
                "remote_policy.pdf",
                _pdf_bytes("Remote Equipment & PTO Policy: New hires receive a $900 ergonomic equipment stipend and 20 PTO days."),
                "application/pdf",
            )
        },
    )
    assert pol_up.status_code == 201, pol_up.text
    assert pol_up.json()["chunks_indexed"] >= 1

    # 15, 16, 17. Employee asks policy question -> RAG retrieves content + answer includes source
    ask_pol = client.post(
        "/api/v1/agent/chat",
        headers=emp_h,
        json={"message": "What is the remote equipment stipend and PTO policy?"},
    )
    assert ask_pol.status_code == 200, ask_pol.text
    pol_body = ask_pol.json()
    assert "get_company_policies" in pol_body["tools_used"]
    assert "$900 ergonomic equipment stipend" in pol_body["reply"]
    assert any(s["title"] == "Remote Equipment & PTO Policy" for s in pol_body["sources"])

    # 18. Notifications reflect important workflow events (tasks assigned, doc approved)
    emp_notifs = client.get("/api/v1/notifications", headers=emp_h).json()["notifications"]
    emp_notif_titles = [n["title"] for n in emp_notifs]
    assert "New Onboarding Tasks Assigned" in emp_notif_titles
    assert "Document Approved" in emp_notif_titles

    hr_notifs = client.get("/api/v1/notifications", headers=hr_h).json()["notifications"]
    assert any(n["title"] == "Document Submitted" for n in hr_notifs)

    # Security audit checks:
    # - Invalid JWT rejected (401)
    assert client.get("/api/v1/auth/me", headers=_hdr("invalid.jwt.token")).status_code == 401
    # - Spoofed policy PDF rejected (400)
    assert (
        client.post(
            "/api/v1/hr/policies/upload-pdf",
            headers=hr_h,
            data={"title": "Fake Policy", "category": "General"},
            files={"file": ("fake.pdf", b"not-a-pdf", "application/pdf")},
        ).status_code
        == 400
    )
    # - Audit logs recorded sensitive actions
    stats = client.get("/api/v1/admin/stats", headers=admin_h).json()
    actions = {log["action"] for log in stats["recent_audit_logs"]}
    assert "AGENT_CHAT" in actions
    assert "HR_UPLOAD_POLICY_PDF" in actions
    assert "VERIFY_DOCUMENT" in actions
