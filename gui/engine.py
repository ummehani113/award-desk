"""
Award Desk GUI engine: runs the four real agents on a tender pack, then re-runs the negotiation
agent with the human reviewer's decisions applied. No agent code is changed.

    company_data/   the buyer's stored records (past tenders, registry, prices, delivery history,
                    spec, BOQ, demo bids). Created on first use from agents/<name>/data.
    runs/<id>/      one folder per run: a copy of company_data plus the uploaded files.
"""

import copy
import csv
import json
import os
import shutil
import stat
import tempfile
import time
import uuid

import _gui_paths  # noqa: F401  (puts the repo root and every agent on sys.path)
from _paths import AGENTS, ROOT

from bid_intelligence_agent.agent import BidIntelligenceAgent, update_agent_inputs as update_1
from spec_compliance_agent.agent import SpecComplianceAgent, update_agent_inputs as update_2
from delivery_risk_agent.agent import DeliveryRiskAgent, update_agent_inputs as update_3
from negotiation_agent.agent import run_negotiation_demo
from run_award_desk import add_clarifications

GUI = os.path.dirname(os.path.abspath(__file__))
COMPANY = os.path.join(GUI, "company_data")
# Run folders go to the system temp folder, not the repo: OneDrive / antivirus can lock freshly written
# files in a synced folder (WinError 5). Set AWARD_DESK_RUNS to choose another place.
RUNS = os.environ.get("AWARD_DESK_RUNS") or os.path.join(tempfile.gettempdir(), "award_desk_runs")
AGENT_DIRS = ("bid-intelligence", "spec-compliance", "delivery-risk", "negotiation")

# Company Data tab: what is stored, where, and which agent reads it
COMPANY_TABLES = [
    ("Past tenders and bids", "bid-intelligence/past_tenders.csv",
     "Bid intelligence (collusion: turn-taking, fixed loser margin) and Negotiation (how much each supplier "
     "usually concedes)"),
    ("Supplier registry", "bid-intelligence/supplier_registry.csv",
     "Bid intelligence (prequalification, shared directors / addresses / phones)"),
    ("Market prices", "negotiation/market_prices.csv",
     "Bid intelligence (should-cost) and Negotiation (cost floor, room to drop)"),
    ("Delivery history", "delivery-risk/delivery_history.csv",
     "Delivery risk (Bayesian supplier reliability by season)"),
    ("Routes", "delivery-risk/routes.csv", "Delivery risk (transit legs in the 10,000-run simulation)"),
    ("Risk factors", "delivery-risk/risk_factors.csv", "Delivery risk (port congestion, customs, monsoon, fog)"),
    ("Project schedule", "delivery-risk/schedule.csv", "Delivery risk (critical path replay in every run)"),
    ("Bill of quantities", "bid-intelligence/boq.csv", "Bid intelligence and Spec compliance"),
    ("Product catalogue", "spec-compliance/product_catalogue.csv",
     "Spec compliance (compliant equivalents for a failing item)"),
]
# the same past-tender history is read by two agents; saving to history writes both
HISTORY_FILES = ["bid-intelligence/past_tenders.csv", "negotiation/past_tenders.csv",
                 "bid-intelligence/past_tenders_main.csv"]


# ---------------------------------------------------------------------------
# Company data
# ---------------------------------------------------------------------------
def _force_remove(func, path, _exc):
    try:
        os.chmod(path, stat.S_IWRITE)
        func(path)
    except OSError:
        pass


def ensure_company_data(reset=False):
    if reset and os.path.isdir(COMPANY):
        shutil.rmtree(COMPANY, onerror=_force_remove)
        if os.path.isdir(COMPANY):          # something still locked: overwrite in place instead
            for a in AGENT_DIRS:
                shutil.copytree(os.path.join(AGENTS[a], "data"), os.path.join(COMPANY, a), dirs_exist_ok=True,
                                ignore=shutil.ignore_patterns("__pycache__", "*.py"))
            return COMPANY
    for a in AGENT_DIRS:
        dst = os.path.join(COMPANY, a)
        if not os.path.isdir(dst):
            shutil.copytree(os.path.join(AGENTS[a], "data"), dst,
                            ignore=shutil.ignore_patterns("__pycache__", "*.py"))
    return COMPANY


def company_path(rel):
    return os.path.join(COMPANY, rel)


def read_csv(rel):
    with open(company_path(rel), encoding="utf-8") as f:
        return list(csv.DictReader(f))


def write_csv(rel, rows, fieldnames):
    with open(company_path(rel), "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        w.writerows(rows)


def replace_company_file(rel, data_bytes):
    """Upload a new version of a stored table. Header must match the old one."""
    path = company_path(rel)
    new_header = data_bytes.decode("utf-8-sig").splitlines()[0].strip()
    with open(path, encoding="utf-8") as f:
        old_header = f.readline().strip()
    if new_header.replace(" ", "") != old_header.replace(" ", ""):
        raise ValueError(f"Columns don't match. Expected: {old_header}")
    with open(path, "wb") as f:
        f.write(data_bytes.replace(b"\r\n", b"\n"))


def demo_bids():
    d = os.path.join(AGENTS["bid-intelligence"], "data", "bids")
    return {f[4:-4]: os.path.join(d, f) for f in sorted(os.listdir(d)) if f.startswith("Bid_") and f.endswith(".pdf")}


# ---------------------------------------------------------------------------
# A run
# ---------------------------------------------------------------------------
def new_run(bids, boq=None, spec_pdf=None, submittals=None, delivery_history=None, tender_overrides=None):
    """bids: {bidder_id: bytes or path}. Optional uploads replace the stored company files for this run only.
    Returns the run folder."""
    ensure_company_data()
    run_dir = os.path.join(RUNS, time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:4])
    # copy the company data without its stored bids (never delete after copying)
    shutil.copytree(COMPANY, os.path.join(run_dir, "data"), ignore=shutil.ignore_patterns("bids"))
    data = os.path.join(run_dir, "data")

    bid_dir = os.path.join(data, "bid-intelligence", "bids")
    os.makedirs(bid_dir, exist_ok=True)
    for b, src in bids.items():
        _put(src, os.path.join(bid_dir, f"Bid_{b}.pdf"))
    if boq is not None:
        for a in ("bid-intelligence", "spec-compliance"):
            _put(boq, os.path.join(data, a, "boq.csv"))
    if spec_pdf is not None:
        _put(spec_pdf, os.path.join(data, "spec-compliance", "spec", "spec.pdf"))
    if submittals:
        sub = os.path.join(data, "spec-compliance", "submittals")
        for name, src in submittals.items():
            _put(src, os.path.join(sub, os.path.basename(name)))
    if delivery_history is not None:
        _put(delivery_history, os.path.join(data, "delivery-risk", "delivery_history.csv"))
    if tender_overrides:
        stub = os.path.join(data, "negotiation", "agent_inputs_stub.json")
        with open(stub, encoding="utf-8") as f:
            s = json.load(f)
        s["tender"].update(tender_overrides)
        with open(stub, "w", encoding="utf-8") as f:
            json.dump(s, f, indent=1)
    return run_dir


def _put(src, dst):
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    if isinstance(src, (bytes, bytearray)):
        with open(dst, "wb") as f:
            f.write(src)
    else:
        shutil.copy(src, dst)


def pack_check(run_dir):
    """What is in the pack, and what is missing for each agent (shown before the run)."""
    data = os.path.join(run_dir, "data")
    bids = sorted(f[4:-4] for f in os.listdir(os.path.join(data, "bid-intelligence", "bids")))
    subs = os.listdir(os.path.join(data, "spec-compliance", "submittals"))
    lead = {r["bidder_id"] for r in _rows(os.path.join(data, "delivery-risk", "bid_lead_times.csv"))}
    reg = {r["supplier_id"] for r in _rows(os.path.join(data, "bid-intelligence", "supplier_registry.csv"))}
    out = []
    for b in bids:
        notes = []
        if not any(s.startswith(f"{b}_") for s in subs):
            notes.append("no datasheets: spec compliance will send this bidder to human review")
        if b not in lead:
            notes.append("no delivery schedule on file: delivery risk can't simulate this bidder")
        if b not in reg:
            notes.append("not in the supplier registry: prequalification can't be checked")
        out.append({"bidder": b, "datasheets": sum(s.startswith(f"{b}_") for s in subs), "notes": notes})
    return out


def _rows(path):
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        return list(csv.DictReader(f))


def run_agents(run_dir, runs=10_000, llm=None, on_step=None):
    """Agents 1-3 on the run's pack, then the negotiation agent's inputs. on_step(i, name, result)."""
    data = os.path.join(run_dir, "data")
    neg = os.path.join(run_dir, "negotiation_data")
    os.makedirs(neg, exist_ok=True)
    step = on_step or (lambda *a: None)

    r1 = BidIntelligenceAgent(os.path.join(data, "bid-intelligence"), llm=llm).run()
    step(1, "Bid intelligence", r1)
    bid_lines = {b: r["line_items"] for b, r in r1["bidders"].items() if r["leveled_total_inr"]}
    r2 = SpecComplianceAgent(os.path.join(data, "spec-compliance"), bid_lines=bid_lines).run()
    step(2, "Spec compliance", r2)
    r3 = DeliveryRiskAgent(os.path.join(data, "delivery-risk"), llm=llm, n=runs).run()
    step(3, "Delivery risk", r3)

    stub = os.path.join(data, "negotiation", "agent_inputs_stub.json")
    s1, s2, final = (os.path.join(neg, n) for n in ("_1.json", "_2.json", "agent_inputs.json"))
    update_1(stub, s1, r1)
    update_2(s1, s2, r2)
    update_3(s2, final, r3)
    add_clarifications(final, r1, r2)
    for p in (s1, s2):
        os.remove(p)
    for f in ("market_prices.csv", "past_tenders.csv"):
        shutil.copy(os.path.join(data, "negotiation", f), os.path.join(neg, f))
    with open(final, encoding="utf-8") as f:
        inputs = json.load(f)
    return {"run_dir": run_dir, "r1": r1, "r2": r2, "r3": r3, "inputs": inputs, "bid_lines": bid_lines}


def extracted_lines(state):
    """Table for the 'review what was read' step."""
    rows = []
    for b, lines in sorted(state["bid_lines"].items()):
        for l in lines:
            rows.append({"Bidder": b, "Item": l["item_id"], "As quoted": l["description_as_quoted"],
                         "Unit": l["unit"], "Qty": l["qty"], "Rate (₹)": l["unit_rate_inr"],
                         "Amount (₹)": l["amount_computed_inr"], "Printed amount (₹)": l.get("amount_printed_inr"),
                         "Source": l["source_page"], "Read OK": bool(l.get("evidence", {}).get("verified", True))})
    return rows


def default_decisions():
    return {"cleared": [], "keep_held": [], "waived": [], "corrections": {}, "dropped_questions": []}


def apply_decisions(inputs, bid_lines, decisions):
    """Human decisions -> a new copy of the negotiation inputs and line items."""
    inp = copy.deepcopy(inputs)
    lines = copy.deepcopy(bid_lines)
    corr = decisions.get("corrections", {})
    for b in inp["bidders"]:
        bid = b["bidder_id"]
        if bid in decisions.get("cleared", []):
            b["collusion_group"] = None
            b["collusion_note"] = "Cleared by a human reviewer after looking at the evidence."
        dropped = {q for (x, q) in (tuple(d) for d in decisions.get("dropped_questions", [])) if x == bid}
        if dropped:
            b["clarifications"] = [q for q in b.get("clarifications", []) if q not in dropped]
        waived = {i for (x, i) in (tuple(w) for w in decisions.get("waived", [])) if x == bid}
        if waived:
            b["scope_gaps"] = [g for g in b.get("scope_gaps", []) if g.get("item_id") not in waived]
        for key, rate in corr.items():
            x, item = key.split("|")
            if x != bid or item not in b.get("line_items", {}):
                continue
            li = b["line_items"][item]
            b["quoted_total_inr"] += (float(rate) - li["unit_rate_inr"]) * li["qty"]
            li["unit_rate_inr"] = float(rate)
            for l in lines.get(bid, []):
                if l["item_id"] == item:
                    l["unit_rate_inr"] = float(rate)
                    l["amount_computed_inr"] = float(rate) * l["qty"]
    return inp, lines


def negotiate(state, decisions=None, delay_cost=None, llm=None):
    """Negotiation agent with the human decisions applied. About 1 ms, so the slider can call it freely."""
    neg = os.path.join(state["run_dir"], "negotiation_data")
    inp, lines = apply_decisions(state["inputs"], state["bid_lines"], decisions or default_decisions())
    key = json.dumps([inp, decisions], sort_keys=True, default=str)
    if state.get("_written") != key:
        with open(os.path.join(neg, "agent_inputs.json"), "w", encoding="utf-8") as f:
            json.dump(inp, f, indent=1)
        with open(os.path.join(neg, "bids_line_items.csv"), "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["bidder_id", "item_id", "description_as_quoted", "unit", "qty", "unit_rate_inr",
                        "line_total_inr", "source_page"])
            for b, ls in lines.items():
                for l in ls:
                    w.writerow([b, l["item_id"], l["description_as_quoted"], l["unit"], l["qty"],
                                l["unit_rate_inr"], l["amount_computed_inr"], l["source_page"]])
        state["_written"] = key
    return run_negotiation_demo(data_dir=neg, delay_cost_per_day_inr=delay_cost, llm=llm,
                                delivery_report=state["r3"])


def outcome(r4):
    cp = r4.get("closest_pair") or {}
    return (r4.get("winner"), bool(cp.get("statistical_tie")), cp.get("bidders", [None])[-1] if cp else None,
            r4["ranking"][0]["bidder_id"] if r4.get("ranking") else None)


def thresholds(state, decisions, lo=0, hi=5_000_000, steps=100):
    """Delay costs where the outcome changes (winner, or tie / no tie). Computed, not hard-coded."""
    xs = [lo + (hi - lo) * i / steps for i in range(steps + 1)]
    outs = [outcome(negotiate(state, decisions, x)) for x in xs]
    found = []
    for i in range(steps):
        if outs[i] == outs[i + 1]:
            continue
        a, b = xs[i], xs[i + 1]
        oa = outs[i]
        for _ in range(30):
            m = (a + b) / 2
            if outcome(negotiate(state, decisions, m)) == oa:
                a = m
            else:
                b = m
        found.append({"at": round(b, -2), "before": outs[i], "after": outs[i + 1]})
    return found


# ---------------------------------------------------------------------------
# Save to history
# ---------------------------------------------------------------------------
def save_to_history(state, r4, awarded_to, final_prices=None):
    """Append this tender to the company's past tenders. The next run's collusion check and
    concession estimates read it."""
    tender_id = state["inputs"]["tender"]["tender_id"]
    year = time.strftime("%Y")
    final_prices = final_prices or {}
    added = 0
    for rel in HISTORY_FILES:
        if not os.path.exists(company_path(rel)):
            continue
        rows = read_csv(rel)
        fields = list(rows[0].keys()) if rows else ["tender_id", "year", "bidder_id", "quoted_total_cr",
                                                     "final_total_cr", "negotiated", "won", "source"]
        rows = [r for r in rows if r["tender_id"] != tender_id]
        for row in r4["ranking"]:
            b = row["bidder_id"]
            q = row["quoted_total_inr"] / 1e7
            fin = final_prices.get(b, q)
            rows.append({"tender_id": tender_id, "year": year, "bidder_id": b,
                         "quoted_total_cr": round(q, 2), "final_total_cr": round(fin, 2),
                         "negotiated": fin < q, "won": b == awarded_to,
                         "source": "Saved from Award Desk run " + os.path.basename(state["run_dir"])})
        write_csv(rel, rows, fields)
        added = len(r4["ranking"])
    return added
