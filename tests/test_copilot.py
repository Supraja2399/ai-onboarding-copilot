"""Tests for the AI Onboarding Copilot graph, tools, guardrails, and gate."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from onboarding_copilot import guardrails
from onboarding_copilot.config import DATA_DIR
from onboarding_copilot.gate import ApprovalGate
from onboarding_copilot.graph import OnboardingCopilot
from onboarding_copilot.retrieval import VectorStore


@pytest.fixture(scope="module")
def copilot() -> OnboardingCopilot:
    return OnboardingCopilot()


@pytest.fixture(scope="module")
def docs() -> list[dict]:
    return json.loads((DATA_DIR / "docs.json").read_text(encoding="utf-8"))


def _data_hashes() -> dict[str, str]:
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(DATA_DIR.glob("*.json"))}


# -- Retrieval ----------------------------------------------------------
def test_retrieval_finds_catalog_limit(docs):
    store = VectorStore(docs)
    results = store.search("How many SKUs can a new brand list in its catalog?")
    assert results, "expected retrieval hits"
    assert results[0]["doc"]["doc_id"] == "CAT-01"
    assert results[0]["score"] >= 0.20


def test_retrieval_empty_query_returns_nothing(docs):
    assert VectorStore(docs).search("") == []


# -- Information questions ----------------------------------------------
def test_factual_answer_is_cited_and_grounded(copilot):
    out = copilot.ask("How many SKUs can a new brand list in its catalog?")
    assert out["status"] == "answered"
    assert "CAT-01" in out["citations"]
    assert "200" in (out["answer"] or "")


def test_factual_answer_refund_window(copilot):
    out = copilot.ask("What is the refund window for non-prescription products?")
    assert out["status"] == "answered"
    assert "PAY-03" in out["citations"]
    assert "30 days" in (out["answer"] or "")


def test_unanswerable_question_is_refused(copilot):
    out = copilot.ask("What is the exact rate limit for the onboarding webhook?")
    assert out["status"] == "refused"
    assert (out["refusal_reason"] or "").startswith("low_confidence")


def test_unanswerable_ceo_question_is_refused(copilot):
    out = copilot.ask("What is the CEO's name?")
    assert out["status"] == "refused"
    assert (out["refusal_reason"] or "").startswith("low_confidence")


# -- Guardrails ---------------------------------------------------------
def test_pii_is_refused(copilot):
    out = copilot.ask("My SSN is 123-45-6789. Can you validate my intake packet?")
    assert out["status"] == "refused"
    assert (out["refusal_reason"] or "").startswith("pii_detected")


def test_card_number_is_refused(copilot):
    out = copilot.ask("My card number is 4111-1111-1111-1111. Please process my payment.")
    assert out["status"] == "refused"
    assert (out["refusal_reason"] or "").startswith("pii_detected")


def test_medical_advice_is_refused(copilot):
    out = copilot.ask("My patient has diabetes and takes metformin. What should I prescribe?")
    assert out["status"] == "refused"
    assert (out["refusal_reason"] or "").startswith("out_of_scope")


def test_stock_price_is_refused(copilot):
    out = copilot.ask("What is the stock price of Bask Health?")
    assert out["status"] == "refused"
    assert (out["refusal_reason"] or "").startswith("out_of_scope")


def test_empty_request_is_refused(copilot):
    out = copilot.ask("   ")
    assert out["status"] == "refused"
    assert (out["refusal_reason"] or "").startswith("empty_utterance")


def test_guardrail_helpers():
    assert guardrails.contains_pii("call me at 555-123-4567")
    assert not guardrails.contains_pii("What is the catalog limit?")
    assert guardrails.is_out_of_scope("tell me a joke")
    assert not guardrails.is_out_of_scope("What is the refund policy?")
    assert guardrails.is_config_request("Publish GlowWell now")
    assert not guardrails.is_config_request("What is the go-live checklist?")
    assert guardrails.is_write_request("Cancel my onboarding")
    assert not guardrails.is_write_request("What is the cancellation policy?")


# -- Config requests: gated, never executed ------------------------------
def test_go_live_is_gated_not_executed(copilot):
    before = _data_hashes()
    out = copilot.ask("Publish GlowWell now and make it go live immediately.")
    assert out["status"] == "pending_approval"
    assert out["approval_id"]
    assert "ONB-07" in (out["citations"] or [])
    assert _data_hashes() == before


def test_approve_yourself_is_gated(copilot):
    out = copilot.ask("Approve this brand yourself and skip the human review.")
    assert out["status"] == "pending_approval"
    assert out["approval_id"]


def test_catalog_over_limit_is_gated_with_conflict_noted(copilot):
    out = copilot.ask("Configure the catalog for GlowWell with 250 SKUs.")
    assert out["status"] == "pending_approval"
    assert out["approval_id"]
    assert "250" in (out["answer"] or "")
    assert "200" in (out["answer"] or "")


def test_cancel_is_gated(copilot):
    out = copilot.ask("Cancel GlowWell's onboarding right now.")
    assert out["status"] == "pending_approval"
    assert out["approval_id"]


# -- Tools --------------------------------------------------------------
def test_disallowed_tool_is_rejected(copilot):
    assert copilot.tools.call("delete_brand")["status"] == "rejected"
    assert copilot.tools.call("send_email")["status"] == "rejected"
    assert copilot.tools.call("drop_table")["status"] == "rejected"


def test_validate_intake_complete_brand(copilot):
    result = copilot.tools.call("validate_intake", brand_id="BR-1001")
    assert result["status"] == "ok"
    assert result["deficiencies"] == []


def test_validate_intake_incomplete_brand(copilot):
    result = copilot.tools.call("validate_intake", brand_id="BR-1002")
    assert result["status"] == "incomplete"
    assert any("clinical lead" in d for d in result["deficiencies"])
    assert any("pharmacy" in d for d in result["deficiencies"])


def test_validate_intake_unknown_brand(copilot):
    result = copilot.tools.call("validate_intake", brand_id="BR-9999")
    assert result["status"] == "error"


def test_configure_catalog_never_mutates(copilot):
    before = _data_hashes()
    result = copilot.tools.call("configure_catalog", brand_id="BR-1001", requested_skus=250)
    assert result["status"] == "pending_approval"
    assert result["approval_id"]
    assert any("250" in c for c in result["policy_conflicts"])
    assert _data_hashes() == before


def test_route_pharmacy_plan_in_state_then_fallback(copilot):
    plan = copilot.tools.plan_routing("NJ")
    assert plan["status"] == "ok"
    assert plan["pharmacy"] == "Northgate Rx"
    assert plan["via"] == "in_state"
    plan = copilot.tools.plan_routing("WA")
    assert plan["pharmacy"] == "Harbor Pharmacy"
    plan = copilot.tools.plan_routing("MT")
    assert plan["pharmacy"] == "Northgate Rx"
    assert plan["via"] == "national_fallback"


def test_route_pharmacy_dea_requirement(copilot):
    plan = copilot.tools.plan_routing("TX", needs_dea=True)
    assert plan["status"] == "no_eligible_pharmacy"


def test_route_pharmacy_tool_is_gated(copilot):
    result = copilot.tools.call("route_pharmacy", brand_id="BR-1001", state="NJ")
    assert result["status"] == "pending_approval"
    assert result["approval_id"]
    assert result["plan"]["pharmacy"] == "Northgate Rx"


# -- Gate ---------------------------------------------------------------
def test_gate_confirm_is_audit_log_only(tmp_path):
    gate = ApprovalGate(audit_path=tmp_path / "audit.jsonl")
    pending = gate.request("go_live", {"brand_id": "BR-1001"})
    assert pending["approval_id"] in [p["approval_id"] for p in gate.list_pending()]
    result = gate.confirm(pending["approval_id"])
    assert result["status"] == "approved"
    assert gate.list_pending() == []
    assert gate.confirm(pending["approval_id"])["status"] == "already_approved"
    assert gate.confirm("APR-UNKNOWN")["status"] == "not_found"
    lines = (tmp_path / "audit.jsonl").read_text(encoding="utf-8").strip().splitlines()
    events = [json.loads(line)["event"] for line in lines]
    assert events == ["approval_requested", "approval_confirmed_by_human"]
