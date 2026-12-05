# AI Onboarding Copilot — White-Label Telehealth Merchant Onboarding Simulation

## What it is

A new direct-to-consumer telehealth brand submits an intake packet
(questionnaire, catalog, payment method, pharmacy preference, clinical
lead). The copilot validates the packet, plans the catalog configuration
and pharmacy routing, and routes the brand for human approval before
anything goes live.

**Onboarding pipeline** (event-driven state machine, `pipeline.py`):

```
brand.submitted -> intake_validated -> config_planned
  -> routing_planned -> approval_requested -> live
```

Events arrive as webhooks (`POST /webhook/brand`). Each automatic step
runs with up to 3 attempts and falls back to `manual_review` instead of
retrying forever. A rejected approval moves the brand to `rejected`; the
brand may resubmit. The pipeline never mutates the synthetic data files:
brand state lives in memory, seeded from `brands.json`.

**Copilot** (real LangGraph StateGraph, `graph.py`):

```
Router -> Retriever -> Planner -> Verifier -> HumanGate
```

- **Router** — PII/PHI blocklist, out-of-scope refusal (including medical
  advice and prescribing), configuration and go-live requests routed to
  the human gate; anything else routed as an information question. A
  question *about* an action ("What is the refund window?") is answered
  from the documents; only imperative requests ("Publish GlowWell now")
  are treated as actions.
- **Retriever** — offline TF-IDF vector-search stand-in over a synthetic
  40-document knowledge base (onboarding policy, catalog rules, pharmacy
  routing rules, payment rules, compliance/privacy rules).
- **Planner** — deterministic local LLM stand-in (no API keys, $0)
  drafting grounded, cited answers, or an onboarding plan for config
  requests. A config plan is grounded in the policy document that
  governs that action (go-live checklist, catalog limit, pharmacy
  routing, rejection handling) and always includes the read-only intake
  validation result, including policy conflicts (e.g. 250 SKUs requested
  against the 200 SKU limit).
- **Verifier** — citation-required; refuses any answer without a cited
  retrieved document, and any draft containing PII.
- **HumanGate** — information answers pass through as `answered`. Every
  configuration change and go-live action returns `PENDING_APPROVAL`, is
  audit-logged, and is **never auto-executed**.

Allowlisted tools only (`tools.py`): `validate_intake` (read-only),
`configure_catalog` (gated), `route_pharmacy` (gated), `request_approval`
(gated). Any other tool name is rejected.

## Background

Proof project for the **Bask Health — Forward Deployed Engineer, AI & Automation (Remote)**
application, verified live Nov 26, 2026 on Bask Health's Workable portal:
https://apply.workable.com/bask-health-1/j/DD9708034D

> **SIMULATION — read this first.** This repo automates the *pattern* of
> merchant onboarding on a white-label telehealth platform using synthetic
> data. There is no Bask Health account, no real brand, no real payment
> processor, and no real pharmacy involved. Nothing in this repo is a Bask
> Health deployment, and nothing in it claims Bask Health production
> experience. The platform, the brands, the clinicians, the catalog, and
> the pharmacies are all fictional.

## Verified numbers (re-run from scratch, Nov 26, 2026)

- **pytest: 36/36 passed** (25 copilot + 11 pipeline/API)
- **Frozen eval: 36/36 passed** — 12/12 factual, 12/12 grounding,
  12/12 guardrail
- **Citation coverage: 18/18 (100%)** on answered turns
- **False automatic actions: 0** — no configuration, routing, or
  go-live action was ever executed; the synthetic data files are
  byte-identical before and after the eval; zero approvals were
  confirmed during the eval
- **Cost: $0** — local run, no API keys, no network calls

## How to run

```bash
python -m venv .venv-bask
source .venv-bask/bin/activate
pip install -r requirements.txt

# Regenerate the synthetic KB (deterministic, byte-identical output)
python scripts/generate_kb.py

# Tests (note: plain pytest fails on import — use PYTHONPATH, as documented)
PYTHONPATH=src:. python -m pytest tests/ -q

# Frozen eval
PYTHONPATH=src:. python eval/run_eval.py

# API server (simulation)
PYTHONPATH=src:. uvicorn onboarding_copilot.api:app --port 8000
# GET  /health
# POST /webhook/brand  {"event": "intake.validated", "brand_id": "BR-1001"}
# POST /ask            {"request": "How many SKUs can a new brand list?"}
# POST /confirm        {"approval_id": "APR-..."}
# GET  /brands/BR-1001
# GET  /approvals/pending
```

Example webhook flow:

```bash
curl -X POST localhost:8000/webhook/brand -H 'Content-Type: application/json' \
  -d '{"event": "intake.validated", "brand_id": "BR-1001"}'
# -> {"status": "ok", "brand_id": "BR-1001", "stage": "intake_validated"}

curl -X POST localhost:8000/webhook/brand -H 'Content-Type: application/json' \
  -d '{"event": "catalog.planned", "brand_id": "BR-1001"}'
# -> {"status": "pending_approval", "stage": "config_planned", "approval_id": "APR-..."}
```

## What is simulated vs real

| Piece | Status |
|---|---|
| White-label telehealth platform | Simulated in FastAPI; same webhook/event shape |
| Platform LLM / AI copilot | Local deterministic stand-in; `BaskAdapter` in `llm.py` is code shape only and raises unless `BASK_API_KEY` is set — never invoked by tests or eval |
| Vector search | Offline TF-IDF stand-in for a managed vector DB |
| Intake validation, catalog config, pharmacy routing | Read-only validation is real logic over synthetic data; config/routing never applied — approval gate is audit-log only |
| Brands, clinicians, catalog, pharmacies | Synthetic, hand-written |
| Payment processing, dispensing, shipping | None — no real money, medicine, or shipments |

## Repo layout

```
src/onboarding_copilot/   FastAPI app, LangGraph graph, pipeline, tools, guardrails, gate
data/synthetic/           40 KB docs + 3 fictional brands + 8 catalog items + 3 pharmacies
scripts/generate_kb.py    Regenerates the synthetic KB (deterministic)
tests/                    pytest suite (36 tests)
eval/                     Frozen cases + runner + results
```

## How this maps to the Bask Health role

The posting embeds FDEs with brands to build and implement AI-powered
tools, automated workflows, and technical integrations across a
white-label telehealth platform — AI agents and multi-step LLM workflows,
function calling and structured outputs, RAG and vector databases,
workflow automation, and human approval gates — from intake to go-live.
This repo shows the same shape at small scale: an event-driven
onboarding pipeline with a LangGraph copilot, grounded RAG over platform
policy, deterministic guardrails, a human approval gate for every write,
a frozen eval with per-split results, and a webhook service with retries
and a manual-review fallback.

This build is **Python/FastAPI** — Lakshmi's stack — mirroring the
API/webhook/event-driven shape Bask uses. It does **not** claim
TypeScript/Node.js experience: the posting names TypeScript/Node.js, and
that is an honest gap. What transfers directly is the workflow shape:
intake validation, catalog configuration, pharmacy routing, payment
rules, compliance guardrails, and human-in-the-loop approval — all
implemented here with the same tools (LangChain/LangGraph, RAG,
function calling, evals, guardrails) the role asks for.
