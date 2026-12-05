"""Configuration and paths for the AI Onboarding Copilot.

All data is synthetic and lives in the repo. The audit log goes to a
runtime location outside the repo so the repo never accumulates run
state. No API keys are read or used anywhere in the default path.
"""
from __future__ import annotations

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
DATA_DIR = REPO_ROOT / "data" / "synthetic"
DOCS_PATH = DATA_DIR / "docs.json"
BRANDS_PATH = DATA_DIR / "brands.json"
CATALOG_PATH = DATA_DIR / "catalog.json"
PHARMACIES_PATH = DATA_DIR / "pharmacies.json"

# Audit log: JSONL, outside the repo (mirrors the Telnyx build).
AUDIT_LOG_PATH = Path("/tmp/bask-onboarding-audit.jsonl")

# Retrieval thresholds (same discipline as the Telnyx build).
CONFIDENCE_THRESHOLD = 0.20
MIN_TOKEN_COVERAGE = 2
TOP_K = 3

# Domain constants from the synthetic knowledge base.
MAX_CATALOG_SKUS = 200
REQUIRED_INTAKE_SECTIONS = [
    "brand", "tax", "contact", "catalog", "payment", "pharmacy", "clinical_lead",
]
PIPELINE_STAGES = [
    "submitted",
    "intake_validated",
    "config_planned",
    "routing_planned",
    "approval_requested",
    "live",
]
