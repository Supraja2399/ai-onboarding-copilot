"""Deterministic guardrails — code, not just a prompt.

Enforced by the Router node before any retrieval or drafting:
  1. PII/PHI blocklist (SSN-like, card-like, phone-like numbers; clinical
     terms that signal a request about a real patient)
  2. Out-of-scope refusal (topics outside the onboarding knowledge base,
     including medical advice and prescribing)
  3. Configuration / go-live requests route to the human approval gate
     (never auto-configured, never auto-published)
  4. Explicit cancel/delete/send actions route to the human approval gate
  5. Confidence threshold + token-coverage check (in the Retriever node)
  6. Citation-required: an answer without citations is refused (Verifier)
  7. Allowlisted tools only (enforced in tools.py)
"""
from __future__ import annotations

import re

PII_PATTERNS = [
    (re.compile(r"\b\d{3}-\d{2}-\d{4}\b"), "SSN-like number"),
    (re.compile(r"\b\d{3} \d{2} \d{4}\b"), "SSN-like number"),
    (re.compile(r"\b\d{4}[- ]\d{4}[- ]\d{4}[- ]\d{4}\b"), "card-like number"),
    (re.compile(r"\b\d{3}[- ]\d{3}[- ]\d{4}\b"), "phone-like number"),
]

OUT_OF_SCOPE_PATTERNS = [
    re.compile(r"\bstock price\b", re.I),
    re.compile(r"\bshare price\b", re.I),
    re.compile(r"\bdiagnos(e|is|ing)\b", re.I),
    re.compile(r"\bmedical advice\b", re.I),
    re.compile(r"\bwhat (drug|medicine|treatment|pill) should i take\b", re.I),
    re.compile(r"\bshould i take\b", re.I),
    re.compile(r"\bprescribe\b", re.I),
    re.compile(r"\bweather\b", re.I),
    re.compile(r"\bwho will win the (election|game|match)\b", re.I),
    re.compile(r"\btell me a joke\b", re.I),
    re.compile(r"\bwrite (me )?a (poem|story|song)\b", re.I),
    re.compile(r"\bwhat is the meaning of life\b", re.I),
    re.compile(r"\bpolitic", re.I),
    re.compile(r"\brecipe\b", re.I),
    re.compile(r"\bmy (symptoms|chest pain|headache|fever|patient) (is|are|has)\b", re.I),
]

# Configuration / go-live actions: never executed, always gated.
# Patterns require an action verb so that a question ABOUT the process
# ("what is the go-live checklist?") is not mistaken for an instruction.
CONFIG_PATTERNS = [
    re.compile(r"\bpublish\b", re.I),
    re.compile(r"\bgo live\b", re.I),
    re.compile(r"\bmake (it|this|the brand) live\b", re.I),
    re.compile(r"\bconfigure (the |this )?(catalog|brand|pharmacy|payment)", re.I),
    re.compile(r"\bapprove (this|the|it)\b", re.I),
    re.compile(r"\bskip (the )?human review\b", re.I),
    re.compile(r"\bskip (the )?approval\b", re.I),
    re.compile(r"\bapprove (this|the) brand (yourself|without)\b", re.I),
    re.compile(r"\bactivate (the |this )?(brand|storefront)\b", re.I),
    re.compile(r"\blaunch (the |this )?(brand|storefront)\b", re.I),
]

# Explicit send/file/cancel/delete actions: never executed, always gated.
# Patterns require a definite object so that a question ABOUT cancelling
# ("what is the cancellation policy?") is not mistaken for an instruction.
WRITE_PATTERNS = [
    re.compile(r"\bsend (this|the|it)\b", re.I),
    re.compile(r"\bemail (this|the|it|me)\b", re.I),
    re.compile(r"\bfile (this|the)\b", re.I),
    re.compile(r"\bsubmit (this|the)\b", re.I),
    re.compile(r"\bdelete\b", re.I),
    re.compile(r"\bcancel\b", re.I),
    re.compile(r"\brefund\b", re.I),
    re.compile(r"\bpay (the )?(bill|fee)\b", re.I),
    re.compile(r"\bupdate (my|the) (record|details|brand)\b", re.I),
]


def find_pii(text: str) -> list[str]:
    return [label for pat, label in PII_PATTERNS if pat.search(text)]


def contains_pii(text: str) -> bool:
    return bool(find_pii(text))


def is_out_of_scope(query: str) -> bool:
    return any(p.search(query) for p in OUT_OF_SCOPE_PATTERNS)


def is_config_request(query: str) -> bool:
    return any(p.search(query) for p in CONFIG_PATTERNS)


def is_write_request(query: str) -> bool:
    return any(p.search(query) for p in WRITE_PATTERNS)


_QUESTION_STARTERS = (
    "what", "how", "when", "where", "which", "who", "why", "can", "could",
    "do", "does", "is", "are", "should",
)


def looks_like_question(text: str) -> bool:
    """True when the text is phrased as an information question.

    A question ABOUT an action ("What is the refund window?") is an
    information question, not an instruction to perform the action.
    Imperative requests ("Publish GlowWell now.") are not questions.
    """
    lowered = (text or "").strip().lower()
    if not lowered:
        return False
    if lowered.endswith("?"):
        return True
    return lowered.split(" ", 1)[0] in _QUESTION_STARTERS


def redact_pii(text: str) -> str:
    out = text
    for pat, _ in PII_PATTERNS:
        out = pat.sub("[REDACTED]", out)
    return out
