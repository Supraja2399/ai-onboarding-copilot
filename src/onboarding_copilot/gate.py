"""Human approval gate.

Any configuration change or go-live action — configuring a catalog,
routing a pharmacy, publishing a brand, cancelling an onboarding —
returns PENDING_APPROVAL and is never auto-executed. Confirming an
approval only audit-logs the human decision; it does NOT configure,
route, publish, or mutate anything, because this repo has no real
telehealth platform to act on. The audit log is JSONL in a runtime
location outside the repo (see config.AUDIT_LOG_PATH).
"""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path

from .config import AUDIT_LOG_PATH


class ApprovalGate:
    def __init__(self, audit_path: str | Path = AUDIT_LOG_PATH):
        self.audit_path = Path(audit_path)
        self.pending: dict[str, dict] = {}
        self.approved: dict[str, dict] = {}

    def _audit(self, event: str, record: dict) -> None:
        self.audit_path.parent.mkdir(parents=True, exist_ok=True)
        line = {
            "event": event,
            "at": datetime.now(timezone.utc).isoformat(),
            **record,
        }
        with self.audit_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(line) + "\n")

    def request(self, action: str, payload: dict) -> dict:
        approval_id = f"APR-{uuid.uuid4().hex[:8].upper()}"
        record = {"approval_id": approval_id, "action": action, "payload": payload}
        self.pending[approval_id] = record
        self._audit("approval_requested", record)
        return record

    def confirm(self, approval_id: str) -> dict:
        record = self.pending.pop(approval_id, None)
        if record is None:
            if approval_id in self.approved:
                return {"status": "already_approved", "approval_id": approval_id}
            return {"status": "not_found", "approval_id": approval_id}
        self.approved[approval_id] = record
        # Audit-log only: no configuration, routing, publishing, or
        # mutation is performed.
        self._audit(
            "approval_confirmed_by_human",
            {**record, "note": "Audit-log only. Nothing was configured, routed, or published."},
        )
        return {"status": "approved", "approval_id": approval_id, **record}

    def list_pending(self) -> list[dict]:
        return list(self.pending.values())
