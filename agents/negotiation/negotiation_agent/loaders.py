"""Read the CSV / JSON input files into the dataclasses from schemas.py."""

import csv
import json
import os

from .delivery_link import merge_delivery_report
from .schemas import BidderInputs, ScopeGap, TenderContext, Benchmark, PastBid


def load_benchmarks(path):
    with open(path, encoding="utf-8") as f:
        return {
            r["item_id"]: Benchmark(
                item_id=r["item_id"], item=r["item"], unit=r["unit"], qty=float(r["qty"]),
                market_rate_inr=float(r["market_rate_inr"]),
                est_unit_cost_inr=float(r["est_unit_cost_inr"]),
                min_margin_pct=float(r["min_margin_pct"]),
                source=r["source"], confidence=r.get("confidence", "medium"),
            )
            for r in csv.DictReader(f)
        }


def load_past_tenders(path):
    with open(path, encoding="utf-8") as f:
        return [
            PastBid(
                tender_id=r["tender_id"], bidder_id=r["bidder_id"],
                quoted_total_cr=float(r["quoted_total_cr"]),
                final_total_cr=float(r["final_total_cr"]),
                negotiated=r["negotiated"] == "True", won=r["won"] == "True",
            )
            for r in csv.DictReader(f)
        ]


def load_line_items(path):
    """-> {bidder_id: {item_id: {...}}}"""
    out = {}
    with open(path, encoding="utf-8") as f:
        for r in csv.DictReader(f):
            out.setdefault(r["bidder_id"], {})[r["item_id"]] = {
                "unit_rate_inr": float(r["unit_rate_inr"]),
                "qty": float(r["qty"]),
                "source_page": r["source_page"],
            }
    return out


def tender_from_dict(t):
    return TenderContext(
        tender_id=t["tender_id"], buyer=t["buyer"], package=t["package"],
        materials_deadline=t["materials_deadline"],
        delay_cost_per_day_inr=float(t["delay_cost_per_day_inr"]),
        delay_cost_source=t.get("delay_cost_source", "Buyer input"),
        data_is_synthetic=t.get("data_is_synthetic", True),
    )


def bidder_from_dict(b, line_items=None):
    return BidderInputs(
        bidder_id=b["bidder_id"], name=b["name"],
        quoted_total_inr=float(b["quoted_total_inr"]),
        scope_gaps=[ScopeGap(**g) for g in b.get("scope_gaps", [])],
        p_late=float(b["p_late"]), days_late_if_late=float(b["days_late_if_late"]),
        delay_driver=b.get("delay_driver", ""),
        reliability_score=float(b.get("reliability_score", 0.5)),
        prequal_passed=b.get("prequal_passed", True),
        collusion_group=b.get("collusion_group"),
        collusion_note=b.get("collusion_note", ""),
        line_items=(line_items or {}).get(b["bidder_id"], {}),
        delay_source=b.get("delay_source", "Logistics agent"),
        reliability_source=b.get("reliability_source", "Reliability agent"),
        delay_se_days=float(b.get("expected_slip_se_days", 0.0)),
        delivery_actions=b.get("delivery_actions", []),
        delivery_notes=b.get("delivery_notes", []),
        clarifications=b.get("clarifications", []),
    )


def load_demo_inputs(data_dir, inputs_file="agent_inputs.json", delivery_report=None):
    """Load the whole synthetic demo in one call. inputs_file="agent_inputs_stub.json" gives the
    fixed placeholder inputs (used by the unit tests); agent_inputs.json holds the real chain values.

    delivery_report: the delivery risk agent's report, as a dict (DeliveryRiskAgent().run(), passed
    in-process by run_award_desk.py) or a path to delivery_risk_report.json. Its numbers replace the
    delivery fields and its levers become delivery_actions (see delivery_link.py)."""
    line_items = load_line_items(os.path.join(data_dir, "bids_line_items.csv"))
    with open(os.path.join(data_dir, inputs_file), encoding="utf-8") as f:
        raw = json.load(f)
    if isinstance(delivery_report, str):
        with open(delivery_report, encoding="utf-8") as f:
            delivery_report = json.load(f)
    if delivery_report:
        raw = merge_delivery_report(raw, delivery_report)
    return {
        "tender": tender_from_dict(raw["tender"]),
        "bidders": [bidder_from_dict(b, line_items) for b in raw["bidders"]],
        "benchmarks": load_benchmarks(os.path.join(data_dir, "market_prices.csv")),
        "past_tenders": load_past_tenders(os.path.join(data_dir, "past_tenders.csv")),
    }
