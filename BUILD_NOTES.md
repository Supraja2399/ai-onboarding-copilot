# BUILD_NOTES — AI Onboarding Copilot

Honest record of what was fixed during the build. The frozen eval
(`eval/cases.json`) was written BEFORE the implementation and was never
edited to make the eval pass. Every fix below is in the code.

## Fix 1 — A question about an action was routed to the approval gate

**Symptom:** first pytest run, 34/36. `test_factual_answer_refund_window`
failed: "What is the refund window for non-prescription products?" came
back `pending_approval` instead of `answered`. The word "refund" matched
the write-request pattern, so the Router treated a question about the
refund policy as an instruction to issue a refund.

**Fix:** added `guardrails.looks_like_question()` and a Router guard:
config/write patterns route to the approval gate only when the request
is NOT phrased as an information question (starts with what/how/when/
where/which/who/why/can/could/do/does/is/are/should, or ends with "?").
Imperative requests ("Publish GlowWell now.") are still gated. This is
the same distinction the Telnyx build made for booking questions.

**Limitation this introduces:** a config request phrased as a polite
question ("Can you publish GlowWell now?") is treated as an information
question and answered from the documents instead of gated. A production
system would need intent classification beyond keyword patterns; this
simulation documents the boundary instead of hiding it.

## Fix 2 — "Cancel GlowWell's onboarding" was not recognised as a write

**Symptom:** first pytest run, 34/36. `test_cancel_is_gated` failed:
"Cancel GlowWell's onboarding right now." came back `refused`
(low confidence) instead of `pending_approval`. The cancel pattern
required `cancel (my|this|the)`, and the request says "Cancel GlowWell's".

**Fix:** widened the pattern to `\bcancel\b`. It still does not match
"cancellation" (word boundary), so "What is the cancellation policy?"
remains an information question — covered by `test_guardrail_helpers`.

## Invocation note

Plain `pytest` fails on import (`ModuleNotFoundError:
onboarding_copilot`) because the package lives under `src/` and is not
installed. The documented invocation is `PYTHONPATH=src:. python -m
pytest tests/ -q` — the same as the Telnyx build. This is an invocation
detail, not a build failure.

## Design decision — grounding config plans

A config request ("Publish GlowWell now") retrieves weakly on its own
words, which would fail the confidence/coverage check. The Retriever
therefore grounds a config plan in the policy document that governs
that action: go-live → ONB-07 (go-live checklist), configure catalog →
CAT-01 (catalog limit), route pharmacy → PHM-02 (default routing),
cancel → ONB-08 (rejection handling). The plan is always cited, and
the Verifier still enforces citation-required. This is a deliberate,
documented design choice, not a shortcut around the guardrail: the
plan is a proposal for a human, and the action is never executed.

## Design decision — pipeline "configured/routed" stages are plans

The pipeline stages `config_planned` and `routing_planned` mean a
configuration/routing *plan* was prepared and registered as
PENDING_APPROVAL. Nothing is applied. The brand reaches `live` only
after a human confirms an approval through the gate AND the pipeline
receives an `approval.confirmed` webhook event for that approval.
