"""
The delivery risk agent: one entry point + small "tool" functions.

Every function here takes and returns plain dicts / JSON-friendly values, so
each can be wrapped as an MCP tool (see mcp_server.py) or called by the
orchestrator.

    from delivery_risk_agent.agent import run_delivery_risk
    report = run_delivery_risk()                 # uses data/ synthetic files

The keys the negotiation agent reads (agent_inputs.json) are produced by
`to_negotiation_inputs(report)`:
    p_late, days_late_if_late, delay_driver, delay_source,
    reliability_score, reliability_source
"""

import json
import os

from .actions import suggest_actions
from .checks import sensitivity
from .impact import assess_bidder, simulate_bidder
from .loaders import load_context
from .reliability import ReliabilityModel
from .schedule import Schedule, ScheduleError
from .timeline import Timeline

DEFAULT_DATA_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")
DEFAULT_RUNS = 10_000
DEFAULT_SEED = 42
CONF_ORDER = ["low", "medium", "high"]


class DeliveryRiskAgent:
    """Loads everything once; each method is one step or one tool."""

    def __init__(self, data_dir=DEFAULT_DATA_DIR, llm=None, n=DEFAULT_RUNS, seed=DEFAULT_SEED):
        self.ctx = load_context(data_dir)
        self.n, self.seed = n, seed
        self.timeline = Timeline(self.ctx.tender.project_start)
        self.model = ReliabilityModel(self.ctx.history, self.ctx.factors, self.ctx.tender.po_date, llm=llm)
        try:
            self.schedule = Schedule(self.ctx.activities, self.ctx.tender.site_handling_days)
            self.schedule_error = None
        except ScheduleError as exc:
            self.schedule, self.schedule_error = None, str(exc)

    # step 1
    def reliability(self, supplier_id):
        return self.model.summary(supplier_id)

    # steps 2 + 3
    def assess(self, bidder_id):
        if self.schedule is None:
            return {"bidder_id": bidder_id, "error": f"Schedule unusable: {self.schedule_error}",
                    "needs_human_review": True}
        return assess_bidder(self.ctx, self.model, self.timeline, self.schedule, bidder_id, self.n, self.seed)

    # step 4
    def actions(self, bidder_id, result=None):
        result = result or self.assess(bidder_id)
        if "error" in result:
            return []
        sims, _, _ = simulate_bidder(self.ctx, self.model, self.timeline, self.schedule, bidder_id,
                                     self.n, self.seed)
        return suggest_actions(self.ctx, self.model, self.timeline, self.schedule, bidder_id, result,
                               sims, self.n, self.seed)

    def run(self, with_checks=True):
        tender = self.ctx.tender
        report = {
            "agent": "delivery-risk-agent",
            "tender_id": tender.tender_id, "package": tender.package,
            "po_date": tender.po_date, "project_start": tender.project_start,
            "delay_cost_per_day_inr": tender.delay_cost_per_day_inr,
            "runs": self.n, "seed": self.seed,
            "schedule": None, "bidders": {},
        }
        if self.schedule is None:
            report["error"] = f"Schedule unusable: {self.schedule_error}. A human must fix schedule.csv."
            report["needs_human_review"] = True
            return report
        s = self.schedule
        report["schedule"] = {
            "planned_finish": self.timeline.date(s.finish),
            "final_milestone": f"{s.final} {s.acts[s.final].name}",
            "critical_path": s.critical_path(),
            "need_by": {i: self.timeline.date(s.need_by(i)) for i in s.items()},
            "float_days": {i: s.item_float(i) for i in s.items()},
        }
        checks = sensitivity(self.ctx, self.model, self.timeline, s, seed=self.seed) if with_checks else None
        depends = (checks or {}).get("bidders_whose_ranking_depends_on", {})

        for b in self.ctx.bidders:
            res = self.assess(b)
            rel = self.reliability(b)
            res["actions"] = self.actions(b, res)
            conf = rel["overall"]["on_time"]["confidence"]
            reasons = [f"reliability based on {rel['overall']['n_orders']} past orders"]
            if b in depends:
                conf = "low"
                reasons.append("ranking changes if these factors are wrong: " + ", ".join(depends[b]))
            if res["needs_review_items"]:
                conf = "low"
                reasons.append("missing data for: " + ", ".join(res["needs_review_items"]))
            res["reliability"] = rel
            res["confidence"] = conf
            res["confidence_reasons"] = reasons
            res["needs_human_review"] = conf == "low"
            res.pop("_by_item", None)
            res.pop("_mean_slip", None)
            report["bidders"][b] = res

        report["sensitivity"] = checks
        report["negotiation_inputs"] = to_negotiation_inputs(report)
        report["disclaimer"] = (
            "All risks are ESTIMATES from a simulation, with stated confidence. "
            + ("This run uses SYNTHETIC data with fictional suppliers. " if tender.data_is_synthetic else "")
            + "Numbers come from code; an LLM only labels history remarks, from a fixed list."
        )
        return report


def to_negotiation_inputs(report):
    """Exactly the fields the negotiation agent reads for each bidder."""
    out = []
    for b, r in report.get("bidders", {}).items():
        if "error" in r:
            continue
        rel = r["reliability"]["overall"]
        out.append({
            "bidder_id": b,
            "p_late": round(r["p_late"]["value"], 3),
            "days_late_if_late": round(r["days_late_if_late"]["value"], 1),
            "delay_driver": r["delay_driver"],
            "delay_source": f"Delivery risk agent: {report['runs']:,} simulated runs + CPM replay; "
                            f"confidence {r['confidence']}",
            "expected_slip_se_days": r.get("expected_slip_se_days", 0.0),
            "reliability_score": round(rel["on_time"]["value"], 3),
            "reliability_source": f"Delivery risk agent: delivery_history.csv, {rel['n_orders']} orders, "
                                  f"90% range {rel['range_90'][0]:.0%}-{rel['range_90'][1]:.0%}",
        })
    return out


def update_agent_inputs(agent_inputs_path, out_path, report):
    """Copy the negotiation agent's agent_inputs.json, replacing the delivery stubs with real values."""
    with open(agent_inputs_path, encoding="utf-8") as f:
        data = json.load(f)
    by_id = {x["bidder_id"]: x for x in to_negotiation_inputs(report)}
    for bidder in data.get("bidders", []):
        new = by_id.get(bidder["bidder_id"])
        if new:
            bidder.update({k: v for k, v in new.items() if k != "bidder_id"})
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1)
    return data


# ---------------------------------------------------------------------------
# Tool-style functions (thin wrappers, dict in -> dict out)
# ---------------------------------------------------------------------------
_AGENTS = {}


def _agent(data_dir=DEFAULT_DATA_DIR, n=DEFAULT_RUNS):
    key = (data_dir, n)
    if key not in _AGENTS:
        _AGENTS[key] = DeliveryRiskAgent(data_dir, n=n)
    return _AGENTS[key]


def tool_get_reliability(supplier_id, data_dir=DEFAULT_DATA_DIR):
    """Step 1: on-time score overall, per season and per season x item group, with evidence rows."""
    return _agent(data_dir).reliability(supplier_id)


def tool_simulate_arrival(bidder_id, item_id, data_dir=DEFAULT_DATA_DIR):
    """Step 2 for one item: promised vs simulated arrival dates and what adds delay."""
    a = _agent(data_dir)
    if item_id not in a.ctx.items:
        return {"error": f"Unknown item '{item_id}'"}
    res = a.assess(bidder_id)
    if "error" in res:
        return res
    return next(r for r in res["item_risks"] if r["item_id"] == item_id)


def tool_project_impact(bidder_id, data_dir=DEFAULT_DATA_DIR):
    """Step 3: chance the project slips, by how much, and which item and cause drive it."""
    res = _agent(data_dir).assess(bidder_id)
    res.pop("_by_item", None)
    res.pop("_mean_slip", None)
    return res


def tool_suggest_actions(bidder_id, data_dir=DEFAULT_DATA_DIR):
    """Step 4: levers that target the real cause, valued in rupees."""
    return {"bidder_id": bidder_id, "actions": _agent(data_dir).actions(bidder_id)}


def tool_delivery_risk(data_dir=DEFAULT_DATA_DIR, with_checks=True):
    """All bidders, full report, plus the fields for the negotiation agent."""
    return _agent(data_dir).run(with_checks=with_checks)
