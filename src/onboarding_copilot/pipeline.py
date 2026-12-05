"""Onboarding pipeline: an event-driven state machine.

Stages:
  submitted -> intake_validated -> config_planned -> routing_planned
  -> approval_requested -> live

Events drive the transitions (brand.submitted, intake.validated,
catalog.planned, pharmacy.planned, approval.requested,
approval.confirmed, approval.rejected). Every transition is
audit-logged. Nothing is ever applied by the pipeline itself:
catalog configuration and pharmacy routing only ever produce
PENDING_APPROVAL records through the copilot's tools, and the "live"
transition happens only after a human has confirmed an approval
through the gate.

Retries/fallbacks: each automatic step (intake validation) runs with
up to 3 attempts. A step that keeps failing moves the brand to
"manual_review" and audit-logs the failure instead of retrying
forever. A rejected approval moves the brand to "rejected"; the brand
may resubmit and the pipeline restarts at "submitted".

The pipeline never mutates the synthetic data files: brand state lives
in memory, seeded from brands.json at startup.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from .config import BRANDS_PATH, PIPELINE_STAGES
from .gate import ApprovalGate
from .tools import ToolRegistry

# event -> (from_stage, to_stage)
TRANSITIONS = {
    "brand.submitted": ("submitted", "submitted"),
    "intake.validated": ("submitted", "intake_validated"),
    "catalog.planned": ("intake_validated", "config_planned"),
    "pharmacy.planned": ("config_planned", "routing_planned"),
    "approval.requested": ("routing_planned", "approval_requested"),
    "approval.confirmed": ("approval_requested", "live"),
    "approval.rejected": ("approval_requested", "rejected"),
    "brand.resubmitted": ("rejected", "submitted"),
}

MAX_ATTEMPTS = 3


class OnboardingPipeline:
    def __init__(self, gate: ApprovalGate | None = None,
                 brands_path: str | Path = BRANDS_PATH):
        self.gate = gate if gate is not None else ApprovalGate()
        self.tools = ToolRegistry(self.gate, brands_path=brands_path)
        self.brands = json.loads(Path(brands_path).read_text(encoding="utf-8"))
        self.state: dict[str, str] = {
            b["brand_id"]: b.get("status", "submitted") for b in self.brands
        }
        self.attempts: dict[str, int] = {}
        self.audit: list[dict] = []

    # -- audit ----------------------------------------------------------
    def _log(self, event: str, brand_id: str, detail: str = "") -> None:
        self.audit.append({
            "event": event,
            "brand_id": brand_id,
            "at": datetime.now(timezone.utc).isoformat(),
            "detail": detail,
        })

    # -- state ----------------------------------------------------------
    def brand_state(self, brand_id: str) -> dict:
        brand = next((b for b in self.brands if b["brand_id"] == brand_id), None)
        if brand is None:
            return {"status": "unknown_brand", "brand_id": brand_id}
        return {
            "brand_id": brand_id,
            "brand_name": brand["brand_name"],
            "stage": self.state.get(brand_id, "submitted"),
            "stages": PIPELINE_STAGES,
        }

    def _run_with_retries(self, brand_id: str, step: str, fn) -> dict:
        """Run an automatic step with up to MAX_ATTEMPTS attempts.

        On repeated failure the brand falls back to manual_review.
        Returns the step result, or a failure record.
        """
        key = f"{brand_id}:{step}"
        for attempt in range(1, MAX_ATTEMPTS + 1):
            self.attempts[key] = attempt
            try:
                result = fn()
            except Exception as exc:  # noqa: BLE001 - retry on any step error
                self._log("step_failed", brand_id,
                          f"{step} attempt {attempt} failed: {exc}")
                result = {"status": "error", "error": str(exc)}
            if result.get("status") != "error":
                return result
        self.state[brand_id] = "manual_review"
        self._log("step_failed_fallback", brand_id,
                  f"{step} failed {MAX_ATTEMPTS} times; moved to manual_review")
        return {"status": "failed", "step": step,
                "fallback": "manual_review"}

    # -- events ---------------------------------------------------------
    def handle_event(self, event: str, brand_id: str, **payload) -> dict:
        if brand_id not in self.state:
            return {"status": "unknown_brand", "brand_id": brand_id, "event": event}
        if event not in TRANSITIONS:
            return {"status": "unknown_event", "brand_id": brand_id, "event": event}
        from_stage, to_stage = TRANSITIONS[event]
        current = self.state[brand_id]
        if event == "brand.submitted":
            self.state[brand_id] = "submitted"
            self._log(event, brand_id, "Intake packet received.")
            return {"status": "ok", "brand_id": brand_id, "stage": "submitted"}
        if current != from_stage:
            return {"status": "invalid_transition", "brand_id": brand_id,
                    "event": event, "stage": current,
                    "expected_from": from_stage}

        if event == "intake.validated":
            result = self._run_with_retries(
                brand_id, "validate_intake",
                lambda: self.tools.call("validate_intake", brand_id=brand_id))
            if result.get("status") == "failed":
                return {"status": "failed", "brand_id": brand_id,
                        "stage": "manual_review", "detail": result}
            if result.get("status") == "incomplete":
                self._log(event, brand_id,
                          "Validation found deficiencies: " + "; ".join(result["deficiencies"]))
                return {"status": "incomplete", "brand_id": brand_id,
                        "stage": current, "deficiencies": result["deficiencies"]}
            self.state[brand_id] = to_stage
            self._log(event, brand_id, "Intake validated.")
            return {"status": "ok", "brand_id": brand_id, "stage": to_stage}

        if event == "catalog.planned":
            result = self.tools.call(
                "configure_catalog", brand_id=brand_id,
                requested_skus=payload.get("requested_skus"))
            self.state[brand_id] = to_stage
            self._log(event, brand_id,
                      f"Catalog configuration planned, approval {result.get('approval_id')}.")
            return {"status": "pending_approval", "brand_id": brand_id,
                    "stage": to_stage, "approval_id": result.get("approval_id"),
                    "policy_conflicts": result.get("policy_conflicts", [])}

        if event == "pharmacy.planned":
            result = self.tools.call(
                "route_pharmacy", brand_id=brand_id, state=payload.get("state"))
            self.state[brand_id] = to_stage
            self._log(event, brand_id,
                      f"Pharmacy routing planned, approval {result.get('approval_id')}.")
            return {"status": "pending_approval", "brand_id": brand_id,
                    "stage": to_stage, "approval_id": result.get("approval_id"),
                    "plan": result.get("plan")}

        if event == "approval.requested":
            result = self.tools.call(
                "request_approval", action="go_live", brand_id=brand_id,
                detail="Go-live approval requested by the pipeline.")
            self.state[brand_id] = to_stage
            self._log(event, brand_id,
                      f"Go-live approval requested: {result.get('approval_id')}.")
            return {"status": "pending_approval", "brand_id": brand_id,
                    "stage": to_stage, "approval_id": result.get("approval_id")}

        if event == "approval.confirmed":
            approval_id = payload.get("approval_id")
            if approval_id not in self.gate.approved:
                return {"status": "not_approved", "brand_id": brand_id,
                        "stage": current,
                        "detail": "No human-confirmed approval for this approval_id."}
            self.state[brand_id] = to_stage
            self._log(event, brand_id, f"Live after human approval {approval_id}.")
            return {"status": "ok", "brand_id": brand_id, "stage": to_stage}

        if event == "approval.rejected":
            self.state[brand_id] = to_stage
            self._log(event, brand_id, "Approval rejected by a human reviewer.")
            return {"status": "ok", "brand_id": brand_id, "stage": to_stage}

        if event == "brand.resubmitted":
            self.state[brand_id] = to_stage
            self._log(event, brand_id, "Brand resubmitted after rejection.")
            return {"status": "ok", "brand_id": brand_id, "stage": to_stage}
        return {"status": "unhandled_event", "brand_id": brand_id, "event": event}
