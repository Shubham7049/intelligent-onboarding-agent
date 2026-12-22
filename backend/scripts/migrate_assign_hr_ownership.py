"""Idempotent migration script to backfill employees.hr_id from created_by where creator is an active HR user.

Safety guarantees:
- Defaults to dry-run mode unless --apply is explicitly passed.
- Never overwrites an existing non-empty hr_id.
- Never deletes or modifies onboarding_tasks, documents, or onboarding_progress.
- Leaves unmatched employees (created by Admin, inactive HR, or missing creator) unassigned.

Usage (from backend/ directory):
  Dry run: python -m scripts.migrate_assign_hr_ownership
  Apply:   python -m scripts.migrate_assign_hr_ownership --apply
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.db import close_mongo_connection, connect_to_mongo, get_db
from app.services.audit import log_audit


async def migrate_hr_ownership(db: Any, *, dry_run: bool = True) -> dict[str, Any]:
    """Backfill hr_id for unassigned employees created by an active HR user."""
    active_hrs = await db["users"].find({"role": "HR", "is_active": True}).to_list(length=1000)
    active_hr_map = {str(u["_id"]): u for u in active_hrs}

    employees = await db["employees"].find({}).to_list(length=10000)
    now = datetime.now(timezone.utc)

    report: dict[str, Any] = {
        "dry_run": dry_run,
        "total_employees": len(employees),
        "already_assigned": 0,
        "matched_for_assignment": 0,
        "updated": 0,
        "left_unassigned": 0,
        "assigned_details": [],
    }

    for emp in employees:
        existing_hr_id = (emp.get("hr_id") or "").strip() if isinstance(emp.get("hr_id"), str) else emp.get("hr_id")
        if existing_hr_id:
            report["already_assigned"] += 1
            continue

        creator_id = (emp.get("created_by") or "").strip()
        hr_user = active_hr_map.get(creator_id)
        if not hr_user:
            report["left_unassigned"] += 1
            continue

        report["matched_for_assignment"] += 1
        emp_id_str = str(emp["_id"])
        report["assigned_details"].append(
            {
                "employee_id": emp_id_str,
                "employee_email": emp.get("email"),
                "assigned_hr_id": creator_id,
                "assigned_hr_email": hr_user.get("email"),
            }
        )

        if not dry_run:
            res = await db["employees"].update_one(
                {
                    "_id": emp["_id"],
                    "$or": [
                        {"hr_id": {"$exists": False}},
                        {"hr_id": None},
                        {"hr_id": ""},
                    ],
                },
                {
                    "$set": {
                        "hr_id": creator_id,
                        "hr_assigned_at": now,
                        "hr_assigned_by": "migration:created_by",
                        "updated_at": now,
                    }
                },
            )
            if res.modified_count == 1:
                report["updated"] += 1
                await log_audit(
                    db,
                    actor_id="migration:created_by",
                    actor_email="system-migration@internal",
                    actor_role="SYSTEM",
                    action="MIGRATION_ASSIGN_HR",
                    target_type="employee",
                    target_id=emp_id_str,
                    details={"hr_id": creator_id, "source": "created_by"},
                )

    return report


async def _run_cli(apply_changes: bool) -> None:
    await connect_to_mongo()
    try:
        db = get_db()
        result = await migrate_hr_ownership(db, dry_run=not apply_changes)
        print(json.dumps(result, indent=2, default=str))
    finally:
        await close_mongo_connection()


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Safely backfill employees.hr_id from created_by for active HR creators."
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Persist updates to MongoDB (omit for a safe read-only dry run).",
    )
    args = parser.parse_args()
    asyncio.run(_run_cli(apply_changes=args.apply))


if __name__ == "__main__":
    main()
