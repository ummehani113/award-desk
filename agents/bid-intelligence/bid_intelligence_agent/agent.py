"""
The bid intelligence agent: one entry point + small "tool" functions.

    from bid_intelligence_agent.agent import BidIntelligenceAgent
    report = BidIntelligenceAgent("data").run()

The fields the negotiation agent reads (agent_inputs.json) come from
`to_negotiation_inputs(report)`:
    quoted_total_inr, line_items, scope_gaps (commercial), collusion_group,
    collusion_note, prequal_passed
Technical scope gaps (wrong grade, wrong rating) are the spec compliance agent's job.
"""

import json
import os

from award_common import CitationLog, fmt_inr

from .collusion import screen
from .extract import extract_bid
from .level import level_bid
from .loaders import load_pack
from .prequal import prequalify
from .should_cost import should_cost
from .terms import read_terms, summarise_terms

NEGOTIATION_GAP_KEYS = ("item_id", "description", "cost_to_close_inr", "source", "confidence")
DEFAULT_DATA_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")


class BidIntelligenceAgent:
    def __init__(self, data_dir=DEFAULT_DATA_DIR, llm=None):
        self.pack = load_pack(data_dir)
        self.llm = llm
        self.citations = CitationLog()
        self._ex, self._terms = None, None

    # step 1
    def extractions(self):
        if self._ex is None:
            self._ex = {b: extract_bid(b, doc, self.pack.boq, self.llm, self.citations)
                        for b, doc in self.pack.bids.items()}
        return self._ex

    # step 2a
    def terms(self):
        if self._terms is None:
            self._terms = {}
            for b, doc in self.pack.bids.items():
                clauses = read_terms(b, doc, self.pack.boq, self.llm, self.citations,
                                     bid_date=self.pack.tender.get("bid_date"))
                self._terms[b] = {"clauses": clauses, "summary": summarise_terms(clauses, self.pack.tender)}
        return self._terms

    def run(self):
        ex, terms = self.extractions(), self.terms()
        sc = should_cost(ex, self.pack)
        coll = screen(ex, self.pack)
        report = {"agent": "bid-intelligence-agent", "tender_id": self.pack.tender["tender_id"],
                  "package": self.pack.tender["package"], "bidders": {}}
        for b in sorted(ex):
            lev = level_bid(b, ex[b], terms[b], ex, self.pack)
            pq = prequalify(b, self.pack)
            reasons, conf = [], "high"
            if lev["leveled"] is None:
                conf = "low"
                reasons.append("bid could not be read")
            if ex[b]["unmapped"]:
                conf = "low"
                reasons.append(f"{len(ex[b]['unmapped'])} bid lines could not be matched to the BOQ")
            if ex[b]["issues"]:
                conf = "medium" if conf == "high" else conf
                reasons.append("; ".join(ex[b]["issues"]))
            if terms[b]["summary"]["conflicts"]:
                conf = "medium" if conf == "high" else conf
                reasons += terms[b]["summary"]["conflicts"]
            if lev["unpriced"]:
                conf = "medium" if conf == "high" else conf
                reasons += lev["unpriced"]
            if pq["prequal_passed"] is None:
                conf = "low"
                reasons.append(pq["needs_review"])
            grp = coll["group_of"].get(b)
            note = ""
            if grp:
                partners = [x for g in coll["groups"] if b in g for x in g if x != b]
                details = [s["detail"] for k, v in coll["pairs"].items() if v["flagged"] and b in k.split("-")
                           for s in v["signals"]]
                note = (f"Signs of coordination with {', '.join(partners)}: " + "; ".join(details)
                        + ". This is a flag, not an accusation.")
            report["bidders"][b] = {
                "bidder_id": b, "name": f"Demo Supplier {b} (fictional)",
                "quoted_total_inr": lev["quoted_total_inr"],
                "stated_total": ex[b]["totals"],
                "leveled_total_inr": lev["leveled"],
                "adjustments": lev["adjustments"], "unpriced": lev["unpriced"],
                "commercial_terms": terms[b]["summary"], "clauses": terms[b]["clauses"],
                "line_items": ex[b]["lines"], "unmapped_lines": ex[b]["unmapped"],
                "missing_items": ex[b]["missing_items"], "issues": ex[b]["issues"],
                "price_check": sc["by_bidder"].get(b, []),
                "commercial_scope_gaps": lev["commercial_scope_gaps"],
                "collusion_group": grp, "collusion_note": note,
                "prequal": pq, "prequal_passed": pq["prequal_passed"],
                "confidence": conf, "confidence_reasons": reasons,
                "needs_human_review": conf == "low" or bool(grp) or pq["prequal_passed"] is False
                or bool(terms[b]["summary"]["deviations"]),
            }
        report["benchmark"] = sc["items"]
        report["collusion_screen"] = coll
        report["citations"] = self.citations.summary()
        readable = [b for b, r in report["bidders"].items() if r["leveled_total_inr"]]
        report["ranking_by_expected_leveled_total"] = sorted(
            readable, key=lambda x: report["bidders"][x]["leveled_total_inr"]["expected"])
        report["not_ranked"] = {b: "bid could not be read; human review" for b in report["bidders"]
                                if b not in readable}
        report["negotiation_inputs"] = to_negotiation_inputs(report)
        report["disclaimer"] = (
            "Leveled totals are ESTIMATES with stated assumptions (GST rate, freight %, escalation band). "
            + ("This run uses SYNTHETIC data with fictional suppliers. " if self.pack.tender.get("data_is_synthetic")
               else "")
            + "Every finding cites the bid page; citations that fail the check are dropped and counted.")
        return report


def to_negotiation_inputs(report):
    out = []
    for b, r in report["bidders"].items():
        if r["leveled_total_inr"] is None:
            continue  # never hand an unread bid (Rs 0) to the negotiation agent
        out.append({
            "bidder_id": b,
            "quoted_total_inr": r["quoted_total_inr"],
            "line_items": {l["item_id"]: {"unit_rate_inr": l["unit_rate_inr"], "qty": l["qty"],
                                          "source_page": l["source_page"]} for l in r["line_items"]},
            "scope_gaps": [{k: v for k, v in g.items() if k in NEGOTIATION_GAP_KEYS}
                           for g in r["commercial_scope_gaps"]],
            "collusion_group": r["collusion_group"],
            "collusion_note": r["collusion_note"],
            "collusion_source": ("Bid intelligence agent: collusion screen (bid, registry and history evidence; "
                                 "a flag needs a score of 4+ from 2+ families)" if r["collusion_group"] else
                                 "Bid intelligence agent: collusion screen, no flag"),
            "prequal_passed": r["prequal_passed"] is not False,
        })
    return out


def update_agent_inputs(agent_inputs_path, out_path, report):
    """Copy the negotiation agent's agent_inputs.json with this agent's fields filled in.

    Scope gaps: this agent's commercial gaps replace any stub gap for the same item; technical
    gaps from the spec compliance agent (or its stubs) for OTHER items are kept, so nothing is
    counted twice."""
    with open(agent_inputs_path, encoding="utf-8") as f:
        data = json.load(f)
    mine = {x["bidder_id"]: x for x in to_negotiation_inputs(report)}
    for bidder in data.get("bidders", []):
        new = mine.get(bidder["bidder_id"])
        if not new:
            continue
        covered = {g["item_id"] for g in new["scope_gaps"]}
        kept = [g for g in bidder.get("scope_gaps", [])
                if g["item_id"] not in covered and "not quoted" not in g.get("description", "").lower()]
        bidder.update({k: v for k, v in new.items() if k not in ("bidder_id", "scope_gaps")})
        bidder["scope_gaps"] = new["scope_gaps"] + kept
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1)
    return data


# ---------------------------------------------------------------------------
# Tool-style functions (dict in -> dict out)
# ---------------------------------------------------------------------------
_AGENTS = {}


def _agent(data_dir=DEFAULT_DATA_DIR):
    if data_dir not in _AGENTS:
        _AGENTS[data_dir] = BidIntelligenceAgent(data_dir)
    return _AGENTS[data_dir]


def tool_extract_bid(bidder_id, data_dir=DEFAULT_DATA_DIR):
    ex = _agent(data_dir).extractions()
    return ex.get(bidder_id, {"error": f"No bid found for '{bidder_id}'"})


def tool_level_bids(data_dir=DEFAULT_DATA_DIR):
    r = _agent(data_dir).run()
    return {"ranking_by_expected_leveled_total": r["ranking_by_expected_leveled_total"],
            "bidders": {b: {k: v[k] for k in ("quoted_total_inr", "leveled_total_inr", "adjustments", "unpriced",
                                              "commercial_terms", "confidence", "confidence_reasons")}
                        for b, v in r["bidders"].items()}}


def tool_should_cost(item_id, data_dir=DEFAULT_DATA_DIR):
    r = _agent(data_dir).run()
    if item_id not in r["benchmark"]:
        return {"error": f"Unknown item '{item_id}'"}
    return {"benchmark": r["benchmark"][item_id],
            "bids": {b: next((x for x in v["price_check"] if x["item_id"] == item_id), None)
                     for b, v in r["bidders"].items()}}


def tool_collusion_screen(data_dir=DEFAULT_DATA_DIR):
    return _agent(data_dir).run()["collusion_screen"]


def tool_prequalify(bidder_id, data_dir=DEFAULT_DATA_DIR):
    return prequalify(bidder_id, _agent(data_dir).pack)


def tool_bid_intelligence_report(data_dir=DEFAULT_DATA_DIR):
    return _agent(data_dir).run()


def money(x):
    return fmt_inr(x)
