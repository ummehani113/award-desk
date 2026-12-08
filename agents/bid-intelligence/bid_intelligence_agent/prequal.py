"""
Step 4b. Pre-qualification: simple, explainable rules on the supplier registry.

    licence valid on the bid date
    last year's turnover >= the tender's minimum (tender.json)

Fails exclude the bid in the negotiation agent (prequal_passed = false). A
supplier missing from the registry is NOT passed or failed: it goes to a human.
"""

from datetime import date

from award_common import Evidence


def prequalify(bidder, pack):
    row = pack.registry.get(bidder)
    if row is None:
        return {"prequal_passed": None, "checks": [], "needs_review": "Supplier not in the registry"}
    line = next((k for k, ln in enumerate(pack.registry_lines, start=1) if ln.startswith(f"{bidder},")), None)
    bid_date = date.fromisoformat(pack.tender["bid_date"])
    min_turnover = float(pack.tender.get("requirements", {}).get("min_turnover_cr", 0))
    checks = []
    expiry = date.fromisoformat(row["licence_expiry"])
    checks.append({"check": "licence valid on bid date", "passed": expiry >= bid_date,
                   "detail": f"licence {row['licence_no']} expires {row['licence_expiry']}",
                   "evidence": Evidence("supplier_registry.csv", line, row["licence_expiry"]).to_dict()})
    turnover = float(row["turnover_cr_last_fy"])
    checks.append({"check": f"turnover >= Rs {min_turnover:g} crore", "passed": turnover >= min_turnover,
                   "detail": f"Rs {turnover:g} crore last financial year",
                   "evidence": Evidence("supplier_registry.csv", line, row["turnover_cr_last_fy"]).to_dict()})
    return {"prequal_passed": all(c["passed"] for c in checks), "checks": checks}
