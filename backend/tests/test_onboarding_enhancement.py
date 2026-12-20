"""Comprehensive tests for Enhanced Employee Onboarding Checklist, Bank Details, Multi-Doc Verification, Policy Acknowledgements, Notifications, and Confidentiality RBAC."""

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
os.environ["DATABASE_NAME"] = "intelligent_onboarding_enhancement_test"
os.environ["JWT_SECRET"] = "test-secret-key-for-pytest-only-123456"
os.environ["ADMIN_EMAIL"] = "admin.enh@example.com"
os.environ["ADMIN_PASSWORD"] = "AdminTest!2026"
os.environ["ADMIN_NAME"] = "Enhancement Admin"
os.environ["UPLOAD_DIR"] = str(BACKEND_DIR / ".test_uploads_enh")
os.environ["CHROMA_DIR"] = str(BACKEND_DIR / ".test_chroma_enh")
os.environ["GROQ_API_KEY"] = ""

from app.config import get_settings

get_settings.cache_clear()

from app.main import app


@pytest.fixture(scope="module")
def client():
    os.environ["MONGODB_URI"] = ""
    os.environ["DATABASE_NAME"] = "intelligent_onboarding_enhancement_test"
    os.environ["JWT_SECRET"] = "test-secret-key-for-pytest-only-123456"
    os.environ["ADMIN_EMAIL"] = "admin.enh@example.com"
    os.environ["ADMIN_PASSWORD"] = "AdminTest!2026"
    os.environ["ADMIN_NAME"] = "Enhancement Admin"
    os.environ["UPLOAD_DIR"] = str(BACKEND_DIR / ".test_uploads_enh")
    os.environ["CHROMA_DIR"] = str(BACKEND_DIR / ".test_chroma_enh")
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


def make_pdf_bytes(text: str) -> bytes:
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 72), text)
    return doc.tobytes()


def test_enhanced_onboarding_checklist_end_to_end(client: TestClient):
    admin_tok = login_as(client, "admin.enh@example.com", "AdminTest!2026")["access_token"]

    # Create HR & Manager
    hr_res = client.post(
        "/api/v1/admin/users",
        headers=hdrs(admin_tok),
        json={"email": "hr.enh@example.com", "full_name": "HR Reviewer", "role": "HR", "password": "HrPass!2026"},
    )
    assert hr_res.status_code == 201
    hr_tok = login_as(client, "hr.enh@example.com", "HrPass!2026")["access_token"]

    mgr_res = client.post(
        "/api/v1/admin/users",
        headers=hdrs(admin_tok),
        json={"email": "mgr.enh@example.com", "full_name": "Team Manager", "role": "MANAGER", "password": "MgrPass!2026"},
    )
    assert mgr_res.status_code == 201
    mgr_id = mgr_res.json()["user"]["id"]
    mgr_tok = login_as(client, "mgr.enh@example.com", "MgrPass!2026")["access_token"]

    # HR publishes a company policy
    pol_res = client.post(
        "/api/v1/hr/policies",
        headers=hdrs(hr_tok),
        json={
            "title": "Code of Conduct & Leave Policy",
            "category": "Compliance",
            "content": "Employees receive 20 days annual PTO and must uphold confidentiality standards.",
            "version": 2,
            "is_published": True,
        },
    )
    assert pol_res.status_code == 201
    policy_id = pol_res.json()["policy"]["id"]
    assert pol_res.json()["policy"]["version"] == 2

    # HR creates employee
    emp_res = client.post(
        "/api/v1/employees",
        headers=hdrs(hr_tok),
        json={
            "full_name": "Neha Kapoor",
            "email": "neha.kapoor@example.com",
            "phone": "+91-9876543210",
            "department": "Engineering",
            "designation": "Backend Engineer",
            "joining_date": "2026-12-28",
            "manager_id": mgr_id,
            "initial_password": "NehaPass!2026",
        },
    )
    assert emp_res.status_code == 201
    emp_id = emp_res.json()["employee"]["id"]
    emp_tok = login_as(client, "neha.kapoor@example.com", "NehaPass!2026")["access_token"]

    tasks = client.get("/api/v1/onboarding/my-tasks", headers=hdrs(emp_tok)).json()["tasks"]
    assert len(tasks) == 6
    by_type = {t["task_type"]: t for t in tasks}

    # Verify employee cannot bypass bank or policy task completion directly
    assert (
        client.put(
            f"/api/v1/onboarding/tasks/{by_type['bank_details']['id']}",
            headers=hdrs(emp_tok),
            json={"status": "completed"},
        ).status_code
        == 403
    )
    assert (
        client.put(
            f"/api/v1/onboarding/tasks/{by_type['policy_ack']['id']}",
            headers=hdrs(emp_tok),
            json={"status": "completed"},
        ).status_code
        == 403
    )

    # 1. Complete Personal Information
    pi_res = client.put(
        "/api/v1/employees/me/personal-info",
        headers=hdrs(emp_tok),
        json={
            "full_name": "Neha Kapoor",
            "personal_email": "neha.personal@gmail.com",
            "phone": "+91-9876543210",
            "date_of_birth": "1997-04-12",
            "current_address": "42 Indiranagar, Bengaluru",
            "permanent_address": "18 Civil Lines, Jaipur",
            "emergency_contact_name": "Rajesh Kapoor",
            "emergency_contact_relationship": "Father",
            "emergency_contact_phone": "+91-9988776655",
            "submission_notes": "Verified current & permanent addresses.",
        },
    )
    assert pi_res.status_code == 200, pi_res.text
    assert pi_res.json()["task"]["status"] == "completed"
    assert pi_res.json()["task"]["submission_notes"] == "Verified current & permanent addresses."

    # 2. Submit Bank Details (validation + masking + optional cancelled cheque)
    bad_mismatch = client.put(
        "/api/v1/employees/me/bank-details",
        headers=hdrs(emp_tok),
        json={
            "account_holder_name": "Neha Kapoor",
            "bank_name": "HDFC Bank",
            "account_number": "123456789012",
            "confirm_account_number": "123456789999",
            "ifsc_code": "HDFC0001234",
            "account_type": "savings",
            "branch_name": "Indiranagar",
        },
    )
    assert bad_mismatch.status_code == 422

    bad_ifsc = client.put(
        "/api/v1/employees/me/bank-details",
        headers=hdrs(emp_tok),
        json={
            "account_holder_name": "Neha Kapoor",
            "bank_name": "HDFC Bank",
            "account_number": "123456789012",
            "confirm_account_number": "123456789012",
            "ifsc_code": "INVALID",
            "account_type": "savings",
            "branch_name": "Indiranagar",
        },
    )
    assert bad_ifsc.status_code == 422

    raw_acct = "50100998877661"
    bank_res = client.put(
        "/api/v1/employees/me/bank-details",
        headers=hdrs(emp_tok),
        json={
            "account_holder_name": "Neha Kapoor",
            "bank_name": "HDFC Bank",
            "account_number": raw_acct,
            "confirm_account_number": raw_acct,
            "ifsc_code": "hdfc0001234",
            "account_type": "salary",
            "branch_name": "Indiranagar Branch",
            "submission_notes": "Salary account details for payroll.",
        },
    )
    assert bank_res.status_code == 200, bank_res.text
    emp_payload = bank_res.json()["employee"]
    assert raw_acct not in str(bank_res.json())
    assert emp_payload["bank_account_last4"] == "7661"
    assert emp_payload["bank_details"]["account_number_masked"].endswith("7661")
    assert "account_number_hash" not in emp_payload["bank_details"]
    assert bank_res.json()["task"]["status"] == "completed"

    # Optional Cancelled Cheque upload puts bank task back to submitted until HR verifies proof
    cheque_up = client.post(
        "/api/v1/documents/upload",
        headers=hdrs(emp_tok),
        data={
            "title": "HDFC Cancelled Cheque",
            "doc_type": "Bank Details",
            "submission_notes": "Cancelled cheque copy attached.",
        },
        files={"file": ("cheque.pdf", make_pdf_bytes("Cancelled Cheque 7661"), "application/pdf")},
    )
    assert cheque_up.status_code == 201
    cheque_id = cheque_up.json()["document"]["id"]
    tasks_after_cheque = client.get("/api/v1/onboarding/my-tasks", headers=hdrs(emp_tok)).json()["tasks"]
    assert next(t for t in tasks_after_cheque if t["task_type"] == "bank_details")["status"] == "submitted"
    assert (
        client.put(
            f"/api/v1/documents/{cheque_id}/verify",
            headers=hdrs(hr_tok),
            json={"status": "approved", "review_notes": "Matched IFSC & last4"},
        ).status_code
        == 200
    )
    tasks_after_cheque_ok = client.get("/api/v1/onboarding/my-tasks", headers=hdrs(emp_tok)).json()["tasks"]
    assert next(t for t in tasks_after_cheque_ok if t["task_type"] == "bank_details")["status"] == "completed"

    # 3 & 4. Identity & Address Proof
    for dtype, fname in [("Identity Proof", "passport.pdf"), ("Address Proof", "lease.pdf")]:
        up = client.post(
            "/api/v1/documents/upload",
            headers=hdrs(emp_tok),
            data={"title": dtype, "doc_type": dtype, "submission_notes": f"Uploaded {dtype}"},
            files={"file": (fname, make_pdf_bytes(dtype), "application/pdf")},
        )
        assert up.status_code == 201
        did = up.json()["document"]["id"]
        assert (
            client.put(
                f"/api/v1/documents/{did}/verify",
                headers=hdrs(hr_tok),
                json={"status": "approved", "review_notes": "Verified"},
            ).status_code
            == 200
        )

    # 5. Multiple Educational Certificates -> individual verification
    cert1 = client.post(
        "/api/v1/documents/upload",
        headers=hdrs(emp_tok),
        data={
            "title": "B.Tech Degree Certificate",
            "doc_type": "Educational Certificates",
            "submission_notes": "Original convocation degree",
        },
        files={"file": ("btech.pdf", make_pdf_bytes("BTech Degree"), "application/pdf")},
    ).json()["document"]["id"]
    cert2 = client.post(
        "/api/v1/documents/upload",
        headers=hdrs(emp_tok),
        data={
            "title": "Final Semester Marksheet",
            "doc_type": "Educational Certificates",
            "submission_notes": "8th semester marksheet",
        },
        files={"file": ("marksheet.pdf", make_pdf_bytes("Marksheet"), "application/pdf")},
    ).json()["document"]["id"]

    # Approving only cert1 keeps Educational Certificates task in 'submitted'
    assert (
        client.put(
            f"/api/v1/documents/{cert1}/verify",
            headers=hdrs(hr_tok),
            json={"status": "approved", "review_notes": "Degree clear"},
        ).status_code
        == 200
    )
    edu_task = next(
        t
        for t in client.get("/api/v1/onboarding/my-tasks", headers=hdrs(emp_tok)).json()["tasks"]
        if t["doc_type"] == "Educational Certificates"
    )
    assert edu_task["status"] == "submitted"

    # Rejecting cert2 transitions task to 'rejected' with reason
    assert (
        client.put(
            f"/api/v1/documents/{cert2}/verify",
            headers=hdrs(hr_tok),
            json={"status": "rejected", "reason": "Seal cropped at bottom"},
        ).status_code
        == 200
    )
    edu_task = next(
        t
        for t in client.get("/api/v1/onboarding/my-tasks", headers=hdrs(emp_tok)).json()["tasks"]
        if t["doc_type"] == "Educational Certificates"
    )
    assert edu_task["status"] == "rejected"
    assert "Seal cropped at bottom" in edu_task["rejection_reason"]

    # Re-upload cert2 -> 'submitted', then approve -> 'completed'
    reup = client.post(
        "/api/v1/documents/upload",
        headers=hdrs(emp_tok),
        data={
            "title": "Final Semester Marksheet (Full Scan)",
            "doc_type": "Educational Certificates",
            "replace_document_id": cert2,
            "submission_notes": "Full page with seal included",
        },
        files={"file": ("marksheet_full.pdf", make_pdf_bytes("Marksheet full"), "application/pdf")},
    )
    assert reup.status_code == 201
    assert (
        client.put(
            f"/api/v1/documents/{cert2}/verify",
            headers=hdrs(hr_tok),
            json={"status": "approved", "review_notes": "All clear now"},
        ).status_code
        == 200
    )
    edu_task = next(
        t
        for t in client.get("/api/v1/onboarding/my-tasks", headers=hdrs(emp_tok)).json()["tasks"]
        if t["doc_type"] == "Educational Certificates"
    )
    assert edu_task["status"] == "completed"

    # 6. Policy Acknowledgement
    bad_ack = client.post(
        "/api/v1/employee/policies/acknowledge",
        headers=hdrs(emp_tok),
        json={"policy_id": policy_id, "acknowledged": False},
    )
    assert bad_ack.status_code == 422

    ack_res = client.post(
        "/api/v1/employee/policies/acknowledge",
        headers=hdrs(emp_tok),
        json={
            "policy_id": policy_id,
            "acknowledged": True,
            "submission_notes": "Read Code of Conduct v2 carefully.",
        },
    )
    assert ack_res.status_code == 200, ack_res.text
    ack_data = ack_res.json()
    assert ack_data["acknowledgement"]["policy_id"] == policy_id
    assert ack_data["acknowledgement"]["policy_version"] == 2
    assert ack_data["acknowledgement"]["acknowledged_at"]
    assert ack_data["summary"]["all_acknowledged"] is True
    assert ack_data["onboarding_progress"] == 100

    # Submission note update helper on any task works cleanly
    note_res = client.put(
        f"/api/v1/onboarding/tasks/{by_type['personal_info']['id']}/notes",
        headers=hdrs(emp_tok),
        json={"submission_notes": "Updated emergency contact relationship details."},
    )
    assert note_res.status_code == 200
    assert note_res.json()["task"]["submission_notes"] == "Updated emergency contact relationship details."

    # 7. Manager confidentiality enforcement
    assert client.get(f"/api/v1/documents/{cert1}/download", headers=hdrs(mgr_tok)).status_code == 403
    mgr_detail = client.get(f"/api/v1/manager/employees/{emp_id}", headers=hdrs(mgr_tok)).json()
    for confidential_key in (
        "bank_details",
        "bank_name",
        "bank_account_last4",
        "bank_account_masked",
        "personal_email",
        "date_of_birth",
        "current_address",
        "permanent_address",
        "emergency_contact_phone",
    ):
        assert confidential_key not in mgr_detail["employee"]
    assert mgr_detail["employee"]["onboarding_progress"] == 100
    assert raw_acct not in str(mgr_detail)

    # HR can inspect masked bank details, submission notes, and policy acknowledgements
    hr_detail = client.get(f"/api/v1/employees/{emp_id}", headers=hdrs(hr_tok)).json()
    assert hr_detail["employee"]["bank_details"]["account_number_masked"].endswith("7661")
    assert raw_acct not in str(hr_detail)
    assert hr_detail["policy_acknowledgements"][0]["acknowledged"] is True


def test_ai_assistant_enhanced_onboarding_queries(client: TestClient):
    """Verify agent queries answer bank status, pending/rejected docs, policy acks, and remaining tasks without leaking secrets."""
    admin_tok = login_as(client, "admin.enh@example.com", "AdminTest!2026")["access_token"]
    hr_res = client.post(
        "/api/v1/admin/users",
        headers=hdrs(admin_tok),
        json={"email": "hr.ai.enh@example.com", "full_name": "HR AI", "role": "HR", "password": "HrPass!2026"},
    )
    if hr_res.status_code == 201:
        hr_tok = login_as(client, "hr.ai.enh@example.com", "HrPass!2026")["access_token"]
    else:
        hr_tok = login_as(client, "hr.enh@example.com", "HrPass!2026")["access_token"]

    emp_res = client.post(
        "/api/v1/employees",
        headers=hdrs(hr_tok),
        json={
            "full_name": "Rohan Verma",
            "email": "rohan.verma@example.com",
            "department": "Product",
            "designation": "Product Analyst",
            "joining_date": "2026-12-30",
            "initial_password": "RohanPass!2026",
        },
    )
    assert emp_res.status_code == 201
    emp_tok = login_as(client, "rohan.verma@example.com", "RohanPass!2026")["access_token"]

    # Submit bank details + upload 1 pending & 1 rejected doc
    raw_acct = "99887766554433"
    assert (
        client.put(
            "/api/v1/employees/me/bank-details",
            headers=hdrs(emp_tok),
            json={
                "account_holder_name": "Rohan Verma",
                "bank_name": "ICICI Bank",
                "account_number": raw_acct,
                "confirm_account_number": raw_acct,
                "ifsc_code": "ICIC0000456",
                "account_type": "savings",
                "branch_name": "Koramangala",
            },
        ).status_code
        == 200
    )

    id_up = client.post(
        "/api/v1/documents/upload",
        headers=hdrs(emp_tok),
        data={"title": "Rohan Passport", "doc_type": "Identity Proof"},
        files={"file": ("passport.pdf", make_pdf_bytes("Passport"), "application/pdf")},
    )
    assert id_up.status_code == 201
    id_doc_id = id_up.json()["document"]["id"]
    assert (
        client.put(
            f"/api/v1/documents/{id_doc_id}/verify",
            headers=hdrs(hr_tok),
            json={"status": "rejected", "reason": "Expiry date blurry"},
        ).status_code
        == 200
    )

    addr_up = client.post(
        "/api/v1/documents/upload",
        headers=hdrs(emp_tok),
        data={"title": "Rohan Utility Bill", "doc_type": "Address Proof"},
        files={"file": ("bill.pdf", make_pdf_bytes("Utility Bill"), "application/pdf")},
    )
    assert addr_up.status_code == 201

    q1 = client.post(
        "/api/v1/agent/chat",
        headers=hdrs(emp_tok),
        json={"message": "Have I submitted my bank details?"},
    )
    assert q1.status_code == 200
    assert "ICICI Bank" in q1.json()["reply"]
    assert "4433" in q1.json()["reply"]
    assert raw_acct not in q1.json()["reply"]
    assert "get_onboarding_status" in q1.json()["tools_used"]

    q2 = client.post(
        "/api/v1/agent/chat",
        headers=hdrs(emp_tok),
        json={"message": "Which documents are pending?"},
    )
    assert q2.status_code == 200
    assert "Rohan Utility Bill" in q2.json()["reply"]
    assert "get_document_status" in q2.json()["tools_used"]

    q3 = client.post(
        "/api/v1/agent/chat",
        headers=hdrs(emp_tok),
        json={"message": "Why was my document rejected?"},
    )
    assert q3.status_code == 200
    assert "Expiry date blurry" in q3.json()["reply"]
    assert "get_document_status" in q3.json()["tools_used"]

    q4 = client.post(
        "/api/v1/agent/chat",
        headers=hdrs(emp_tok),
        json={"message": "Have I acknowledged all company policies?"},
    )
    assert q4.status_code == 200
    assert "get_policy_acknowledgements" in q4.json()["tools_used"]
    assert "Code of Conduct & Leave Policy" in q4.json()["reply"]

    q5 = client.post(
        "/api/v1/agent/chat",
        headers=hdrs(emp_tok),
        json={"message": "What onboarding tasks remain?"},
    )
    assert q5.status_code == 200
    assert "get_pending_tasks" in q5.json()["tools_used"]
    assert "Complete personal information" in q5.json()["reply"]
