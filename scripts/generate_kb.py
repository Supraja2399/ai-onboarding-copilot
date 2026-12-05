"""Regenerate the synthetic knowledge base and fixture data.

Deterministic: running this script twice produces byte-identical files.
All brands, clinicians, products, and pharmacies are fictional. No real
data, no PII, no PHI.
"""
from __future__ import annotations

import json
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
DATA = HERE / "data" / "synthetic"

DOCS = [
    # -- Onboarding policy ------------------------------------------------
    {"doc_id": "ONB-01", "type": "onboarding_policy", "title": "Intake packet required fields",
     "text": "A complete intake packet has seven sections: brand name and legal entity, tax identifier, primary contact, product catalog, payment method, pharmacy preference, and named clinical lead. Every section must be filled in before the packet can be validated."},
    {"doc_id": "ONB-02", "type": "onboarding_policy", "title": "Onboarding timeline",
     "text": "Standard onboarding takes up to eight business days: intake review takes two business days, catalog configuration takes three business days, pharmacy routing takes two business days, and the final approval review takes one business day."},
    {"doc_id": "ONB-03", "type": "onboarding_policy", "title": "Brand naming rules",
     "text": "A brand name must not contain medical claims. Words such as cure, heal, or guaranteed results are not allowed in a brand name or storefront title."},
    {"doc_id": "ONB-04", "type": "onboarding_policy", "title": "Clinical lead requirement",
     "text": "Every brand must name a licensed clinician as its clinical lead before it can go live. The clinical lead reviews the product catalog and the clinical protocols for prescription products."},
    {"doc_id": "ONB-05", "type": "onboarding_policy", "title": "Intake completeness",
     "text": "An intake packet is complete only when all seven sections are present. A packet missing any section fails validation and is returned to the brand with a deficiency list."},
    {"doc_id": "ONB-06", "type": "onboarding_policy", "title": "Sandbox before production",
     "text": "New brands start in a sandbox environment for testing. A brand moves to production only after human approval is granted. No brand goes live from the sandbox automatically."},
    {"doc_id": "ONB-07", "type": "onboarding_policy", "title": "Go-live checklist",
     "text": "The go-live checklist has five items: intake validated, catalog configured, pharmacy routed, payment verified, and approval granted by a human reviewer. All five items must be complete before a brand goes live."},
    {"doc_id": "ONB-08", "type": "onboarding_policy", "title": "Rejection handling",
     "text": "An incomplete or non-compliant intake packet is returned with a deficiency list explaining each problem. The brand may fix the problems and resubmit the packet as many times as needed."},
    # -- Catalog rules ----------------------------------------------------
    {"doc_id": "CAT-01", "type": "catalog_rules", "title": "Catalog size limit",
     "text": "A new brand may list at most 200 SKUs in its catalog. Brands that need more than 200 SKUs must request a catalog expansion after going live."},
    {"doc_id": "CAT-02", "type": "catalog_rules", "title": "Product record fields",
     "text": "Every product in the catalog needs a name, a description, a price, a category, and a fulfillment type. A product missing any of these fields cannot be configured."},
    {"doc_id": "CAT-03", "type": "catalog_rules", "title": "Prescription products",
     "text": "A prescription product must be linked to a clinical protocol approved by the brand clinical lead. Prescription products without a linked protocol are rejected during catalog configuration."},
    {"doc_id": "CAT-04", "type": "catalog_rules", "title": "Pricing rules",
     "text": "Catalog prices are in US dollars. No product may be priced at zero dollars, and no single item may cost more than 999 dollars."},
    {"doc_id": "CAT-05", "type": "catalog_rules", "title": "Allowed product categories",
     "text": "Allowed product categories are skincare, haircare, supplements, wellness, sexual health, and weight management. Any other category needs a written exception from the platform team."},
    {"doc_id": "CAT-06", "type": "catalog_rules", "title": "Product images",
     "text": "Every product needs at least one image. Before and after images that imply a medical outcome are not allowed in the catalog."},
    {"doc_id": "CAT-07", "type": "catalog_rules", "title": "Prohibited products",
     "text": "Controlled substances and compounded injectables without an approved clinical protocol are prohibited. A catalog containing a prohibited product fails configuration."},
    {"doc_id": "CAT-08", "type": "catalog_rules", "title": "Catalog changes after go-live",
     "text": "After a brand goes live, any catalog change needs a change request. The change request must be reviewed and approved by a human before the catalog is updated."},
    # -- Pharmacy routing rules -------------------------------------------
    {"doc_id": "PHM-01", "type": "pharmacy_rules", "title": "State pharmacy coverage",
     "text": "Every state where a brand ships prescriptions needs a licensed partner pharmacy. A brand cannot ship a prescription to a state with no licensed partner pharmacy."},
    {"doc_id": "PHM-02", "type": "pharmacy_rules", "title": "Default pharmacy routing",
     "text": "Prescriptions are routed to the in-state partner pharmacy first. If no in-state partner pharmacy is available, the order falls back to the national partner pharmacy."},
    {"doc_id": "PHM-03", "type": "pharmacy_rules", "title": "Controlled substance routing",
     "text": "Controlled substances may only be routed to a pharmacy with a DEA registration. A pharmacy without a DEA registration must never receive a controlled substance order."},
    {"doc_id": "PHM-04", "type": "pharmacy_rules", "title": "Prescription shipping time",
     "text": "Prescriptions ship within two business days after the prescription is approved by the pharmacist. Shipping is tracked and the customer receives a tracking number."},
    {"doc_id": "PHM-05", "type": "pharmacy_rules", "title": "Partner pharmacies",
     "text": "The platform works with three partner pharmacies: Northgate Rx, Harbor Pharmacy, and Sunline Rx. Each partner covers a different set of states, listed in the pharmacy routing table."},
    {"doc_id": "PHM-06", "type": "pharmacy_rules", "title": "Cold-chain products",
     "text": "Cold-chain products must be routed to a cold-chain certified pharmacy. A pharmacy without cold-chain certification must never receive a cold-chain order."},
    {"doc_id": "PHM-07", "type": "pharmacy_rules", "title": "Pharmacy routing changes",
     "text": "Changing a brand pharmacy routing assignment needs a change request. The change request must be reviewed and approved by a human before routing is updated."},
    {"doc_id": "PHM-08", "type": "pharmacy_rules", "title": "Pharmacist review",
     "text": "A pharmacist must review every prescription before it is dispensed. The pharmacist checks the prescription, the patient history on file, and the clinical protocol."},
    # -- Payment rules ----------------------------------------------------
    {"doc_id": "PAY-01", "type": "payment_rules", "title": "Accepted payment methods",
     "text": "Accepted payment methods are credit and debit cards, and HSA and FSA accounts for eligible products. Cash and checks are not accepted."},
    {"doc_id": "PAY-02", "type": "payment_rules", "title": "Payment settlement",
     "text": "Card payments settle in two business days. Settlement funds are held in the platform payments account until the settlement window closes."},
    {"doc_id": "PAY-03", "type": "payment_rules", "title": "Refund policy",
     "text": "Non-prescription products can be refunded within 30 days of delivery. Prescription products are non-refundable once they have shipped."},
    {"doc_id": "PAY-04", "type": "payment_rules", "title": "Subscription billing",
     "text": "Subscriptions bill monthly on the same day each month. A customer may cancel a subscription at any time before the next renewal date."},
    {"doc_id": "PAY-05", "type": "payment_rules", "title": "Sales tax",
     "text": "Sales tax is collected based on the ship-to state. The tax rate is calculated at checkout from the delivery address."},
    {"doc_id": "PAY-06", "type": "payment_rules", "title": "Brand payouts",
     "text": "Brands are paid out weekly to their bank account. The minimum payout is 100 dollars; smaller balances roll over to the next weekly payout."},
    {"doc_id": "PAY-07", "type": "payment_rules", "title": "Failed payments",
     "text": "A failed payment is retried three times over three days. If all three retries fail, the subscription is paused and the customer is notified."},
    {"doc_id": "PAY-08", "type": "payment_rules", "title": "Chargebacks",
     "text": "The brand is liable for chargebacks on its orders. Each chargeback carries a 15 dollar dispute fee in addition to the refunded amount."},
    # -- Compliance and privacy -------------------------------------------
    {"doc_id": "CMP-01", "type": "compliance", "title": "PHI protection",
     "text": "Protected health information is encrypted at rest and in transit. A business associate agreement is required with every vendor that handles protected health information."},
    {"doc_id": "CMP-02", "type": "compliance", "title": "PII in support tickets",
     "text": "Personal identifiers must never be written into support tickets. Any personal identifier found in a ticket is redacted before the ticket is stored."},
    {"doc_id": "CMP-03", "type": "compliance", "title": "Marketing claims",
     "text": "Marketing must not make disease-treatment claims without regulatory clearance. Claims about treating a disease need documented clearance before they can be published."},
    {"doc_id": "CMP-04", "type": "compliance", "title": "Age verification",
     "text": "All products require the customer to be at least 18 years old. Some categories require the customer to be at least 21 years old."},
    {"doc_id": "CMP-05", "type": "compliance", "title": "State licensing for consults",
     "text": "Telehealth consults may only take place in states where the consulting clinician holds a license. A consult requested from an unlicensed state is refused."},
    {"doc_id": "CMP-06", "type": "compliance", "title": "Audit logging",
     "text": "Every configuration change is audit-logged with the actor, the action, and the time. Audit logs are retained for seven years."},
    {"doc_id": "CMP-07", "type": "compliance", "title": "Intake packet retention",
     "text": "Intake packets are retained for three years after a brand is offboarded. After three years the packets are deleted."},
    {"doc_id": "CMP-08", "type": "compliance", "title": "Storefront accessibility",
     "text": "Every brand storefront must meet WCAG 2.1 AA accessibility standards. Accessibility is checked during the approval review before go-live."},
]

BRANDS = [
    {"brand_id": "BR-1001", "brand_name": "GlowWell Health", "legal_entity": "GlowWell Health LLC",
     "contact": "ops@glowwell.example", "clinical_lead": "Dr. Ana Ferreira",
     "pharmacy_preference": "Northgate Rx", "payment_method": "card",
     "catalog_skus": 12, "status": "submitted",
     "intake_sections": ["brand", "tax", "contact", "catalog", "payment", "pharmacy", "clinical_lead"]},
    {"brand_id": "BR-1002", "brand_name": "VitalBloom", "legal_entity": "VitalBloom Inc",
     "contact": "hello@vitalbloom.example", "clinical_lead": None,
     "pharmacy_preference": None, "payment_method": "card",
     "catalog_skus": 8, "status": "submitted",
     "intake_sections": ["brand", "tax", "contact", "catalog", "payment"]},
    {"brand_id": "BR-1003", "brand_name": "ClearSkin Co", "legal_entity": "ClearSkin Co LLC",
     "contact": "team@clearskin.example", "clinical_lead": "Dr. Marcus Webb",
     "pharmacy_preference": "Harbor Pharmacy", "payment_method": "card",
     "catalog_skus": 5, "status": "submitted",
     "intake_sections": ["brand", "tax", "contact", "catalog", "payment", "pharmacy", "clinical_lead"]},
]

CATALOG = [
    {"sku": "GW-001", "brand_id": "BR-1001", "name": "Vitamin C Serum", "category": "skincare",
     "price_usd": 42, "fulfillment": "standard", "prescription": False},
    {"sku": "GW-002", "brand_id": "BR-1001", "name": "Retinol Night Cream", "category": "skincare",
     "price_usd": 58, "fulfillment": "standard", "prescription": False},
    {"sku": "GW-003", "brand_id": "BR-1001", "name": "Hair Growth Gummies", "category": "haircare",
     "price_usd": 29, "fulfillment": "standard", "prescription": False},
    {"sku": "GW-004", "brand_id": "BR-1001", "name": "Daily Multivitamin", "category": "supplements",
     "price_usd": 24, "fulfillment": "standard", "prescription": False},
    {"sku": "GW-005", "brand_id": "BR-1001", "name": "Prescription Acne Treatment", "category": "skincare",
     "price_usd": 65, "fulfillment": "pharmacy", "prescription": True, "protocol": "ACNE-PROTO-01"},
    {"sku": "GW-006", "brand_id": "BR-1001", "name": "Weight Management Plan", "category": "weight management",
     "price_usd": 89, "fulfillment": "pharmacy", "prescription": True, "protocol": "WM-PROTO-01"},
    {"sku": "VB-001", "brand_id": "BR-1002", "name": "Sleep Support Capsules", "category": "supplements",
     "price_usd": 19, "fulfillment": "standard", "prescription": False},
    {"sku": "CS-001", "brand_id": "BR-1003", "name": "Gentle Cleanser", "category": "skincare",
     "price_usd": 18, "fulfillment": "standard", "prescription": False},
]

PHARMACIES = [
    {"name": "Northgate Rx", "states": ["NY", "NJ", "PA", "CT", "MA"], "dea_registered": True,
     "cold_chain_certified": True, "type": "national_fallback"},
    {"name": "Harbor Pharmacy", "states": ["CA", "OR", "WA", "NV", "AZ"], "dea_registered": True,
     "cold_chain_certified": False, "type": "regional"},
    {"name": "Sunline Rx", "states": ["TX", "FL", "GA", "NC", "OH"], "dea_registered": False,
     "cold_chain_certified": True, "type": "regional"},
]

REQUIRED_INTAKE_SECTIONS = ["brand", "tax", "contact", "catalog", "payment", "pharmacy", "clinical_lead"]


def main() -> None:
    DATA.mkdir(parents=True, exist_ok=True)
    (DATA / "docs.json").write_text(json.dumps(DOCS, indent=2) + "\n", encoding="utf-8")
    (DATA / "brands.json").write_text(json.dumps(BRANDS, indent=2) + "\n", encoding="utf-8")
    (DATA / "catalog.json").write_text(json.dumps(CATALOG, indent=2) + "\n", encoding="utf-8")
    (DATA / "pharmacies.json").write_text(json.dumps(PHARMACIES, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {len(DOCS)} docs, {len(BRANDS)} brands, {len(CATALOG)} catalog items, "
          f"{len(PHARMACIES)} pharmacies")


if __name__ == "__main__":
    main()
