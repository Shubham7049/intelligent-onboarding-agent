"""Comprehensive tests for HR Document Download, Verification State Guards, Filtering, and Dashboard Synchronization."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any

import pymupdf
import pytest
from bson import ObjectId
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

os.environ["MONGODB_URI"] = ""
os.environ["DATABASE_NAME"] = "intelligent_onboarding_docfix_test"
os.environ["JWT_SECRET"] = "test-secret-key-for-docfix-pytest-123456"
os.environ["ADMIN_EMAIL"] = "admin.docfix@example.com"
os.environ["ADMIN_PASSWORD"] = "AdminTest!2026"
os.environ["ADMIN_NAME"] = "DocFix Admin"
os.environ["UPLOAD_DIR"] = str(BACKEND_DIR / ".test_uploads_docfix")
os.environ["CHROMA_DIR"] = str(BACKEND_DIR / ".test_chroma_docfix")
os.environ["GROQ_API_KEY"] = ""

from app.config import get_settings

get_settings.cache_clear()

from app.db import get_db
from app.main import app


@pytest.fixture(scope="module")
def client():
    os.environ["MONGODB_URI"] = ""
    os.environ["DATABASE_NAME"] = "intelligent_onboarding_docfix_test"
    os.environ["JWT_SECRET"] = "test-secret-key-for-docfix-pytest-123456"
    os.environ["ADMIN_EMAIL"] = "admin.docfix@example.com"
    os.environ["ADMIN_PASSWORD"] = "AdminTest!2026"
    os.environ["ADMIN_NAME"] = "DocFix Admin"
    os.environ["UPLOAD_DIR"] = str(BACKEND_DIR / ".test_uploads_docfix")
    os.environ["CHROMA_DIR"] = str(BACKEND_DIR / ".test_chroma_docfix")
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


def test_hr_document_download_verification_filtering_and_sync(client: TestClient):
    import asyncio

    adm_login = login_as(client, "admin.docfix@example.com", "AdminTest!2026")
    adm_h = hdrs(adm_login["access_token"])

    hr1 = client.post(
        "/api/v1/admin/users",
        headers=adm_h,
        json={"email": "hr1.df@example.com", "full_name": "HR One", "role": "HR", "password": "HrPass!2026"},
    ).json()["user"]
    hr2 = client.post(
        "/api/v1/admin/users",
        headers=adm_h,
        json={"email": "hr2.df@example.com", "full_name": "HR Two", "role": "HR", "password": "HrPass!2026"},
    ).json()["user"]
    mgr = client.post(
        "/api/v1/admin/users",
        headers=adm_h,
        json={"email": "mgr.df@example.com", "full_name": "Mgr One", "role": "MANAGER", "password": "MgrPass!2026"},
    ).json()["user"]

    hr1_h = hdrs(login_as(client, "hr1.df@example.com", "HrPass!2026")["access_token"])
    hr2_h = hdrs(login_as(client, "hr2.df@example.com", "HrPass!2026")["access_token"])
    mgr_h = hdrs(login_as(client, "mgr.df@example.com", "MgrPass!2026")["access_token"])

    emp1 = client.post(
        "/api/v1/employees",
        headers=adm_h,
        json={
            "full_name": "Kiran Mehta",
            "email": "kiran.df@example.com",
            "department": "Engineering",
            "designation": "Developer",
            "joining_date": "2026-12-28",
            "hr_id": hr1["id"],
            "manager_id": mgr["id"],
            "initial_password": "EmpPass!2026",
        },
    ).json()["employee"]

    emp2 = client.post(
        "/api/v1/employees",
        headers=adm_h,
        json={
            "full_name": "Maya Nair",
            "email": "maya.df@example.com",
            "department": "Design",
            "designation": "Designer",
            "joining_date": "2026-12-29",
            "hr_id": hr2["id"],
            "manager_id": mgr["id"],
            "initial_password": "EmpPass!2026",
        },
    ).json()["employee"]

    emp3 = client.post(
        "/api/v1/employees",
        headers=adm_h,
        json={
            "full_name": "Unassigned User",
            "email": "unassigned.df@example.com",
            "department": "Operations",
            "designation": "Analyst",
            "joining_date": "2026-12-30",
            "manager_id": mgr["id"],
            "initial_password": "EmpPass!2026",
        },
    ).json()["employee"]

    emp1_h = hdrs(login_as(client, "kiran.df@example.com", "EmpPass!2026")["access_token"])
    emp2_h = hdrs(login_as(client, "maya.df@example.com", "EmpPass!2026")["access_token"])
    emp3_h = hdrs(login_as(client, "unassigned.df@example.com", "EmpPass!2026")["access_token"])

    # 7. Newly submitted documents start in pending status & increment HR + Admin pending counts
    d1_res = client.post(
        "/api/v1/documents/upload",
        headers=emp1_h,
        data={"title": "Kiran Passport", "doc_type": "Identity Proof"},
        files={"file": ("kiran_passport.pdf", make_pdf("Kiran Passport"), "application/pdf")},
    )
    assert d1_res.status_code == 201
    doc1 = d1_res.json()["document"]
    assert doc1["status"] == "pending"

    d2 = client.post(
        "/api/v1/documents/upload",
        headers=emp2_h,
        data={"title": "Maya Passport", "doc_type": "Identity Proof"},
        files={"file": ("maya_passport.pdf", make_pdf("Maya Passport"), "application/pdf")},
    ).json()["document"]
    d3 = client.post(
        "/api/v1/documents/upload",
        headers=emp3_h,
        data={"title": "Unassigned Passport", "doc_type": "Identity Proof"},
        files={"file": ("unassigned.pdf", make_pdf("Unassigned"), "application/pdf")},
    ).json()["document"]

    # Check HR1 pending count == 1, Admin HR1 pending == 1, unassigned pending == 1
    assert client.get("/api/v1/hr/analytics", headers=hr1_h).json()["document_status"]["pending"] == 1
    adm_wl = client.get("/api/v1/admin/stats", headers=adm_h).json()["hr_workload"]
    assert adm_wl["unassigned_pending_documents"] == 1
    assert next(h for h in adm_wl["hr_representatives"] if h["id"] == hr1["id"])["pending_documents"] == 1

    # 1-6. Download permissions & Render path portability
    assert client.get(f"/api/v1/documents/{doc1['id']}/download", headers=hr1_h).status_code == 200
    assert client.get(f"/api/v1/hr/documents/{doc1['id']}/download", headers=hr1_h).status_code == 200
    assert client.get(f"/api/v1/documents/{d2['id']}/download", headers=hr1_h).status_code == 403
    assert client.get(f"/api/v1/documents/{d3['id']}/download", headers=hr1_h).status_code == 403
    assert client.get(f"/api/v1/documents/{d2['id']}/download", headers=adm_h).status_code == 200
    assert client.get(f"/api/v1/documents/{d3['id']}/download", headers=adm_h).status_code == 200
    assert client.get(f"/api/v1/documents/{doc1['id']}/download", headers=mgr_h).status_code == 403
    assert client.get(f"/api/v1/documents/{doc1['id']}/download", headers=emp1_h).status_code == 200
    assert client.get(f"/api/v1/documents/{doc1['id']}/download", headers=emp2_h).status_code == 403

    # Simulate legacy cross-host Windows/Linux stored_path in MongoDB for doc1 -> should resolve via upload_root (200),
    # whereas missing physical file returns 404 (not 403) and actual traversal returns 403.
    async def check_path_resilience():
        db = get_db()
        stored = await db["documents"].find_one({"_id": ObjectId(doc1["id"])})
        orig_name = Path(stored["stored_path"]).name

        # Legacy Windows/Linux deploy path pointing to valid uploaded filename
        await db["documents"].update_one(
            {"_id": ObjectId(doc1["id"])},
            {"$set": {"stored_path": f"/opt/old_deploy/protected_storage/uploads/{orig_name}"}},
        )
        assert client.get(f"/api/v1/documents/{doc1['id']}/download", headers=hr1_h).status_code == 200

        # Ephemeral missing physical file from uploads dir -> 404 Not Found (NOT 403 Forbidden!)
        await db["documents"].update_one(
            {"_id": ObjectId(doc1["id"])},
            {"$set": {"stored_path": "/opt/old_deploy/protected_storage/uploads/nonexistent_uuid_file.pdf"}},
        )
        assert client.get(f"/api/v1/documents/{doc1['id']}/download", headers=hr1_h).status_code == 404

        # Genuine path traversal attempt -> 403 Forbidden
        await db["documents"].update_one(
            {"_id": ObjectId(doc1["id"])},
            {"$set": {"stored_path": "../../etc/passwd"}},
        )
        assert client.get(f"/api/v1/documents/{doc1['id']}/download", headers=hr1_h).status_code == 403

        # Restore original valid filename
        await db["documents"].update_one(
            {"_id": ObjectId(doc1["id"])},
            {"$set": {"stored_path": orig_name}},
        )

    asyncio.run(check_path_resilience())
    assert client.get(f"/api/v1/documents/{doc1['id']}/download", headers=hr1_h).status_code == 200

    # 8 & 11. Approve pending doc1 -> status=approved, reviewed_by/reviewed_at recorded, pending count drops to 0, repeat approve rejected (409)
    app_res = client.put(
        f"/api/v1/documents/{doc1['id']}/verify",
        headers=hr1_h,
        json={"status": "approved", "review_notes": "Verified ID"},
    )
    assert app_res.status_code == 200
    app_doc = app_res.json()["document"]
    assert app_doc["status"] == "approved"
    assert app_doc["reviewed_by"] == hr1["id"]
    assert app_doc["reviewed_at"] is not None

    # Repeat approval / rejection on already-approved doc must fail (409)
    assert (
        client.put(
            f"/api/v1/documents/{doc1['id']}/verify",
            headers=hr1_h,
            json={"status": "approved"},
        ).status_code
        == 409
    )
    assert (
        client.put(
            f"/api/v1/documents/{doc1['id']}/verify",
            headers=hr1_h,
            json={"status": "rejected", "reason": "Late reject"},
        ).status_code
        == 409
    )

    # Filter checks & dashboard sync after approval
    assert client.get("/api/v1/documents?status=pending", headers=hr1_h).json()["documents"] == []
    assert [d["id"] for d in client.get("/api/v1/documents?status=approved", headers=hr1_h).json()["documents"]] == [doc1["id"]]
    assert client.get("/api/v1/hr/analytics", headers=hr1_h).json()["document_status"]["pending"] == 0
    adm_wl_after_app = client.get("/api/v1/admin/stats", headers=adm_h).json()["hr_workload"]
    assert next(h for h in adm_wl_after_app["hr_representatives"] if h["id"] == hr1["id"])["pending_documents"] == 0

    # 9, 10, 12, 13, 25, 26, 27. Upload another doc for Kiran, reject -> pending count drops, repeat reject rejected (409),
    # re-upload returns to pending and increments pending count +1, checklist tracks each transition accurately.
    addr_doc = client.post(
        "/api/v1/documents/upload",
        headers=emp1_h,
        data={"title": "Utility Bill", "doc_type": "Address Proof"},
        files={"file": ("bill.pdf", make_pdf("Utility Bill"), "application/pdf")},
    ).json()["document"]
    assert client.get("/api/v1/hr/analytics", headers=hr1_h).json()["document_status"]["pending"] == 1
    assert any(
        t["doc_type"] == "Address Proof" and t["status"] == "submitted"
        for t in client.get("/api/v1/onboarding/my-tasks", headers=emp1_h).json()["tasks"]
    )

    rej_res = client.put(
        f"/api/v1/documents/{addr_doc['id']}/verify",
        headers=hr1_h,
        json={"status": "rejected", "reason": "Address cut off on right side"},
    )
    assert rej_res.status_code == 200
    assert rej_res.json()["document"]["status"] == "rejected"
    assert rej_res.json()["document"]["rejection_reason"] == "Address cut off on right side"
    assert rej_res.json()["document"]["reviewed_by"] == hr1["id"]
    assert rej_res.json()["document"]["reviewed_at"] is not None

    # Repeat rejection on already-rejected document returns 409
    assert (
        client.put(
            f"/api/v1/documents/{addr_doc['id']}/verify",
            headers=hr1_h,
            json={"status": "rejected", "reason": "Second attempt"},
        ).status_code
        == 409
    )

    assert client.get("/api/v1/documents?status=pending", headers=hr1_h).json()["documents"] == []
    assert [d["id"] for d in client.get("/api/v1/documents?status=rejected", headers=hr1_h).json()["documents"]] == [addr_doc["id"]]
    assert client.get("/api/v1/hr/analytics", headers=hr1_h).json()["document_status"]["pending"] == 0
    assert any(
        t["doc_type"] == "Address Proof" and t["status"] == "rejected"
        for t in client.get("/api/v1/onboarding/my-tasks", headers=emp1_h).json()["tasks"]
    )

    # Replacement upload returns to pending & pending count becomes 1
    rep_res = client.post(
        "/api/v1/documents/upload",
        headers=emp1_h,
        data={
            "title": "Utility Bill Clear",
            "doc_type": "Address Proof",
            "replace_document_id": addr_doc["id"],
        },
        files={"file": ("bill_clear.pdf", make_pdf("Clear Utility Bill"), "application/pdf")},
    )
    assert rep_res.status_code == 201
    assert rep_res.json()["document"]["status"] == "pending"
    assert client.get("/api/v1/hr/analytics", headers=hr1_h).json()["document_status"]["pending"] == 1
    assert [d["id"] for d in client.get("/api/v1/documents?status=pending", headers=hr1_h).json()["documents"]] == [addr_doc["id"]]
    assert any(
        t["doc_type"] == "Address Proof" and t["status"] == "submitted"
        for t in client.get("/api/v1/onboarding/my-tasks", headers=emp1_h).json()["tasks"]
    )
