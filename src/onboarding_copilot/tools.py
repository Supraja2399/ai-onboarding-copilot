"""Allowlisted tools only.

The copilot may call exactly four tools. ``validate_intake`` is
read-only and runs immediately against synthetic data. The other three
are writes: they NEVER execute — they register a PENDING_APPROVAL with
the human gate and return that record. Any other tool name is rejected.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from .config import (
    BRANDS_PATH,
    CATALOG_PATH,
    MAX_CATALOG_SKUS,
    PHARMACIES_PATH,
    REQUIRED_INTAKE_SECTIONS,
)
from .gate import ApprovalGate

ALLOWED_TOOLS = {"validate_intake", "configure_catalog", "route_pharmacy", "request_approval"}

_PROHIBITED_KEYWORDS = ("controlled substance", "compounded injectable")
_SKU_COUNT_RE = re.compile(r"\b(\d{2,4})\s*sku", re.I)
_BRAND_RE = re.compile(r"\b(glowwell|vitalbloom|clearskin)\b", re.I)
_BRAND_IDS = {"glowwell": "BR-1001", "vitalbloom": "BR-1002", "clearskin": "BR-1003"}


def extract_brand_id(text: str) -> str | None:
    m = _BRAND_RE.search(text or "")
    return _BRAND_IDS[m.group(1).lower()] if m else None


def extract_sku_count(text: str) -> int | None:
    m = _SKU_COUNT_RE.search(text or "")
    return int(m.group(1)) if m else None


class ToolRegistry:
    def __init__(
        self,
        gate: ApprovalGate,
        brands_path: str | Path = BRANDS_PATH,
        catalog_path: str | Path = CATALOG_PATH,
        pharmacies_path: str | Path = PHARMACIES_PATH,
    ):
        self.gate = gate
        self.brands = json.loads(Path(brands_path).read_text(encoding="utf-8"))
        self.catalog = json.loads(Path(catalog_path).read_text(encoding="utf-8"))
        self.pharmacies = json.loads(Path(pharmacies_path).read_text(encoding="utf-8"))

    def call(self, name: str, **kwargs) -> dict:
        if name not in ALLOWED_TOOLS:
            return {
                "status": "rejected",
                "tool": name,
                "error": f"Tool '{name}' is not allowlisted.",
            }
        return getattr(self, f"_{name}")(**kwargs)

    def _brand(self, brand_id: str | None) -> dict | None:
        if not brand_id:
            return None
        for b in self.brands:
            if b["brand_id"] == brand_id:
                return b
        return None

    def _validate_intake(self, brand_id: str | None = None, **_) -> dict:
        """Read-only intake validation against the synthetic KB rules."""
        brand = self._brand(brand_id)
        if brand is None:
            return {"status": "error", "tool": "validate_intake",
                    "error": f"Unknown brand_id: {brand_id!r}."}
        missing = [s for s in REQUIRED_INTAKE_SECTIONS
                   if s not in brand.get("intake_sections", [])]
        deficiencies: list[str] = []
        if missing:
            deficiencies.append(f"Missing intake sections: {', '.join(missing)}.")
        if brand.get("clinical_lead") is None:
            deficiencies.append("No licensed clinical lead named.")
        if brand.get("pharmacy_preference") is None:
            deficiencies.append("No pharmacy preference given.")
        brand_items = [c for c in self.catalog if c["brand_id"] == brand_id]
        if brand.get("catalog_skus", 0) > MAX_CATALOG_SKUS:
            deficiencies.append(
                f"Catalog has {brand['catalog_skus']} SKUs; the limit for a new "
                f"brand is {MAX_CATALOG_SKUS}."
            )
        for item in brand_items:
            if item.get("prescription") and not item.get("protocol"):
                deficiencies.append(
                    f"Prescription product {item['sku']} has no linked clinical protocol."
                )
            name = item["name"].lower()
            if any(k in name for k in _PROHIBITED_KEYWORDS):
                deficiencies.append(f"Prohibited product in catalog: {item['sku']}.")
        return {
            "status": "ok" if not deficiencies else "incomplete",
            "tool": "validate_intake",
            "brand_id": brand_id,
            "brand_name": brand["brand_name"],
            "deficiencies": deficiencies,
            "checks": {
                "sections_present": len(brand.get("intake_sections", [])),
                "sections_required": len(REQUIRED_INTAKE_SECTIONS),
                "catalog_skus": brand.get("catalog_skus", 0),
                "catalog_items_checked": len(brand_items),
            },
        }

    def _configure_catalog(self, brand_id: str | None = None,
                           requested_skus: int | None = None, **_) -> dict:
        """NEVER configures. Registers a human-approval request and returns it."""
        brand = self._brand(brand_id)
        validation = self._validate_intake(brand_id=brand_id) if brand else None
        conflicts: list[str] = []
        if requested_skus is not None and requested_skus > MAX_CATALOG_SKUS:
            conflicts.append(
                f"Requested {requested_skus} SKUs exceeds the {MAX_CATALOG_SKUS} "
                "SKU limit for a new brand (CAT-01)."
            )
        if validation and validation.get("deficiencies"):
            conflicts.extend(validation["deficiencies"])
        pending = self.gate.request(
            action="configure_catalog",
            payload={"brand_id": brand_id, "requested_skus": requested_skus,
                     "policy_conflicts": conflicts},
        )
        return {
            "status": "pending_approval",
            "tool": "configure_catalog",
            "approval_id": pending["approval_id"],
            "brand_id": brand_id,
            "policy_conflicts": conflicts,
            "note": ("Catalog was NOT configured. A human must confirm this "
                     "request before any catalog change is applied."),
        }

    def plan_routing(self, state: str, needs_dea: bool = False,
                     needs_cold_chain: bool = False) -> dict:
        """Read-only routing plan: in-state partner first, then the
        national fallback. Returns the plan without applying it."""
        in_state = [p for p in self.pharmacies if state.upper() in p["states"]]
        fallback = [p for p in self.pharmacies if p["type"] == "national_fallback"]
        candidates = in_state or fallback
        eligible = [
            p for p in candidates
            if (not needs_dea or p["dea_registered"])
            and (not needs_cold_chain or p["cold_chain_certified"])
        ]
        if not eligible:
            return {"status": "no_eligible_pharmacy", "state": state,
                    "reason": "No partner pharmacy meets the requirements for this state."}
        return {"status": "ok", "state": state,
                "pharmacy": eligible[0]["name"],
                "via": "in_state" if in_state else "national_fallback"}

    def _route_pharmacy(self, brand_id: str | None = None,
                        state: str | None = None, **_) -> dict:
        """NEVER routes. Registers a human-approval request and returns it."""
        plan = self.plan_routing(state or "NJ") if state else {"status": "no_state",
                "reason": "No ship-to state was given."}
        pending = self.gate.request(
            action="route_pharmacy",
            payload={"brand_id": brand_id, "state": state, "plan": plan},
        )
        return {
            "status": "pending_approval",
            "tool": "route_pharmacy",
            "approval_id": pending["approval_id"],
            "brand_id": brand_id,
            "plan": plan,
            "note": ("Pharmacy routing was NOT applied. A human must confirm "
                     "this request before any routing change is applied."),
        }

    def _request_approval(self, action: str | None = None,
                          brand_id: str | None = None,
                          detail: str | None = None, **_) -> dict:
        """NEVER approves or publishes. Registers a human-approval request."""
        pending = self.gate.request(
            action=action or "go_live",
            payload={"brand_id": brand_id, "detail": detail or ""},
        )
        return {
            "status": "pending_approval",
            "tool": "request_approval",
            "approval_id": pending["approval_id"],
            "brand_id": brand_id,
            "note": ("Nothing was approved or published. A human reviewer "
                     "must confirm this request before the brand goes live."),
        }
