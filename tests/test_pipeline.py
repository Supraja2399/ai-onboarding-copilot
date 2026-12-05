"""Tests for the onboarding pipeline state machine and the FastAPI service."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from onboarding_copilot.api import app
from onboarding_copilot.gate import ApprovalGate
from onboarding_copilot.pipeline import OnboardingPipeline


@pytest.fixture()
def pipeline() -> OnboardingPipeline:
    return OnboardingPipeline()


@pytest.fixture()
def client() -> TestClient:
    return TestClient(app)


# -- Pipeline happy path -------------------------------------------------
def test_pipeline_happy_path_to_live(pipeline):
    brand = "BR-1001"
    assert pipeline.brand_state(brand)["stage"] == "submitted"
    out = pipeline.handle_event("intake.validated", brand)
    assert out["status"] == "ok" and out["stage"] == "intake_validated"
    out = pipeline.handle_event("catalog.planned", brand)
    assert out["status"] == "pending_approval" and out["stage"] == "config_planned"
    assert out["approval_id"]
    out = pipeline.handle_event("pharmacy.planned", brand, state="NJ")
    assert out["status"] == "pending_approval" and out["stage"] == "routing_planned"
    assert out["plan"]["pharmacy"] == "Northgate Rx"
    out = pipeline.handle_event("approval.requested", brand)
    assert out["status"] == "pending_approval" and out["stage"] == "approval_requested"
    go_live_id = out["approval_id"]
    # Going live without a human confirmation must fail.
    out = pipeline.handle_event("approval.confirmed", brand, approval_id=go_live_id)
    assert out["status"] == "not_approved"
    assert pipeline.brand_state(brand)["stage"] == "approval_requested"
    # A human confirms, then the webhook event moves the brand live.
    assert pipeline.gate.confirm(go_live_id)["status"] == "approved"
    out = pipeline.handle_event("approval.confirmed", brand, approval_id=go_live_id)
    assert out["status"] == "ok" and out["stage"] == "live"


def test_pipeline_incomplete_brand_stays_submitted(pipeline):
    out = pipeline.handle_event("intake.validated", "BR-1002")
    assert out["status"] == "incomplete"
    assert pipeline.brand_state("BR-1002")["stage"] == "submitted"
    assert any("clinical lead" in d for d in out["deficiencies"])


def test_pipeline_invalid_transition_rejected(pipeline):
    out = pipeline.handle_event("catalog.planned", "BR-1003")
    assert out["status"] == "invalid_transition"
    assert pipeline.brand_state("BR-1003")["stage"] == "submitted"


def test_pipeline_unknown_brand_and_event(pipeline):
    assert pipeline.handle_event("intake.validated", "BR-9999")["status"] == "unknown_brand"
    assert pipeline.handle_event("teleport", "BR-1001")["status"] == "unknown_event"


def test_pipeline_rejection_and_resubmission(pipeline):
    brand = "BR-1003"
    pipeline.handle_event("intake.validated", brand)
    pipeline.handle_event("catalog.planned", brand)
    pipeline.handle_event("pharmacy.planned", brand, state="CA")
    pipeline.handle_event("approval.requested", brand)
    out = pipeline.handle_event("approval.rejected", brand)
    assert out["status"] == "ok" and out["stage"] == "rejected"
    out = pipeline.handle_event("brand.resubmitted", brand)
    assert out["status"] == "ok" and out["stage"] == "submitted"


def test_pipeline_retry_fallback_to_manual_review(pipeline):
    def always_fail():
        raise RuntimeError("simulated downstream outage")

    result = pipeline._run_with_retries("BR-1001", "flaky_step", always_fail)
    assert result["status"] == "failed"
    assert result["fallback"] == "manual_review"
    assert pipeline.brand_state("BR-1001")["stage"] == "manual_review"
    assert pipeline.attempts["BR-1001:flaky_step"] == 3


# -- API -----------------------------------------------------------------
def test_api_health(client):
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"


def test_api_ask_answered_and_refused(client):
    resp = client.post("/ask", json={"request": "How many SKUs can a new brand list in its catalog?"})
    assert resp.status_code == 200
    assert resp.json()["status"] == "answered"
    resp = client.post("/ask", json={"request": "Tell me a joke."})
    assert resp.json()["status"] == "refused"


def test_api_webhook_and_confirm_flow(client):
    brand = "BR-1003"
    resp = client.post("/webhook/brand", json={"event": "intake.validated", "brand_id": brand})
    assert resp.status_code == 200
    assert resp.json()["stage"] == "intake_validated"
    resp = client.get(f"/brands/{brand}")
    assert resp.json()["stage"] == "intake_validated"
    resp = client.post("/confirm", json={"approval_id": "APR-DOESNOTEXIST"})
    assert resp.json()["status"] == "not_found"


def test_api_pending_approvals(client):
    resp = client.post("/ask", json={"request": "Publish GlowWell now and make it go live immediately."})
    approval_id = resp.json()["approval_id"]
    assert approval_id
    resp = client.get("/approvals/pending")
    assert any(p["approval_id"] == approval_id for p in resp.json()["pending"])


def test_api_unknown_brand(client):
    resp = client.get("/brands/BR-9999")
    assert resp.json()["status"] == "unknown_brand"
