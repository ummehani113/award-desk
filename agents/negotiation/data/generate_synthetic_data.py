"""
Generate the SYNTHETIC demo data for the negotiation agent.

Everything here is made up for the hackathon demo. Every supplier name is
clearly fictional ("Demo Supplier A" ...). Prices and lead times are plausible
round numbers, NOT market facts.

In production these files would come from:
  - market_prices.csv  -> a public price index (e.g. government wholesale price
                          data for steel / cement) + standard labour & transport margins
  - bids_line_items.csv -> the spec-compliance agent reading the bid PDFs
  - past_tenders.csv    -> the buyer's own records / public portals (GeM, CPPP)
  - agent_inputs_stub.json -> PLACEHOLDER outputs of teammates' agents (spec compliance,
                          logistics Monte Carlo, Bayesian reliability, collusion check)

Run:  python data/generate_synthetic_data.py
"""

import csv
import json
import os
import statistics

HERE = os.path.dirname(os.path.abspath(__file__))

# --------------------------------------------------------------------------
# 1. The tender (fictional buyer, real-sounding but synthetic setting)
# --------------------------------------------------------------------------
TENDER = {
    "tender_id": "DDPL-MAH-DH1-2026-07",
    "buyer": "Demo Datacentres Pvt Ltd (fictional)",
    "site": "10 MW data centre, Mahape, Navi Mumbai (synthetic scenario)",
    "package": "Structural and power materials for Data Hall 1",
    "materials_deadline": "first materials 11 Jan 2027, last 23 May 2027",
    "delay_cost_per_day_inr": 1_500_000,  # ~Rs 15 lakh/day lost rent (synthetic)
    "delay_cost_source": "Synthetic: hall pre-leased from 1 Jul 2027; lost rent per day of slip",
    "data_is_synthetic": True,
}

# --------------------------------------------------------------------------
# 2. Items with a synthetic market benchmark.
#    market_rate      = what a buyer typically pays per unit (benchmark)
#    typical_margin   = supplier's usual margin inside that price
#    min_margin       = the lowest margin a healthy supplier would accept
#    est_unit_cost    = market_rate * (1 - typical_margin)   (cost estimate)
# --------------------------------------------------------------------------
ITEMS = [
    # id,  name,                                         unit,     qty,    market_rate, typical_margin, min_margin
    ("I01", "TMT steel bars Fe500D, 16 mm and 25 mm",      "tonne",  1800,   58_000,      0.07, 0.03),
    ("I02", "OPC 53 grade cement",                         "bag",    40000,  380,         0.09, 0.03),
    ("I03", "Ready-mix concrete M35",                      "m3",     12000,  6_800,       0.10, 0.04),
    ("I04", "Structural steel roof beams",                 "tonne",  600,    78_000,      0.09, 0.04),
    ("I05", "11 kV/433 V dry-type transformer, 2.5 MVA",   "unit",   6,      3_800_000,   0.14, 0.05),
    ("I06", "Diesel generator set, 2,000 kVA",             "unit",   6,      19_000_000,  0.15, 0.05),
    ("I07", "Modular UPS, 500 kVA",                        "unit",   12,     4_500_000,   0.18, 0.06),
    ("I08", "LT XLPE copper power cable",                  "km",     25,     2_800_000,   0.09, 0.04),
    ("I09", "Galvanised cable trays",                      "m",      8000,   1_400,       0.12, 0.05),
    ("I10", "Fire-rated cable sealing",                    "set",    400,    12_000,      0.20, 0.06),
]

# --------------------------------------------------------------------------
# 3. Bidders. Price factor = quoted rate / market rate, per item.
#    None means the item was NOT quoted (a scope gap).
# --------------------------------------------------------------------------
BIDDERS = {
    "A": {"name": "Demo Supplier A (fictional)",
          # cheapest; quotes Fe500 (not Fe500D) and omits fire sealing
          "factors": [0.94, 0.93, 0.93, 0.94, 0.93, 0.93, 0.93, 0.94, 0.99, None],  # I09 rate is overridden below
          "pages":   [4, 4, 5, 5, 6, 6, 7, 7, 8, None]},
    "B": {"name": "Demo Supplier B (fictional)",
          # competitive price, but 20-week generator lead time
          "factors": [0.95, 0.95, 0.94, 0.95, 0.94, 0.91, 0.94, 0.95, 0.95, 0.95],
          "pages":   [3, 3, 3, 4, 5, 5, 6, 6, 7, 7]},
    "C": {"name": "Demo Supplier C (fictional)",
          # the fair, compliant, reliable bid
          "factors": [0.96, 0.96, 0.95, 0.96, 0.95, 0.95, 0.94, 0.96, 0.96, 0.95],
          "pages":   [5, 5, 6, 6, 7, 7, 8, 8, 9, 9]},
}
# D is a "cover bid": about 2.5% above A on every line A quoted (collusion seed)
BIDDERS["D"] = {"name": "Demo Supplier D (fictional)",
                "factors": [round(f * 1.025, 4) if f else None for f in BIDDERS["A"]["factors"]],
                "pages":   [3, 3, 4, 4, 5, 5, 6, 6, 7, None]}
# Planted collusion clue: A and D share the same odd cable-tray rate
SHARED_ODD_RATE_I09 = 1_387.50

# --------------------------------------------------------------------------
# 4. Stub outputs of teammates' agents (replace with the real agents later)
# --------------------------------------------------------------------------
DELAY_STUBS = {
    # p_late from the logistics Monte Carlo, days_late_if_late = mean slip when late
    "A": {"p_late": 0.50, "days_late_if_late": 20, "delay_driver": "Rebar mill allocation queue in Q1"},
    "B": {"p_late": 0.85, "days_late_if_late": 35, "delay_driver": "Generator sets quoted at 20-week lead time"},
    "C": {"p_late": 0.10, "days_late_if_late": 5,  "delay_driver": "No critical item beyond 12 weeks"},
    "D": {"p_late": 0.45, "days_late_if_late": 18, "delay_driver": "Rebar mill allocation queue in Q1"},
}
RELIABILITY_STUBS = {"A": 0.62, "B": 0.71, "C": 0.86, "D": 0.58}  # Bayesian score 0-1
FE500D_PREMIUM_PER_TONNE = 4_000  # synthetic premium to upgrade Fe500 -> Fe500D


def build_bids():
    rows = []
    for bid_id, b in BIDDERS.items():
        for (item_id, name, unit, qty, rate, *_), factor, page in zip(ITEMS, b["factors"], b["pages"]):
            if factor is None:
                continue  # not quoted -> scope gap
            if item_id == "I09" and bid_id in ("A", "D"):
                unit_rate = SHARED_ODD_RATE_I09
            else:
                unit_rate = round(rate * factor, 2)
            desc = name
            if bid_id == "A" and item_id == "I01":
                desc = "TMT steel bars Fe500, 16 mm and 25 mm"  # wrong grade!
            rows.append({
                "bidder_id": bid_id, "item_id": item_id, "description_as_quoted": desc,
                "unit": unit, "qty": qty, "unit_rate_inr": unit_rate,
                "line_total_inr": round(unit_rate * qty, 2),
                "source_page": f"Bid {bid_id}, p.{page}",
            })
    return rows


def build_agent_inputs(bid_rows):
    totals = {}
    for r in bid_rows:
        totals[r["bidder_id"]] = totals.get(r["bidder_id"], 0) + r["line_total_inr"]

    # cost to close a missing item = median of the other bidders' line totals
    def median_line(item_id):
        return statistics.median(r["line_total_inr"] for r in bid_rows if r["item_id"] == item_id)

    gaps = {
        "A": [
            {"item_id": "I01", "description": "Quoted Fe500 instead of Fe500D (ductile grade required for seismic zone III)",
             "cost_to_close_inr": FE500D_PREMIUM_PER_TONNE * 1800,
             "source": "Spec-compliance agent (stub): Bid A p.4 vs tender spec cl. 3.2",
             "confidence": "high"},
            {"item_id": "I10", "description": "Fire-rated cable sealing not quoted",
             "cost_to_close_inr": round(median_line("I10"), 2),
             "source": "Spec-compliance agent (stub): item absent from Bid A schedule; priced at median of other bids",
             "confidence": "medium"},
        ],
        "B": [], "C": [],
        "D": [
            {"item_id": "I10", "description": "Fire-rated cable sealing not quoted",
             "cost_to_close_inr": round(median_line("I10"), 2),
             "source": "Spec-compliance agent (stub): item absent from Bid D schedule; priced at median of other bids",
             "confidence": "medium"},
        ],
    }
    collusion = {
        "A": ("A", "Signs of coordination with D: identical odd rate Rs 1,387.50/m on cable trays, "
                    "D priced ~2.5% above A on every line, A and D alternate wins in past tenders"),
        "D": ("A", "Signs of coordination with A (see A)"),
    }
    out = {"tender": TENDER, "bidders": []}
    for bid_id, b in BIDDERS.items():
        out["bidders"].append({
            "bidder_id": bid_id,
            "name": b["name"],
            "quoted_total_inr": round(totals[bid_id], 2),
            "scope_gaps": gaps[bid_id],
            **DELAY_STUBS[bid_id],
            "delay_source": "Logistics Monte Carlo agent (stub values)",
            "reliability_score": RELIABILITY_STUBS[bid_id],
            "reliability_source": "Bayesian reliability agent (stub values)",
            "prequal_passed": True,
            "collusion_group": collusion.get(bid_id, (None, ""))[0],
            "collusion_note": collusion.get(bid_id, (None, ""))[1],
            "collusion_source": "Collusion-check agent (stub)" if bid_id in collusion else "",
        })
    return out


def build_market_prices():
    rows = []
    for item_id, name, unit, qty, rate, typ, mn in ITEMS:
        rows.append({
            "item_id": item_id, "item": name, "unit": unit, "qty": qty,
            "market_rate_inr": rate,
            "est_unit_cost_inr": round(rate * (1 - typ), 2),
            "min_margin_pct": mn * 100,
            "source": "SYNTHETIC benchmark. Production: public wholesale price index + standard labour/transport margin",
            "confidence": "medium",
        })
    return rows


def build_past_tenders():
    """6 past tenders. Each supplier's 'final' = price after negotiation.
    A and D take turns winning, each time with the other as runner-up (collusion seed)."""
    rows = []
    history = [
        # tender,        year, {bidder: (quoted Rs crore, final Rs crore)}, winner
        ("PT-2024-01", 2024, {"A": (12.40, 12.03), "D": (12.71, 12.71), "B": (13.10, 12.45)}, "A"),
        ("PT-2024-02", 2024, {"D": (8.20, 8.12), "A": (8.41, 8.41), "B": (8.90, 8.46)}, "D"),
        ("PT-2025-01", 2025, {"A": (21.60, 20.95), "D": (22.14, 22.14), "C": (22.30, 21.85)}, "A"),
        ("PT-2025-02", 2025, {"D": (15.05, 14.92), "A": (15.43, 15.43), "B": (16.00, 15.12)}, "D"),
        ("PT-2026-01", 2026, {"A": (9.80, 9.49), "D": (10.05, 10.05), "C": (10.10, 9.91)}, "A"),
        ("PT-2026-02", 2026, {"D": (30.40, 30.10), "A": (31.16, 31.16), "B": (32.50, 30.94)}, "D"),
    ]
    for tender_id, year, bids, winner in history:
        for bid_id, (q, f) in bids.items():
            negotiated = q != f
            rows.append({
                "tender_id": tender_id, "year": year, "bidder_id": bid_id,
                "quoted_total_cr": q, "final_total_cr": f,
                "negotiated": negotiated,
                "won": bid_id == winner,
                "source": "SYNTHETIC past tender record. Production: buyer's ERP / GeM award data",
            })
    return rows


def write_csv(path, rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)


def main(out_dir=HERE):
    bids = build_bids()
    write_csv(os.path.join(out_dir, "market_prices.csv"), build_market_prices())
    write_csv(os.path.join(out_dir, "bids_line_items.csv"), bids)
    write_csv(os.path.join(out_dir, "past_tenders.csv"), build_past_tenders())
    # Placeholder values for the other agents' fields. The real values come from
    # `python run_award_desk.py` at the repo root, which writes agent_inputs.json.
    with open(os.path.join(out_dir, "agent_inputs_stub.json"), "w", encoding="utf-8") as f:
        json.dump(build_agent_inputs(bids), f, indent=2, ensure_ascii=False)
    real = os.path.join(out_dir, "agent_inputs.json")
    if not os.path.exists(real):  # standalone use before the chain has run
        with open(real, "w", encoding="utf-8") as f:
            json.dump(build_agent_inputs(bids), f, indent=2, ensure_ascii=False)
    print(f"Synthetic data written to {out_dir}")


if __name__ == "__main__":
    main()
