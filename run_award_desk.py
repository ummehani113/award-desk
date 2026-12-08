"""
Run the whole Award Desk in one command:

    agent 1  bid intelligence   reads the bid PDFs          -> prices, terms, commercial gaps, collusion, prequal
    agent 2  spec compliance    reads spec + datasheets     -> technical gaps (must fix), equivalents
             (uses agent 1's extracted bid lines, not its own copy)
    agent 3  delivery risk      history, routes, schedule   -> P(late), days late, driver, reliability
    agent 4  negotiation        everything above            -> ranking, deals, emails, conditions of award

    python run_award_desk.py                  # full chain, writes output/
    python run_award_desk.py --runs 20000     # more delivery simulation runs
    python run_award_desk.py --llm ollama     # optional local AI (Ollama); nothing leaves this machine
    python run_award_desk.py --refresh-negotiation-data  # also copy the chain's inputs into
                                                         # agents/negotiation/data/agent_inputs.json

Each agent also runs on its own (see agents/<name>/README.md) and as its own MCP server.
"""

import argparse
import csv
import json
import os
import shutil

import _paths
from _paths import AGENTS, ROOT

from bid_intelligence_agent.agent import BidIntelligenceAgent, update_agent_inputs as update_1
from spec_compliance_agent.agent import SpecComplianceAgent, update_agent_inputs as update_2
from delivery_risk_agent.agent import DeliveryRiskAgent, update_agent_inputs as update_3
from negotiation_agent.agent import run_negotiation_demo
from award_common import fmt_inr, make_llm

OUT = os.path.join(ROOT, "output")


def _ai_strings(x, key="LLM"):
    """Every 'how' string in a report that mentions the AI (BOQ tie-breaks, clause labels)."""
    if isinstance(x, dict):
        for v in x.values():
            yield from _ai_strings(v, key)
    elif isinstance(x, list):
        for v in x:
            yield from _ai_strings(v, key)
    elif isinstance(x, str) and key in x:
        yield x


def _ai_summary(llm, r4, agent3=None, r1=None):
    """How the optional AI was used. It never writes a number: it picks labels from fixed lists
    (which can shift reliability, and so the risk numbers, a little) and rewords emails."""
    if llm is None:
        return {"provider": "none", "note": "Rules only: no AI model was called"}
    st = llm.stats() if hasattr(llm, "stats") else {"provider": "custom"}
    rows = agent3.model.rows if agent3 is not None else []
    st["remarks_labelled_by_ai"] = [
        {"order_id": r["order_id"], "supplier": r["supplier"], "remark": r["remark"], "label": r["label"]}
        for r in rows if str(r["label_how"]).startswith("LLM label")]
    st["remark_answers_rejected"] = sum(1 for r in rows if "rejected" in str(r["label_how"]))
    st["bid_reading_ai_notes"] = sorted(set(_ai_strings(r1 or {})))
    emails = [e for e in r4.get("emails", {}).values() if e.get("email")]
    st["emails_reworded"] = sum(1 for e in emails if str(e.get("wording", "")).startswith("Numbers verified"))
    st["emails_kept_as_template"] = len(emails) - st["emails_reworded"]
    st["note"] = "AI picks labels from fixed lists and rewords emails; code checks every answer"
    return st


def run_award_desk(runs=10_000, refresh_negotiation_data=False, verbose=True, llm=None):
    """llm: None (default, rules only) or a callable str -> str, e.g. make_llm("ollama")."""
    os.makedirs(OUT, exist_ok=True)
    neg_dir = os.path.join(OUT, "negotiation_data")
    os.makedirs(neg_dir, exist_ok=True)

    r1 = BidIntelligenceAgent(os.path.join(AGENTS["bid-intelligence"], "data"), llm=llm).run()
    bid_lines = {b: r["line_items"] for b, r in r1["bidders"].items() if r["leveled_total_inr"]}
    r2 = SpecComplianceAgent(os.path.join(AGENTS["spec-compliance"], "data"), bid_lines=bid_lines).run()
    agent3 = DeliveryRiskAgent(os.path.join(AGENTS["delivery-risk"], "data"), llm=llm, n=runs)
    r3 = agent3.run()

    # agent_inputs.json for the negotiation agent: stub tender + each agent's fields, in order
    stub = os.path.join(AGENTS["negotiation"], "data", "agent_inputs_stub.json")
    step1, step2 = os.path.join(OUT, "_inputs_after_agent1.json"), os.path.join(OUT, "_inputs_after_agent2.json")
    final = os.path.join(neg_dir, "agent_inputs.json")
    update_1(stub, step1, r1)
    update_2(step1, step2, r2)
    update_3(step2, final, r3)
    add_clarifications(final, r1, r2)
    for f in ("market_prices.csv", "past_tenders.csv"):
        shutil.copy(os.path.join(AGENTS["negotiation"], "data", f), os.path.join(neg_dir, f))
    with open(os.path.join(neg_dir, "bids_line_items.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["bidder_id", "item_id", "description_as_quoted", "unit", "qty", "unit_rate_inr",
                    "line_total_inr", "source_page"])
        for b, lines in bid_lines.items():
            for l in lines:
                w.writerow([b, l["item_id"], l["description_as_quoted"], l["unit"], l["qty"], l["unit_rate_inr"],
                            l["amount_computed_inr"], l["source_page"]])
    # agent 3's full report goes to agent 4 in-process: its cause-matched levers become deal options
    r4 = run_negotiation_demo(data_dir=neg_dir, delivery_report=r3, llm=llm)
    if refresh_negotiation_data:
        shutil.copy(final, os.path.join(AGENTS["negotiation"], "data", "agent_inputs.json"))

    report = {
        "agents": {"bid_intelligence": _summary_1(r1), "spec_compliance": _summary_2(r2),
                   "delivery_risk": _summary_3(r3)},
        "negotiation": {k: r4.get(k) for k in ("status", "status_reason", "winner", "ranking", "collusion_warning",
                                                "conditions_of_award")},
        "deals": {b: {k: d.get(k) for k in ("role", "status", "status_reason", "gap_to_win_text", "suggested_ask_text",
                                            "conditions_of_award")}
                  for b, d in r4.get("deals", {}).items()},
        "emails": r4.get("emails", {}),
        "ai": _ai_summary(llm, r4, agent3, r1),
        "citations": {"bid_intelligence": r1["citations"]["citations_accepted"],
                      "spec_compliance": r2["citations"]["citations_accepted"],
                      "rejected": r1["citations"]["citations_rejected"] + r2["citations"]["citations_rejected"]},
        "disclaimer": "SYNTHETIC tender with fictional suppliers. Every number comes from code with a source and a "
                      "confidence; a human approves every decision and email.",
    }
    full = {"report": report, "bid_intelligence": r1, "spec_compliance": r2, "delivery_risk": r3, "negotiation": r4}
    with open(os.path.join(OUT, "award_desk_report.json"), "w", encoding="utf-8") as f:
        json.dump(full, f, indent=1, default=str)
    for tmp in (step1, step2):
        os.remove(tmp)
    if verbose:
        _print(report, r1, r2, r3, r4)
    return report


def build_clarifications(r1, r2):
    """Open questions from agents 1 and 2, in words we can put to the bidder (agent 4 adds them to its emails).

    Agent 1: arithmetic issues, contradictory or unclassified clauses, terms that miss the tender
             (except freight / GST, which are already priced as gaps).
    Agent 2: things it could not check (missing datasheet, kW without a power factor). Items that are
             already a must-fix gap are skipped: the email states those as conditions of award.
    """
    out = {}
    for b, x in r1["bidders"].items():
        qs = []
        for issue in x.get("issues", []):
            qs.append("Please confirm: " + issue.split("; computed value")[0])
        terms = x.get("commercial_terms", {})
        for d in terms.get("deviations", []):
            if not d.lower().startswith(("freight", "gst")):
                qs.append("Please address: " + d.split("; the award")[0])
        for c in terms.get("conflicts", []):
            qs.append(f"Please clarify which applies: {c}")
        for c in terms.get("unclassified", []):
            qs.append(f"Please clarify this clause: \"{c.get('text', c) if isinstance(c, dict) else c}\"")
        out[b] = qs
    for b, x in r2.get("bidders", {}).items():
        must = {g["item_id"] for g in x.get("technical_scope_gaps", [])}
        names = {i["item_id"]: i.get("item", i["item_id"]) for i in x.get("items", [])}
        no_sheet = {}
        for line in x.get("needs_human_review", []):
            item_id, rest = line.split(" ", 1)
            if item_id in must:
                continue
            param, _, why = rest.partition(": ")
            if "no datasheet" in why:
                no_sheet.setdefault(item_id, []).append(param.lower())
            elif "power factor" in why:
                out.setdefault(b, []).append(f"Please state the power factor for the {names.get(item_id, item_id)}, "
                                             f"so its {param.lower()} in kWe can be checked against the kVA in the spec")
            else:
                out.setdefault(b, []).append(f"Please confirm, {names.get(item_id, item_id)} ({param}): "
                                             + why.split("; ask the bidder")[0])
        for item_id, params in no_sheet.items():
            out.setdefault(b, []).append(f"Please send the datasheet for {names.get(item_id, item_id)} "
                                         f"(we need: {', '.join(params)})")
    return out


def add_clarifications(inputs_path, r1, r2):
    with open(inputs_path, encoding="utf-8") as f:
        data = json.load(f)
    qs = build_clarifications(r1, r2)
    for bidder in data["bidders"]:
        bidder["clarifications"] = qs.get(bidder["bidder_id"], [])
    with open(inputs_path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1)


def _summary_1(r):
    return {b: {"quoted": x["quoted_total_inr"], "leveled": x["leveled_total_inr"],
                "commercial_gaps": [g["description"] for g in x["commercial_scope_gaps"]],
                "deviations": x["commercial_terms"]["deviations"], "collusion_group": x["collusion_group"],
                "prequal_passed": x["prequal_passed"]} for b, x in r["bidders"].items()}


def _summary_2(r):
    return {b: {"must_fix": [f"{g['item_id']}: {fmt_inr(g['cost_to_close_inr'])}" for g in x["technical_scope_gaps"]],
                "minor": x["minor_deviations"], "review": x["needs_human_review"]} for b, x in r["bidders"].items()}


def _summary_3(r):
    return {b: {"p_late": x["p_late"]["value"], "days_late_if_late": x["days_late_if_late"]["value"],
                "driver": x["delay_driver"]} for b, x in r["bidders"].items()}


def _print(report, r1, r2, r3, r4):
    print("\nAWARD DESK: full chain on the synthetic data centre tender (fictional suppliers)\n")
    for b in sorted(r1["bidders"]):
        x1, x2, x3 = r1["bidders"][b], r2["bidders"].get(b, {}), r3["bidders"].get(b, {})
        print(f"--- Bidder {b} " + "-" * 60)
        lv = x1["leveled_total_inr"]
        print(f"  1 Bids:     quoted {fmt_inr(x1['quoted_total_inr'])}, leveled {fmt_inr(lv['expected'])} "
              f"(range {fmt_inr(lv['low'])} to {fmt_inr(lv['high'])})")
        for g in x1["commercial_scope_gaps"]:
            print(f"              gap: {g['description']} ({fmt_inr(g['cost_to_close_inr'])})")
        for d in x1["commercial_terms"]["deviations"]:
            print(f"              terms: {d}")
        if x1["collusion_group"]:
            print(f"              COLLUSION FLAG (group {x1['collusion_group']}): a flag, not an accusation")
        for g in x2.get("technical_scope_gaps", []):
            print(f"  2 Spec:     MUST FIX {g['item_id']}: {g['description'].split(': ', 1)[1]} "
                  f"({fmt_inr(g['cost_to_close_inr'])})")
        for m in x2.get("minor_deviations", []):
            print(f"  2 Spec:     minor {m}")
        if x3:
            print(f"  3 Delivery: P(project late) {x3['p_late']['value']:.0%}, {x3['days_late_if_late']['value']:.1f} "
                  f"days when late; {x3['delay_driver']}")
    print("\n  4 Negotiation: ranking by risk-adjusted cost")
    for row in r4["ranking"]:
        p = row["parts"]
        print(f"     {row['rank']}. {row['bidder_id']}  {fmt_inr(row['risk_adjusted_cost_inr'])}  "
              f"(quote {fmt_inr(p['quoted_price']['value'])} + gaps {fmt_inr(p['scope_gaps']['value'])} "
              f"+ delay {fmt_inr(p['expected_delay_cost']['value'])})"
              + ("  [collusion flag, held]" if row.get("held_above_winner") else
                 "  [collusion flag]" if row["collusion_flag"] else "")
              + ("  <- winner (best unflagged bid)" if row["bidder_id"] == r4.get("winner") else ""))
    cp = r4.get("closest_pair")
    if cp:
        print(f"     Closest pair {cp['bidders'][0]} vs {cp['bidders'][1]}: "
              + ("a statistical tie (gap is inside the delivery simulation's error)" if cp["statistical_tie"]
                 else f"gap {fmt_inr(cp['gap_inr'])}, simulation error +/- {fmt_inr(cp['noise_band_inr'])}"))
    print(f"     Status: {r4['status']}" + (f": {r4['status_reason']}" if r4.get("status_reason") else ""))
    for b, conds in (r4.get("conditions_of_award") or {}).items():
        print(f"     Conditions of award for {b}: " + "; ".join(conds))
    for b, e in r4.get("emails", {}).items():
        print(f"     Email to {b}: " + ("drafted" if e.get("email") else f"not drafted ({e.get('reason', '')})"))
    c = report["citations"]
    ai = report["ai"]
    if ai["provider"] == "none":
        print("\n  AI: off (rules only). Try --llm ollama (local, offline)")
    else:
        print(f"\n  AI: {ai['provider']} {ai.get('model', '')}: {ai.get('calls', 0)} calls, {ai.get('failed', 0)} failed; "
              f"{ai['emails_reworded']} emails reworded, {ai['emails_kept_as_template']} kept as template (numbers checked)")
        print(f"      {len(ai['remarks_labelled_by_ai'])} delivery remarks labelled by AI (from the fixed list), "
              f"{ai['remark_answers_rejected']} AI answers rejected:")
        for r in ai["remarks_labelled_by_ai"]:
            print(f"        {r['supplier']} {r['order_id']}: \"{r['remark']}\" -> {r['label']}")
    print(f"\n  Citations checked: {c['bid_intelligence'] + c['spec_compliance']} accepted, {c['rejected']} rejected")
    print(f"  Saved output/award_desk_report.json and output/negotiation_data/ (the negotiation agent's inputs)\n")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", type=int, default=10_000)
    ap.add_argument("--llm", choices=["none", "ollama"], default="none",
                    help="optional AI for messy text (labels, BOQ tie-breaks, email wording); numbers stay in code")
    ap.add_argument("--refresh-negotiation-data", action="store_true",
                    help="also overwrite agents/negotiation/data/agent_inputs.json with this run's inputs")
    a = ap.parse_args()
    run_award_desk(a.runs, refresh_negotiation_data=a.refresh_negotiation_data, llm=make_llm(a.llm))
