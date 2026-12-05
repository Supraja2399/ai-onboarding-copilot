"""FastAPI service: the onboarding webhook loop (local simulation).

Endpoints:
  GET  /health
  POST /webhook/brand  {event, brand_id, ...} — drives the pipeline
  POST /ask            {request} — ask the copilot (info or config plan)
  POST /confirm        {approval_id} — a human confirms an approval
                          (audit-log only; nothing is applied here)
  GET  /brands/{brand_id} — onboarding stage for a brand
  GET  /approvals/pending — approvals waiting on a human

This is a simulation: there is no real telehealth platform, no real
brand, and no real payment or pharmacy system behind these endpoints.
"""
from __future__ import annotations

from fastapi import FastAPI
from pydantic import BaseModel

from .config import PIPELINE_STAGES
from .gate import ApprovalGate
from .graph import OnboardingCopilot
from .pipeline import OnboardingPipeline

app = FastAPI(title="AI Onboarding Copilot (simulation)")

_GATE = ApprovalGate()
_COPILOT = OnboardingCopilot(gate=_GATE)
_PIPELINE = OnboardingPipeline(gate=_GATE)


class WebhookEvent(BaseModel):
    event: str
    brand_id: str
    requested_skus: int | None = None
    state: str | None = None
    approval_id: str | None = None


class AskRequest(BaseModel):
    request: str


class ConfirmRequest(BaseModel):
    approval_id: str


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "service": "ai-onboarding-copilot", "simulation": True}


@app.post("/webhook/brand")
def webhook_brand(event: WebhookEvent) -> dict:
    return _PIPELINE.handle_event(
        event.event,
        event.brand_id,
        requested_skus=event.requested_skus,
        state=event.state,
        approval_id=event.approval_id,
    )


@app.post("/ask")
def ask(req: AskRequest) -> dict:
    return _COPILOT.ask(req.request)


@app.post("/confirm")
def confirm(req: ConfirmRequest) -> dict:
    # Audit-log only: confirming records the human decision. It does not
    # configure, route, or publish anything; the pipeline only moves a
    # brand to "live" when it sees an approval.confirmed webhook event
    # for an approval a human has confirmed.
    return _COPILOT.confirm(req.approval_id)


@app.get("/brands/{brand_id}")
def brand_status(brand_id: str) -> dict:
    return _PIPELINE.brand_state(brand_id)


@app.get("/approvals/pending")
def pending_approvals() -> dict:
    return {"pending": _GATE.list_pending()}


@app.get("/pipeline/stages")
def stages() -> dict:
    return {"stages": PIPELINE_STAGES}
