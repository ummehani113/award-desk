"""
Link to the team's delivery risk agent.

The delivery risk agent writes `delivery_risk_report.json`. This module reads it
and fills in, for each bidder, the fields this agent uses:

    p_late, days_late_if_late, delay_driver, delay_source,
    reliability_score, reliability_source        (same keys as agent_inputs.json)
    delivery_actions                             (NEW: concrete, cause-matched asks)

`delivery_actions` replaces our old generic "deliver N days earlier" guess with
the delivery agent's own levers (dispatch earlier, air-freight, road -> rail),
each with the slip days it saves in the simulation. We value a lever as

    days saved x cost per day of delay

and recompute it ourselves, so the delay-cost slider still works. The lever's
own cost (e.g. Rs 45 lakh air-freight premium) is what we ask the SUPPLIER to
absorb, so it is not subtracted from the value to the buyer.

The delivery agent also accepts the shorter `negotiation_inputs.json` list
(no actions); then only the six numbers are filled in.
"""

import json
import re

DAYS = re.compile(r"by (\d+) days")


def _supplier_ask(action, item_name):
    """Turn the delivery agent's lever into a sentence we can put to the supplier."""
    lever = action.get("lever")
    if lever == "L01":
        m = DAYS.search(action.get("ask", ""))
        days = m.group(1) if m else "some"
        return f"Bring dispatch of the {item_name} forward by {days} days"
    if lever == "L02":
        return f"Air-freight the imported components of the {item_name} at no extra charge"
    if lever == "L03":
        return f"Move the road leg of the {item_name} delivery to rail at no extra charge"
    return action.get("ask", "")


def actions_from_report(bidder_report):
    """Concrete delivery actions for one bidder (skips 'no action needed' rows)."""
    names = {r["item_id"]: r.get("item", r["item_id"]) for r in bidder_report.get("item_risks", [])}
    out = []
    for a in bidder_report.get("actions", []):
        if a.get("lever") in (None, "none") or not a.get("expected_slip_days_saved"):
            continue
        net = a.get("net_value_inr", {})
        out.append({
            "item_id": a["item_id"],
            "item": names.get(a["item_id"], a["item_id"]),
            "lever_id": a["lever"],
            "ask": _supplier_ask(a, names.get(a["item_id"], a["item_id"])),
            "delivery_agent_ask": a.get("ask", ""),
            "expected_slip_days_saved": float(a["expected_slip_days_saved"]),
            "p_late_after": a.get("p_late_after"),
            "confidence": net.get("confidence", "low"),
            "source": "Delivery risk agent: lever re-simulated with the same random numbers",
        })
    return out


def no_action_notes(bidder_report):
    """'Late but harmless' advice, so nobody negotiates on an item that doesn't matter."""
    return [a["advice"] for a in bidder_report.get("actions", []) if a.get("lever") == "none"]


def merge_delivery_report(agent_inputs, report):
    """
    agent_inputs: the dict from agent_inputs.json  {"tender": {...}, "bidders": [...]}
    report:       delivery_risk_report.json (full) or negotiation_inputs.json (list)
    Returns a NEW dict with the delivery fields replaced. Bidders the delivery
    agent did not cover keep their old values and are listed in "_unmatched".
    """
    data = json.loads(json.dumps(agent_inputs))  # deep copy
    if isinstance(report, list):
        short, full = {r["bidder_id"]: r for r in report}, {}
    else:
        rep_tender = report.get("tender_id")
        our_tender = data["tender"].get("tender_id")
        if rep_tender and our_tender and rep_tender != our_tender:
            raise ValueError(f"Delivery report is for tender {rep_tender}, negotiation inputs are for {our_tender}")
        short = {r["bidder_id"]: r for r in report.get("negotiation_inputs", [])}
        full = report.get("bidders", {})

    unmatched = []
    for b in data["bidders"]:
        new = short.get(b["bidder_id"])
        if not new:
            unmatched.append(b["bidder_id"])
            continue
        b.update({k: v for k, v in new.items() if k != "bidder_id"})
        if b["bidder_id"] in full:
            b["delivery_actions"] = actions_from_report(full[b["bidder_id"]])
            b["delivery_notes"] = no_action_notes(full[b["bidder_id"]])
            b["delivery_needs_review"] = bool(full[b["bidder_id"]].get("needs_human_review"))
    data["_unmatched"] = unmatched
    if isinstance(report, dict) and report.get("delay_cost_per_day_inr"):
        data["_delivery_report_delay_cost"] = report["delay_cost_per_day_inr"]
    return data


def load_and_merge(agent_inputs_path, report_path):
    with open(agent_inputs_path, encoding="utf-8") as f:
        inputs = json.load(f)
    with open(report_path, encoding="utf-8") as f:
        report = json.load(f)
    return merge_delivery_report(inputs, report)
