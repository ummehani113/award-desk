"""
The negotiation agent: one entry point + small "tool" functions.

Every function here takes and returns plain dicts / JSON-friendly values,
so each can be wrapped as an MCP tool (see mcp_server.py) or called from
the Streamlit UI or the orchestrator.

    from negotiation_agent.agent import run_negotiation_demo
    report = run_negotiation_demo()          # uses data/ synthetic files
"""

import os

from .break_even import compute_deals
from .emails import draft_email, polish_email
from .loaders import load_demo_inputs, tender_from_dict, bidder_from_dict
from .room import estimate_room

DEFAULT_DATA_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")


def run_negotiation(tender, bidders, benchmarks, past_tenders, llm=None):
    """Full pipeline: rank -> room -> break-even deals -> email drafts."""
    report = compute_deals(tender, bidders, benchmarks, past_tenders)
    by_id = {b.bidder_id: b for b in bidders}
    report["emails"] = {}
    for bid_id, deal in report["deals"].items():
        draft = draft_email(tender, by_id[bid_id], deal)
        if draft["email"]:
            polished = polish_email(draft["email"], llm)
            draft["email"] = polished["text"]
            draft["wording"] = polished["reason"]
        report["emails"][bid_id] = draft
    report["disclaimer"] = (
        "All room estimates are ESTIMATES with stated confidence, not facts. "
        + ("This run uses SYNTHETIC data with fictional suppliers. " if tender.data_is_synthetic else "")
        + "A human approves every email before it is sent."
    )
    return report


def run_negotiation_demo(data_dir=DEFAULT_DATA_DIR, delay_cost_per_day_inr=None, llm=None,
                         delivery_report=None):
    """Run on the synthetic data centre tender. Optionally override the delay cost (slider).
    delivery_report: delivery risk agent's report (dict or path); adds its cause-matched levers."""
    d = load_demo_inputs(data_dir, delivery_report=delivery_report)
    if delay_cost_per_day_inr is not None:
        d["tender"].delay_cost_per_day_inr = float(delay_cost_per_day_inr)
    return run_negotiation(d["tender"], d["bidders"], d["benchmarks"], d["past_tenders"], llm=llm)


# ---------------------------------------------------------------------------
# Tool-style functions (thin wrappers, dict in -> dict out)
# ---------------------------------------------------------------------------
def tool_estimate_room(bidder_id, data_dir=DEFAULT_DATA_DIR):
    """How much can this bidder still drop? Three methods + blended estimate."""
    d = load_demo_inputs(data_dir)
    bidders = [b for b in d["bidders"] if b.prequal_passed]
    target = next((b for b in bidders if b.bidder_id == bidder_id), None)
    if target is None:
        return {"error": f"Unknown or excluded bidder '{bidder_id}'"}
    return estimate_room(target, bidders, d["benchmarks"], d["past_tenders"])


def tool_break_even_deals(data_dir=DEFAULT_DATA_DIR, delay_cost_per_day_inr=None):
    """Ranking + break-even deal for every bidder (no emails)."""
    report = run_negotiation_demo(data_dir, delay_cost_per_day_inr)
    report.pop("emails", None)
    return report


def tool_draft_email(bidder_id, data_dir=DEFAULT_DATA_DIR):
    """Draft (never send) the negotiation email for one bidder."""
    report = run_negotiation_demo(data_dir)
    return report["emails"].get(bidder_id, {"error": f"Unknown bidder '{bidder_id}'"})


def run_from_dicts(tender_dict, bidder_dicts, data_dir=DEFAULT_DATA_DIR):
    """For teammates: pass your own tender + bidder dicts (same keys as agent_inputs.json);
    market benchmark and past tenders are read from data_dir."""
    d = load_demo_inputs(data_dir)
    tender = tender_from_dict(tender_dict)
    bidders = [bidder_from_dict(b) for b in bidder_dicts]
    return run_negotiation(tender, bidders, d["benchmarks"], d["past_tenders"])
