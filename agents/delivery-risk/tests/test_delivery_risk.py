"""
Tests for the delivery risk agent. Run:  python -m pytest -q

They check (1) the maths is right, (2) every edge case has a defined exit,
(3) the output fits the negotiation agent's inputs exactly.
"""

import csv
import json
import os
import shutil

import numpy as np
import pytest

from delivery_risk_agent.agent import DeliveryRiskAgent, to_negotiation_inputs, update_agent_inputs
from delivery_risk_agent.loaders import load_context
from delivery_risk_agent.reliability import ReliabilityModel, INDUSTRY_ON_TIME
from delivery_risk_agent.remarks import keyword_tag, tag_remark
from delivery_risk_agent.schedule import Schedule, ScheduleError
from delivery_risk_agent.schemas import Activity, HistoryRow, Leg
from delivery_risk_agent.simulate import simulate_item, _triangular_from_uniform
from delivery_risk_agent.timeline import Timeline

DATA = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")
N = 4000

NEGOTIATION_KEYS = {"p_late", "days_late_if_late", "delay_driver", "delay_source",
                    "reliability_score", "reliability_source"}


@pytest.fixture(scope="module")
def ctx():
    return load_context(DATA)


@pytest.fixture(scope="module")
def report():
    return DeliveryRiskAgent(DATA, n=N).run(with_checks=False)


def copy_data(tmp_path):
    dst = tmp_path / "data"
    shutil.copytree(DATA, dst)
    return str(dst)


def rewrite_csv(path, keep=lambda r: True, change=lambda r: r):
    with open(path, encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
        fields = list(rows[0].keys())
    rows = [change(dict(r)) for r in rows if keep(r)]
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)


class ZeroSlip:
    """A perfectly reliable supplier, for exact checks."""
    def sample_slip(self, supplier, season, group, n, rng):
        return np.zeros(n)


# ---------------------------------------------------------------------------
# Step 1a: remarks
# ---------------------------------------------------------------------------
def test_remark_tags(ctx):
    f = ctx.factors
    assert keyword_tag("held at JNPT, berth congestion", f)[0] == "external:RF01"
    assert keyword_tag("customs query on BoE", f)[0] == "external:RF02"
    assert keyword_tag("fog on NH44, truck halted", f)[0] == "external:RF03"
    assert keyword_tag("rake delayed due to fog", f)[0] == "external:RF04"
    assert keyword_tag("mill allotment pending", f)[0] == "supplier"
    assert keyword_tag("delayed", f)[0] == "unknown"
    assert keyword_tag("", f)[0] == "none"
    assert keyword_tag("GRN done", f)[0] == "none"


def test_llm_label_must_be_allowed(ctx):
    assert tag_remark("weird text", ctx.factors, llm=lambda p: "external:RF02")[0] == "external:RF02"
    assert tag_remark("weird text", ctx.factors, llm=lambda p: "the port, probably")[0] == "unknown"

    def broken(p):
        raise ConnectionError
    assert tag_remark("weird text", ctx.factors, llm=broken)[0] == "unknown"


# ---------------------------------------------------------------------------
# Step 1b/c: reliability
# ---------------------------------------------------------------------------
def _row(i, supplier, promised, actual, remark="", order="2026-06-01"):
    return HistoryRow(f"T{i}", supplier, "rebar", order, promised, actual, 1, 1, remark)


def test_cold_start_is_industry_prior(ctx):
    m = ReliabilityModel([], ctx.factors, "2026-12-14")
    fig = m.figure("NEW")
    assert fig["on_time"]["value"] == pytest.approx(INDUSTRY_ON_TIME)
    assert fig["on_time"]["confidence"] == "low"
    assert fig["range_90"][1] - fig["range_90"][0] > 0.3   # wide range = honest uncertainty


def test_outside_delays_not_blamed_on_supplier(ctx):
    port = [_row(i, "X", "2026-06-10", "2026-06-25", "held at JNPT") for i in range(10)]
    own = [_row(i, "Y", "2026-06-10", "2026-06-25", "mill backlog") for i in range(10)]
    m = ReliabilityModel(port + own, ctx.factors, "2026-12-14")
    assert m.figure("X")["on_time"]["value"] > 0.85
    assert m.figure("Y")["on_time"]["value"] < 0.5


def test_recent_orders_count_more(ctx):
    old_bad = [_row(i, "Z", "2023-01-10", "2023-01-30", "mill backlog", order="2023-01-01") for i in range(10)]
    new_good = [_row(100 + i, "Z", "2026-11-10", "2026-11-10", "", order="2026-11-01") for i in range(10)]
    m = ReliabilityModel(old_bad + new_good, ctx.factors, "2026-12-14")
    assert m.figure("Z")["on_time"]["value"] > 0.6   # unweighted would be about 0.5


def test_season_is_learned_from_history(ctx):
    m = ReliabilityModel(ctx.history, ctx.factors, ctx.tender.po_date)
    q1 = m.figure("A", "Jan-Mar", "steel")["on_time"]["value"]
    rest = m.figure("A", "rest of year", "steel")["on_time"]["value"]
    assert q1 < rest - 0.15


# ---------------------------------------------------------------------------
# Step 2: simulation
# ---------------------------------------------------------------------------
def test_no_delays_means_arrival_on_promise(ctx):
    tl = Timeline(ctx.tender.project_start)
    legs = [Leg(1, "production", "x", "x", 0, ())]
    s = simulate_item(ctx, ZeroSlip(), tl, "C", "I01", 100, np.random.default_rng(0), legs_override=legs)
    assert np.allclose(s["arrival"], s["promise_day"])


def test_factor_only_fires_in_its_months(ctx):
    tl = Timeline(ctx.tender.project_start)
    rng = np.random.default_rng(1)
    # D's trays travel through north India in February: fog fires, monsoon (Jun-Sep) never does
    s = simulate_item(ctx, ZeroSlip(), tl, "D", "I09", 5000, rng)
    assert (s["components"]["RF03"] > 0).mean() == pytest.approx(0.60, abs=0.03)
    assert (s["components"].get("RF05", np.zeros(1)) == 0).all()


def test_triangular_inverse_cdf():
    u = np.random.default_rng(2).random(200_000)
    x = _triangular_from_uniform(u, 4, 8, 15)
    assert x.min() >= 4 and x.max() <= 15
    assert x.mean() == pytest.approx((4 + 8 + 15) / 3, abs=0.05)


# ---------------------------------------------------------------------------
# Step 3: schedule
# ---------------------------------------------------------------------------
def test_baseline_cpm(ctx):
    s = Schedule(ctx.activities, ctx.tender.site_handling_days)
    assert s.finish == 175
    assert "A10" in s.critical_path() and "A06" not in s.critical_path()
    assert s.item_float("I09") == 70
    assert s.need_by("I01") == 10 - 3


def test_late_but_harmless_vs_critical(ctx):
    s = Schedule(ctx.activities, ctx.tender.site_handling_days)
    on_time = {i: np.array([s.need_by(i)]) for i in s.items()}
    trays_late = dict(on_time, I09=on_time["I09"] + 30)       # 30 days late, 70 days spare
    slip, _ = s.replay(trays_late)
    assert slip[0] == 0
    gens_late = dict(on_time, I06=on_time["I06"] + 10)        # 10 days late, no spare time
    slip, binding = s.replay(gens_late)
    assert slip[0] == pytest.approx(10)
    assert s.trace_cause(binding, 0) == "I06"


def test_schedule_loop_is_caught():
    acts = [Activity("X", "x", 1, ("Y",), ()), Activity("Y", "y", 1, ("X",), ())]
    with pytest.raises(ScheduleError):
        Schedule(acts, 3)


# ---------------------------------------------------------------------------
# Whole agent on the demo data (the hidden stories)
# ---------------------------------------------------------------------------
def test_finds_the_stories(report):
    b = report["bidders"]
    assert "(I01)" in b["A"]["delay_driver"] and "supplier slip" in b["A"]["delay_driver"]
    assert "(I06)" in b["B"]["delay_driver"]
    assert "port congestion" in b["B"]["delay_driver"] or "customs" in b["B"]["delay_driver"]
    assert b["C"]["p_late"]["value"] == min(x["p_late"]["value"] for x in b.values())
    trays = next(i for i in b["D"]["item_risks"] if i["item_id"] == "I09")
    assert trays["p_arrive_late"] > 0.4 and trays["p_causes_slip"] < 0.02
    assert any("optimistic_quote: I07" in f for f in b["B"]["flags"])


def test_actions_target_the_cause(report):
    a = {x["lever"] for x in report["bidders"]["A"]["actions"]}
    b = {x["lever"] for x in report["bidders"]["B"]["actions"]}
    d = report["bidders"]["D"]["actions"]
    assert a == {"L01"}
    assert "L02" in b
    assert all(x["lever"] == "none" for x in d)


def test_negotiation_contract(report):
    for row in to_negotiation_inputs(report):
        assert NEGOTIATION_KEYS <= set(row)
        assert 0 <= row["p_late"] <= 1 and 0 <= row["reliability_score"] <= 1
        assert row["days_late_if_late"] >= 0


def test_update_agent_inputs_only_touches_delivery_fields(report, tmp_path):
    src = tmp_path / "agent_inputs.json"
    json.dump({"tender": {"tender_id": "T"}, "bidders": [
        {"bidder_id": "A", "quoted_total_inr": 1.0, "p_late": 0.5, "scope_gaps": [1]}]}, open(src, "w"))
    out = update_agent_inputs(str(src), str(tmp_path / "out.json"), report)
    bidder = out["bidders"][0]
    assert bidder["quoted_total_inr"] == 1.0 and bidder["scope_gaps"] == [1]
    assert bidder["p_late"] == round(report["bidders"]["A"]["p_late"]["value"], 3)


def test_same_seed_same_answer():
    r1 = DeliveryRiskAgent(DATA, n=2000, seed=5).assess("B")
    r2 = DeliveryRiskAgent(DATA, n=2000, seed=5).assess("B")
    assert r1["p_late"]["value"] == r2["p_late"]["value"]


# ---------------------------------------------------------------------------
# Edge cases
# ---------------------------------------------------------------------------
def test_missing_route_is_flagged(tmp_path):
    d = copy_data(tmp_path)
    rewrite_csv(os.path.join(d, "routes.csv"), keep=lambda r: not (r["bidder_id"] == "C" and r["item_id"] == "I05"))
    r = DeliveryRiskAgent(d, n=1000).assess("C")
    assert "I05" in r["needs_review_items"]
    assert any("route missing" in f and "no city assumed" in f for f in r["flags"])


def test_item_not_in_schedule(tmp_path):
    d = copy_data(tmp_path)
    rewrite_csv(os.path.join(d, "schedule.csv"),
                change=lambda r: {**r, "materials": r["materials"].replace("I10", "").strip(";")})
    r = DeliveryRiskAgent(d, n=1000).assess("C")
    row = next(i for i in r["item_risks"] if i["item_id"] == "I10")
    assert row["p_causes_slip"] is None and "I10" in r["needs_review_items"]


def test_order_after_need_by(tmp_path):
    d = copy_data(tmp_path)
    t = json.load(open(os.path.join(d, "tender.json")))
    t["po_date"] = "2027-02-01"
    json.dump(t, open(os.path.join(d, "tender.json"), "w"))
    r = DeliveryRiskAgent(d, n=1000).assess("C")
    assert any(f.startswith("order_after_need_by: I01") for f in r["flags"])


def test_schedule_loop_goes_to_human(tmp_path):
    d = copy_data(tmp_path)
    rewrite_csv(os.path.join(d, "schedule.csv"),
                change=lambda r: {**r, "predecessors": "A13"} if r["activity_id"] == "A01" else r)
    rep = DeliveryRiskAgent(d, n=500).run(with_checks=False)
    assert rep["needs_human_review"] and "loop" in rep["error"]


def test_new_bidder_without_history_or_data():
    a = DeliveryRiskAgent(DATA, n=500)
    rel = a.reliability("E")
    assert "cold_start" in rel
    r = a.assess("E")                          # no quotes, no routes: falls back, flags everything
    assert len(r["needs_review_items"]) == len(a.ctx.items)


def test_remark_with_no_reason_is_never_sent_to_the_ai(ctx):
    asked = []
    def llm(p):
        asked.append(p)
        return "external:RF02"
    for remark in ["delayed", "delay, see mail", "pending", "late - followed up"]:
        assert tag_remark(remark, ctx.factors, llm=llm)[0] == "unknown"
    assert asked == []                                     # a guess could excuse the supplier
    assert tag_remark("container stuck, vessel waiting for berth", ctx.factors, llm=llm)[0] != "supplier"
