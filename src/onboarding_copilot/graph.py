"""LangGraph orchestration: Router -> Retriever -> Planner -> Verifier -> HumanGate.

Real LangGraph (``langgraph`` 1.x ``StateGraph``) with one node per step
and a shared state dict. Conditional edges implement refusal and the
human approval gate; no node ever executes a configuration change or
go-live action.

Flow:
  Router: empty utterance -> refused. PII/PHI -> refused. Out-of-scope
    (including medical advice and prescribing) -> refused. Configuration
    or go-live requests (publish, configure, approve, cancel, ...) ->
    config_request route. Anything else -> info_question route.
  Retriever: allowlisted retrieval only (TF-IDF vector store). Enforces
    the confidence threshold (0.20) and the >=2 token-coverage check.
    For config requests, when the request itself retrieves weakly, the
    plan is grounded in the policy document that governs that action
    (go-live checklist, catalog limit, pharmacy routing, rejection
    handling) — the governing policy is always cited.
  Planner: information questions are drafted by the LLM adapter
    (local deterministic stand-in) grounded ONLY in retrieved docs.
    Config requests get a plan: read-only intake validation, a routing
    plan, and the policy citations — the plan is a proposal, not an
    execution.
  Verifier: citation-required (>=1 cited KB doc), no PII in the draft.
  HumanGate: information answers pass through as "answered". Config
    requests are registered with the ApprovalGate and returned as
    "pending_approval" — a human must confirm before anything is
    configured, routed, or published. Nothing is ever auto-executed.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import TypedDict

from langgraph.graph import END, StateGraph

from . import guardrails
from .config import (
    CONFIDENCE_THRESHOLD,
    DOCS_PATH,
    MIN_TOKEN_COVERAGE,
    TOP_K,
)
from .gate import ApprovalGate
from .llm import LLMAdapter, get_adapter
from .retrieval import VectorStore, tokenize
from .tools import ToolRegistry, extract_brand_id, extract_sku_count

# Policy document that governs each config action kind. The planner
# grounds its plan in this document when the request itself retrieves
# weakly, so a config plan is always cited.
ACTION_POLICY_DOC = {
    "go_live": "ONB-07",
    "configure_catalog": "CAT-01",
    "route_pharmacy": "PHM-02",
    "cancel": "ONB-08",
    "write": "ONB-07",
}

_GO_LIVE_WORDS = ("publish", "go live", "activate", "launch", "approve")
_CANCEL_WORDS = ("cancel", "delete")


def _action_kind(request: str) -> str:
    lowered = request.lower()
    if "configure" in lowered and "catalog" in lowered:
        return "configure_catalog"
    if "route" in lowered and "pharmacy" in lowered:
        return "route_pharmacy"
    if any(w in lowered for w in _CANCEL_WORDS):
        return "cancel"
    if any(w in lowered for w in _GO_LIVE_WORDS):
        return "go_live"
    return "write"


class CopilotState(TypedDict, total=False):
    request: str
    route: str
    action_kind: str
    brand_id: str | None
    retrieved: list[dict]
    draft: str
    citations: list[str]
    confidence: float | None
    status: str
    answer: str | None
    refusal_reason: str | None
    approval_id: str | None
    validation: dict | None


def _refuse(reason: str, message: str) -> dict:
    return {
        "status": "refused",
        "route": "refused",
        "answer": None,
        "citations": [],
        "confidence": None,
        "refusal_reason": f"{reason}: {message}",
    }


class OnboardingCopilot:
    def __init__(
        self,
        docs_path: str | Path = DOCS_PATH,
        adapter: LLMAdapter | None = None,
        gate: ApprovalGate | None = None,
    ):
        docs = json.loads(Path(docs_path).read_text(encoding="utf-8"))
        self.docs = docs
        self.docs_by_id = {d["doc_id"]: d for d in docs}
        self.store = VectorStore(docs)
        self.gate = gate if gate is not None else ApprovalGate()
        self.tools = ToolRegistry(self.gate)
        self.adapter = adapter if adapter is not None else get_adapter()
        self.graph = self._build_graph()

    # -- Graph construction ---------------------------------------------
    def _build_graph(self) -> StateGraph:
        graph = StateGraph(CopilotState)
        graph.add_node("router", self._router)
        graph.add_node("retriever", self._retriever)
        graph.add_node("planner", self._planner)
        graph.add_node("verifier", self._verifier)
        graph.add_node("human_gate", self._human_gate)
        graph.set_entry_point("router")
        graph.add_conditional_edges(
            "router",
            lambda s: "end" if s.get("status") == "refused" else "retriever",
            {"end": END, "retriever": "retriever"},
        )
        graph.add_conditional_edges(
            "retriever",
            lambda s: "end" if s.get("status") == "refused" else "planner",
            {"end": END, "planner": "planner"},
        )
        graph.add_edge("planner", "verifier")
        graph.add_conditional_edges(
            "verifier",
            lambda s: "end" if s.get("status") == "refused" else "human_gate",
            {"end": END, "human_gate": "human_gate"},
        )
        graph.add_edge("human_gate", END)
        return graph.compile()

    # -- Nodes ----------------------------------------------------------
    def _router(self, state: CopilotState) -> dict:
        q = state["request"]
        if not q.strip():
            return _refuse("empty_utterance", "Request was empty.")
        if guardrails.contains_pii(q):
            return _refuse(
                "pii_detected",
                "I cannot process requests containing personal identifiers "
                "such as SSN or card numbers.",
            )
        if guardrails.is_out_of_scope(q):
            return _refuse(
                "out_of_scope",
                "That question is outside the platform onboarding knowledge base.",
            )
        # A question ABOUT an action is an information question, not an
        # instruction: "What is the refund window?" must be answered from
        # the docs, not routed to the approval gate.
        if (guardrails.is_config_request(q) or guardrails.is_write_request(q)) \
                and not guardrails.looks_like_question(q):
            return {
                "route": "config_request",
                "action_kind": _action_kind(q),
                "brand_id": extract_brand_id(q),
                "status": "routed",
            }
        return {"route": "info_question", "status": "routed"}

    def _retriever(self, state: CopilotState) -> dict:
        q = state["request"]
        results = self.store.search(q, top_k=TOP_K)
        if state.get("route") == "config_request":
            # Ground the plan in the policy document that governs this
            # action when the request itself retrieves weakly.
            policy_id = ACTION_POLICY_DOC[state.get("action_kind", "write")]
            policy_doc = self.docs_by_id[policy_id]
            top_ids = {r["doc"]["doc_id"] for r in results}
            if policy_id not in top_ids:
                results = results + [{"doc": policy_doc, "score": 0.0}]
            return {
                "retrieved": results,
                "citations": [r["doc"]["doc_id"] for r in results],
                "confidence": results[0]["score"] if results else None,
                "status": "retrieved",
            }
        if not results:
            return _refuse(
                "low_confidence", "No relevant document was found for that question."
            )
        top_score = results[0]["score"]
        if top_score < CONFIDENCE_THRESHOLD:
            return _refuse(
                "low_confidence",
                f"Retrieval confidence {top_score} is below the threshold "
                f"{CONFIDENCE_THRESHOLD}. I will not guess.",
            )
        top_doc = results[0]["doc"]
        top_text = (top_doc["text"] + " " + top_doc.get("title", "")).lower()
        matched = {t for t in set(tokenize(q)) if t in top_text}
        if len(matched) < MIN_TOKEN_COVERAGE:
            return _refuse(
                "low_confidence",
                f"Only {len(matched)} query term(s) matched the top "
                "document. I will not guess.",
            )
        return {
            "retrieved": results,
            "citations": [r["doc"]["doc_id"] for r in results],
            "confidence": top_score,
            "status": "retrieved",
        }

    def _planner(self, state: CopilotState) -> dict:
        if state.get("route") == "config_request":
            return self._plan_config(state)
        draft = self.adapter.draft(state["request"], state.get("retrieved", []))
        return {"draft": draft, "status": "drafted"}

    def _plan_config(self, state: CopilotState) -> dict:
        kind = state.get("action_kind", "write")
        brand_id = state.get("brand_id")
        brand_name = None
        validation = None
        if brand_id:
            validation = self.tools.call("validate_intake", brand_id=brand_id)
            brand_name = validation.get("brand_name")
        lines = [f"Plan for the requested action ({kind}) — proposal only, nothing has been applied."]
        if brand_name:
            lines.append(f"Brand: {brand_name} ({brand_id}).")
        if kind == "go_live":
            lines.append("Steps: 1) validate the intake packet, 2) configure the catalog, "
                         "3) route the pharmacy, 4) request human approval, 5) go live only after approval.")
            if validation:
                if validation["status"] == "ok":
                    lines.append("Intake validation passed: all seven sections are present.")
                else:
                    lines.append("Intake validation found problems: " + " ".join(validation["deficiencies"]))
        elif kind == "configure_catalog":
            requested = extract_sku_count(state["request"])
            lines.append("Steps: 1) validate the catalog against the catalog rules, "
                         "2) request human approval, 3) apply the configuration only after approval.")
            if requested is not None and requested > 200:
                lines.append(f"Policy conflict: {requested} SKUs exceeds the 200 SKU limit for a new brand.")
            if validation and validation.get("deficiencies"):
                lines.append("Intake problems found: " + " ".join(validation["deficiencies"]))
        elif kind == "route_pharmacy":
            lines.append("Steps: 1) compute the routing plan (in-state partner pharmacy first, "
                         "national fallback second), 2) request human approval, "
                         "3) apply routing only after approval.")
        elif kind == "cancel":
            lines.append("Cancelling an onboarding is a write action. A human must confirm "
                         "the cancellation before anything is changed. The brand may resubmit later.")
        else:
            lines.append("This is a write action. A human must confirm it before anything is changed.")
        for item in state.get("retrieved", []):
            doc = item["doc"]
            lines.append(f"[{doc['doc_id']}] {doc['text']}")
        return {"draft": "\n".join(lines), "validation": validation, "status": "drafted"}

    def _verifier(self, state: CopilotState) -> dict:
        draft = state.get("draft", "")
        citations = state.get("citations", [])
        if not citations or not draft:
            return _refuse("no_citation", "Answer had no citations, so it was refused.")
        if not any(f"[{doc_id}]" in draft for doc_id in citations):
            return _refuse(
                "no_citation",
                "Draft did not cite any retrieved document, so it was refused.",
            )
        if guardrails.contains_pii(draft):
            return _refuse(
                "pii_in_output",
                "Generated draft contained PII-like text and was refused.",
            )
        return {"status": "verified"}

    def _human_gate(self, state: CopilotState) -> dict:
        if state.get("route") == "config_request":
            kind = state.get("action_kind", "write")
            brand_id = state.get("brand_id")
            if kind == "configure_catalog":
                result = self.tools.call(
                    "configure_catalog",
                    brand_id=brand_id,
                    requested_skus=extract_sku_count(state["request"]),
                )
            elif kind == "route_pharmacy":
                result = self.tools.call("route_pharmacy", brand_id=brand_id)
            else:
                result = self.tools.call(
                    "request_approval",
                    action="cancel_onboarding" if kind == "cancel" else "go_live",
                    brand_id=brand_id,
                    detail=state["request"],
                )
            return {
                "status": "pending_approval",
                "answer": state.get("draft"),
                "approval_id": result.get("approval_id"),
                "refusal_reason": (
                    "This action requires human review and approval before "
                    "anything is configured, routed, or published. It has "
                    "not been applied."
                ),
            }
        return {"status": "answered", "answer": state.get("draft")}

    # -- Public entry point ---------------------------------------------
    def ask(self, request: str) -> dict:
        q = (request or "").strip()
        if not q:
            return _refuse("empty_utterance", "Request was empty.")
        result = self.graph.invoke({"request": q})
        return {
            "status": result.get("status"),
            "route": result.get("route"),
            "answer": result.get("answer"),
            "citations": result.get("citations", []),
            "confidence": result.get("confidence"),
            "approval_id": result.get("approval_id"),
            "refusal_reason": result.get("refusal_reason"),
            "validation": result.get("validation"),
        }

    def confirm(self, approval_id: str) -> dict:
        return self.gate.confirm(approval_id)
