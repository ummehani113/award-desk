"""
The spec compliance agent: one entry point + small "tool" functions.

    from spec_compliance_agent.agent import SpecComplianceAgent
    report = SpecComplianceAgent("data").run()

The negotiation agent reads TECHNICAL scope gaps from `to_negotiation_inputs(report)`
(item_id, description, cost_to_close_inr, source, confidence). Items the bidder did
not quote at all are the bid intelligence agent's commercial gaps and are skipped here.
"""

import json
import os

from award_common import CitationLog

from .compare import check_item
from .gaps import find_equivalents, price_item, severity
from .loaders import load_pack
from .requirements import read_spec
from .submittals import from_bid_line, read_datasheet, read_mtc

DEFAULT_DATA_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")
NEGOTIATION_GAP_KEYS = ("item_id", "description", "cost_to_close_inr", "source", "confidence", "must_fix")


class SpecComplianceAgent:
    def __init__(self, data_dir=DEFAULT_DATA_DIR, bid_lines=None):
        """bid_lines: optional {bidder: [line, ...]} from the bid intelligence agent's report
        (its line_items). Without it, data/bid_lines.json is used (same format)."""
        self.pack = load_pack(data_dir)
        if bid_lines is not None:
            self.pack.bid_lines = {b: {l["item_id"]: l for l in lines} for b, lines in bid_lines.items()}
        self.citations = CitationLog()
        self.requirements, self.spec_problems = read_spec(self.pack.spec, self.pack.boq, self.citations)
        self._mtc = {}

    def item_requirements(self, item_id):
        return [r for r in self.requirements if r["item_id"] == item_id]

    def check(self, bidder, item_id):
        line = self.pack.bid_lines.get(bidder, {}).get(item_id)
        if line is None:
            return {"bidder_id": bidder, "item_id": item_id, "skipped": "not quoted (commercial gap, agent 1)"}
        reqs = self.item_requirements(item_id)
        ds = self.pack.datasheets.get((bidder, item_id))
        values, unmatched, pf = read_datasheet(ds, reqs, self.citations) if ds else ({}, [], None)
        mtc = None
        if bidder in self.pack.mtcs and any("proof" in r["parameter"].lower() for r in reqs):
            if bidder not in self._mtc:
                self._mtc[bidder] = read_mtc(self.pack.mtcs[bidder], self.citations)
            mtc = self._mtc[bidder]
        rows = check_item(reqs, values, pf, from_bid_line(line["description_as_quoted"]), mtc, ds is not None, None)
        for r in rows:
            r["severity"] = severity(r) if r["status"] == "deviates" else None
        return {"bidder_id": bidder, "item_id": item_id, "item": self.pack.boq[item_id]["item"],
                "datasheet": ds.name if ds else None, "power_factor_stated": pf,
                "results": rows, "unmatched_parameters": [{"name": u["name"], "value": u["raw"], "why": u["match"]}
                                                          for u in unmatched],
                "mtc_heats": mtc["heats"] if mtc else None}

    def run(self):
        report = {"agent": "spec-compliance-agent", "spec_problems": self.spec_problems,
                  "requirements": len(self.requirements), "bidders": {}}
        for b in sorted(self.pack.bid_lines):
            items, gaps, review, minor = [], [], [], []
            for item_id in self.pack.boq:
                c = self.check(b, item_id)
                if "skipped" in c:
                    continue
                items.append(c)
                rows = c["results"]
                g = price_item(b, item_id, rows, self.pack.bid_lines[b][item_id], self.pack)
                if g:
                    g["equivalents"] = find_equivalents(item_id, self.item_requirements(item_id), self.pack)
                    gaps.append(g)
                for r in rows:
                    tag = f"{item_id} {r['parameter']}"
                    if r["status"] == "deviates" and r["severity"] == "minor":
                        minor.append(f"{tag}: {r['detail']} (minor: accept or reject)")
                    if r["status"] == "missing":
                        review.append(f"{tag}: {r['detail']}; ask the bidder")
                    if r["status"] == "not_checkable" and r.get("mandatory"):
                        review.append(f"{tag}: {r['detail']}")
                    if "conflict" in r:
                        review.append(f"{tag}: {r['conflict']}")
                for u in c["unmatched_parameters"]:
                    review.append(f"{item_id}: datasheet parameter '{u['name']}' not matched to the spec ({u['why']})")
            n = {s: sum(r["status"] == s for c in items for r in c["results"])
                 for s in ("complies", "deviates", "missing", "not_checkable")}
            conf = "high" if not review else "medium" if len(review) <= 3 else "low"
            report["bidders"][b] = {
                "bidder_id": b, "counts": n, "technical_scope_gaps": gaps, "minor_deviations": minor,
                "needs_human_review": review, "confidence": conf, "items": items,
            }
        report["citations"] = self.citations.summary()
        report["negotiation_inputs"] = to_negotiation_inputs(report)
        report["disclaimer"] = ("SYNTHETIC spec, submittals and catalogue with fictional makes. Severity rules are a "
                                "design choice for an engineer to review. Numbers come from code; every result cites "
                                "the spec clause and the submittal page.")
        return report


def to_negotiation_inputs(report):
    return [{"bidder_id": b, "scope_gaps": [{k: g[k] for k in NEGOTIATION_GAP_KEYS} for g in r["technical_scope_gaps"]]}
            for b, r in report["bidders"].items()]


def update_agent_inputs(agent_inputs_path, out_path, report):
    """Replace stub technical gaps with real ones; keep commercial gaps (missing items, GST, freight)
    from the bid intelligence agent. One gap per bidder and item."""
    with open(agent_inputs_path, encoding="utf-8") as f:
        data = json.load(f)
    mine = {x["bidder_id"]: x["scope_gaps"] for x in to_negotiation_inputs(report)}
    for bidder in data.get("bidders", []):
        if bidder["bidder_id"] not in mine:
            continue
        new = mine[bidder["bidder_id"]]
        covered = {g["item_id"] for g in new}
        kept = [g for g in bidder.get("scope_gaps", [])
                if g["item_id"] not in covered and "spec-compliance agent (stub)" not in g.get("source", "").lower()]
        bidder["scope_gaps"] = kept + new
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1)
    return data


_AGENTS = {}


def _agent(data_dir=DEFAULT_DATA_DIR):
    if data_dir not in _AGENTS:
        _AGENTS[data_dir] = SpecComplianceAgent(data_dir)
    return _AGENTS[data_dir]


def tool_extract_requirements(item_id, data_dir=DEFAULT_DATA_DIR):
    a = _agent(data_dir)
    return {"item_id": item_id, "requirements": a.item_requirements(item_id), "spec_problems": a.spec_problems}


def tool_check_submittal(bidder_id, item_id, data_dir=DEFAULT_DATA_DIR):
    return _agent(data_dir).check(bidder_id, item_id)


def tool_price_gaps(bidder_id, data_dir=DEFAULT_DATA_DIR):
    r = _agent(data_dir).run()["bidders"].get(bidder_id)
    if r is None:
        return {"error": f"Unknown bidder '{bidder_id}'"}
    return {k: r[k] for k in ("technical_scope_gaps", "minor_deviations", "needs_human_review", "counts", "confidence")}


def tool_find_equivalents(item_id, data_dir=DEFAULT_DATA_DIR):
    a = _agent(data_dir)
    return find_equivalents(item_id, a.item_requirements(item_id), a.pack)


def tool_spec_compliance_report(data_dir=DEFAULT_DATA_DIR):
    return _agent(data_dir).run()
