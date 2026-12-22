"""Stage 4 tests: HR dashboard filtering, isolated statistics, document verification/re-upload isolation, and dynamic notification routing."""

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
os.environ["DATABASE_NAME"] = "intelligent_onboarding_hr_stage4_test"
os.environ["JWT_SECRET"] = "test-secret-key-for-pytest-only-123456"
os.environ["ADMIN_EMAIL"] = "admin.hrstage4@example.com"
os.environ["ADMIN_PASSWORD"] = "AdminTest!2026"
os.environ["ADMIN_NAME"] = "Stage4 Admin"
os.environ["UPLOAD_DIR"] = str(BACKEND_DIR / ".test_uploads_hrstage4")
os.environ["CHROMA_DIR"] = str(BACKEND_DIR / ".test_chroma_hrstage4")
os.environ["GROQ_API_KEY"] = ""

from app.config import get_settings

get_settings.cache_clear()

from app.main import app


@pytest.fixture(scope="module")
def client():
    os.environ["MONGODB_URI"] = ""
    os.environ["DATABASE_NAME"] = "intelligent_onboarding_hr_stage4_test"
    os.environ["JWT_SECRET"] = "test-secret-key-for-pytest-only-123456"
    os.environ["ADMIN_EMAIL"] = "admin.hrstage4@example.com"
    os.environ["ADMIN_PASSWORD"] = "AdminTest!2026"
    os.environ["ADMIN_NAME"] = "Stage4 Admin"
    os.environ["UPLOAD_DIR"] = str(BACKEND_DIR / ".test_uploads_hrstage4")
    os.environ["CHROMA_DIR"] = str(BACKEND_DIR / ".test_chroma_hrstage4")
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


def test_stage4_hr_dashboard_stats_documents_and_reassignment_notifications(client: TestClient):
    admin_tok = login_as(client, "admin.hrstage4@example.com", "AdminTest!2026")["access_token"]
    adm_h = hdrs(admin_tok)

    hr1 = client.post(
        "/api/v1/admin/users",
        headers=adm_h,
        json={"email": "hr1.s4@example.com", "full_name": "HR One", "role": "HR", "password": "HrPass!2026"},
    ).json()["user"]
    hr2 = client.post(
        "/api/v1/admin/users",
        headers=adm_h,
        json={"email": "hr2.s4@example.com", "full_name": "HR Two", "role": "HR", "password": "HrPass!2026"},
    ).json()["user"]
    mgr = client.post(
        "/api/v1/admin/users",
        headers=adm_h,
        json={"email": "mgr.s4@example.com", "full_name": "Mgr S4", "role": "MANAGER", "password": "MgrPass!2026"},
    ).json()["user"]

    hr1_h = hdrs(login_as(client, "hr1.s4@example.com", "HrPass!2026")["access_token"])
    hr2_h = hdrs(login_as(client, "hr2.s4@example.com", "HrPass!2026")["access_token"])
    mgr_h = hdrs(login_as(client, "mgr.s4@example.com", "MgrPass!2026")["access_token"])

    # Empty state: new HR accounts with 0 assigned employees show zero stats & empty lists
    an1_empty = client.get("/api/v1/hr/analytics", headers=hr1_h).json()
    assert an1_empty["summary"]["total_employees"] == 0
    assert an1_empty["summary"]["new_joiners_count"] == 0
    assert an1_empty["document_status"]["pending"] == 0
    assert client.get("/api/v1/hr/tasks", headers=hr1_h).json()["tasks"] == []
    assert client.get("/api/v1/documents", headers=hr1_h).json()["documents"] == []

    # Create Emp 1 assigned to HR1 (upcoming joining date -> counts as new joiner)
    emp1 = client.post(
        "/api/v1/employees",
        headers=hr1_h,
        json={
            "full_name": "Riya Sharma",
            "email": "riya.s4@example.com",
            "department": "Engineering",
            "designation": "Backend Dev",
            "joining_date": "2028-01-15",
            "manager_id": mgr["id"],
            "initial_password": "EmpPass!2026",
        },
    ).json()["employee"]

    # Create Emp 2 assigned to HR2
    emp2 = client.post(
        "/api/v1/employees",
        headers=hr2_h,
        json={
            "full_name": "Karan Mehta",
            "email": "karan.s4@example.com",
            "department": "Design",
            "designation": "Product Designer",
            "joining_date": "2028-01-20",
            "manager_id": mgr["id"],
            "initial_password": "EmpPass!2026",
        },
    ).json()["employee"]

    riya_h = hdrs(login_as(client, "riya.s4@example.com", "EmpPass!2026")["access_token"])
    karan_h = hdrs(login_as(client, "karan.s4@example.com", "EmpPass!2026")["access_token"])

    # 1. HR1 sees only Riya; HR2 sees only Karan; HR1 cannot view Karan details
    assert [e["id"] for e in client.get("/api/v1/employees", headers=hr1_h).json()["employees"]] == [emp1["id"]]
    assert [e["id"] for e in client.get("/api/v1/employees", headers=hr2_h).json()["employees"]] == [emp2["id"]]
    assert client.get(f"/api/v1/employees/{emp2['id']}", headers=hr1_h).status_code == 403
    assert client.get(f"/api/v1/employees/{emp1['id']}", headers=hr2_h).status_code == 403

    # Upload docs
    doc1 = client.post(
        "/api/v1/documents/upload",
        headers=riya_h,
        data={"title": "Riya ID", "doc_type": "Identity Proof"},
        files={"file": ("riya_id.pdf", make_pdf("Riya ID"), "application/pdf")},
    ).json()["document"]
    doc2 = client.post(
        "/api/v1/documents/upload",
        headers=karan_h,
        data={"title": "Karan ID", "doc_type": "Identity Proof"},
        files={"file": ("karan_id.pdf", make_pdf("Karan ID"), "application/pdf")},
    ).json()["document"]

    # HR1 cannot verify, reject, or download HR2's employee document
    assert client.put(f"/api/v1/documents/{doc2['id']}/verify", headers=hr1_h, json={"status": "approved"}).status_code == 403
    assert (
        client.put(
            f"/api/v1/documents/{doc2['id']}/verify",
            headers=hr1_h,
            json={"status": "rejected", "reason": "Blurry"},
        ).status_code
        == 403
    )
    assert client.get(f"/api/v1/documents/{doc2['id']}/download", headers=hr1_h).status_code == 403

    # HR1 rejects Riya's doc (requesting re-upload), then Riya re-uploads and HR1 approves
    assert (
        client.put(
            f"/api/v1/documents/{doc1['id']}/verify",
            headers=hr1_h,
            json={"status": "rejected", "reason": "Edge cut off, please re-upload"},
        ).status_code
        == 200
    )
    assert (
        client.post(
            "/api/v1/documents/upload",
            headers=riya_h,
            data={
                "title": "Riya ID Clear",
                "doc_type": "Identity Proof",
                "replace_document_id": doc1["id"],
            },
            files={"file": ("riya_id_v2.pdf", make_pdf("Riya ID v2"), "application/pdf")},
        ).status_code
        == 201
    )
    assert (
        client.put(
            f"/api/v1/documents/{doc1['id']}/verify",
            headers=hr1_h,
            json={"status": "approved", "review_notes": "Approved"},
        ).status_code
        == 200
    )

    # HR1 vs HR2 analytics are completely isolated; Admin stays organization-wide
    an1 = client.get("/api/v1/hr/analytics", headers=hr1_h).json()
    assert an1["summary"]["total_employees"] == 1
    assert an1["summary"]["new_joiners_count"] == 1
    assert an1["summary"]["average_progress"] == 17
    assert an1["document_status"]["approved"] == 1
    assert an1["document_status"]["pending"] == 0

    an2 = client.get("/api/v1/hr/analytics", headers=hr2_h).json()
    assert an2["summary"]["total_employees"] == 1
    assert an2["summary"]["average_progress"] == 0
    assert an2["document_status"]["pending"] == 1
    assert an2["document_status"]["approved"] == 0

    adm_stats = client.get("/api/v1/admin/stats", headers=adm_h).json()
    assert adm_stats["collections"]["employees"] == 2
    assert adm_stats["hr_workload"]["unassigned_employees"] == 0

    # Notification isolation before reassignment: HR1 sees only Riya's alerts; HR2 sees only Karan's
    hr1_init_notifs = client.get("/api/v1/notifications", headers=hr1_h).json()["notifications"]
    hr2_init_notifs = client.get("/api/v1/notifications", headers=hr2_h).json()["notifications"]
    assert any("Riya ID" in n["message"] for n in hr1_init_notifs)
    assert not any("Karan" in n["message"] for n in hr1_init_notifs)
    assert any("Karan ID" in n["message"] for n in hr2_init_notifs)
    assert not any("Riya" in n["message"] for n in hr2_init_notifs)

    # Notification routing + in-progress + pending-document reassignment (HR1 -> HR2)
    hr1_before = len(hr1_init_notifs)
    hr2_before = len(hr2_init_notifs)

    # Riya uploads a pending Address Proof BEFORE reassignment
    pending_addr_doc = client.post(
        "/api/v1/documents/upload",
        headers=riya_h,
        data={"title": "Riya Address Proof", "doc_type": "Address Proof"},
        files={"file": ("riya_addr.pdf", make_pdf("Riya Address"), "application/pdf")},
    ).json()["document"]

    hr1_after_pre_reassign = client.get("/api/v1/notifications", headers=hr1_h).json()["notifications"]
    hr2_after_pre_reassign = client.get("/api/v1/notifications", headers=hr2_h).json()["notifications"]
    assert len(hr1_after_pre_reassign) > hr1_before
    assert len(hr2_after_pre_reassign) == hr2_before

    # Reassign Riya (onboarding_status=in_progress, progress=17%, 1 pending document) to HR2
    hr1_before = len(hr1_after_pre_reassign)
    hr2_before = len(hr2_after_pre_reassign)
    assert (
        client.put(
            f"/api/v1/employees/{emp1['id']}",
            headers=adm_h,
            json={"hr_id": hr2["id"]},
        ).status_code
        == 200
    )

    # Analytics & pending docs immediately shift from HR1 to HR2 while preserving in-progress onboarding
    an1_post = client.get("/api/v1/hr/analytics", headers=hr1_h).json()
    an2_post = client.get("/api/v1/hr/analytics", headers=hr2_h).json()
    assert an1_post["summary"]["total_employees"] == 0
    assert an1_post["document_status"]["pending"] == 0
    assert an2_post["summary"]["total_employees"] == 2
    assert an2_post["summary"]["in_progress_onboarding"] == 2
    assert an2_post["summary"]["average_progress"] == round(17 / 2)  # banker's rounding -> 8
    assert an2_post["document_status"]["pending"] == 2

    # Former HR1 is now blocked (403) from verifying Riya's pending Address Proof; new HR2 can verify it (200)
    assert (
        client.put(
            f"/api/v1/documents/{pending_addr_doc['id']}/verify",
            headers=hr1_h,
            json={"status": "approved"},
        ).status_code
        == 403
    )
    assert (
        client.put(
            f"/api/v1/documents/{pending_addr_doc['id']}/verify",
            headers=hr2_h,
            json={"status": "approved", "review_notes": "Verified by new HR"},
        ).status_code
        == 200
    )

    # Riya submits personal info after reassignment -> goes to HR2 only, NOT HR1, and repeat calls deduplicate
    assert (
        client.put(
            "/api/v1/employees/me/personal-info",
            headers=riya_h,
            json={"phone": "+91-9999988888", "address": "22 Marine Drive"},
        ).status_code
        == 200
    )
    hr2_mid = client.get("/api/v1/notifications", headers=hr2_h).json()["notifications"]
    assert (
        client.put(
            "/api/v1/employees/me/personal-info",
            headers=riya_h,
            json={"phone": "+91-9999988888", "address": "22 Marine Drive"},
        ).status_code
        == 200
    )

    hr1_after = client.get("/api/v1/notifications", headers=hr1_h).json()["notifications"]
    hr2_after = client.get("/api/v1/notifications", headers=hr2_h).json()["notifications"]
    assert len(hr1_after) == hr1_before  # No new notification leaked to former HR1
    assert len(hr2_after) == len(hr2_mid)  # Deduplicated: identical repeat submission did not duplicate alert
    assert any("submitted personal information" in n["message"] for n in hr2_after)

    # Unassign Riya -> Admin receives unassigned alert + subsequent Riya uploads go to Admin
    adm_before = len(client.get("/api/v1/notifications", headers=adm_h).json()["notifications"])
    hr2_pre_unassign = len(hr2_after)
    assert (
        client.put(
            f"/api/v1/employees/{emp1['id']}",
            headers=adm_h,
            json={"hr_id": ""},
        ).status_code
        == 200
    )
    assert (
        client.post(
            "/api/v1/documents/upload",
            headers=riya_h,
            data={"title": "Riya Degree", "doc_type": "Educational Certificates"},
            files={"file": ("riya_deg.pdf", make_pdf("Riya Degree"), "application/pdf")},
        ).status_code
        == 201
    )

    adm_after = client.get("/api/v1/notifications", headers=adm_h).json()["notifications"]
    hr2_post_unassign = client.get("/api/v1/notifications", headers=hr2_h).json()["notifications"]
    assert len(hr2_post_unassign) == hr2_pre_unassign  # HR2 stopped getting Riya's alerts
    assert len(adm_after) >= adm_before + 2
    assert any("Riya Degree" in n["message"] for n in adm_after)

    # Edge case: Inactive HR cannot be assigned, and deactivating Karan's active HR2 routes future alerts to Admin
    assert (
        client.patch(
            f"/api/v1/admin/users/{hr2['id']}/status",
            headers=adm_h,
            json={"is_active": False},
        ).status_code
        == 200
    )
    assert client.post("/api/v1/auth/login", json={"email": "hr2.s4@example.com", "password": "HrPass!2026"}).status_code == 403
    assert (
        client.put(
            f"/api/v1/employees/{emp1['id']}",
            headers=adm_h,
            json={"hr_id": hr2["id"]},
        ).status_code
        == 400
    )
    adm_pre_inactive = len(client.get("/api/v1/notifications", headers=adm_h).json()["notifications"])
    assert (
        client.post(
            "/api/v1/documents/upload",
            headers=karan_h,
            data={"title": "Karan Address Proof", "doc_type": "Address Proof"},
            files={"file": ("karan_addr.pdf", make_pdf("Karan Address"), "application/pdf")},
        ).status_code
        == 201
    )
    adm_post_inactive = client.get("/api/v1/notifications", headers=adm_h).json()["notifications"]
    assert len(adm_post_inactive) > adm_pre_inactive
    assert any("Karan Address Proof" in n["message"] for n in adm_post_inactive)

    # Manager and Employee permissions remain preserved
    assert len(client.get("/api/v1/manager/employees", headers=mgr_h).json()["employees"]) == 2
    assert len(client.get("/api/v1/onboarding/my-tasks", headers=riya_h).json()["tasks"]) == 6
