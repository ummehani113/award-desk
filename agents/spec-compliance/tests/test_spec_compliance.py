"""
Tests for the spec compliance agent. Run:  python -m pytest -q

(1) units, grades and rules are right, (2) every edge case has a defined exit,
(3) the output fits the negotiation agent exactly.
"""

import json
import os
import shutil
import sys

import pytest

from spec_compliance_agent.agent import SpecComplianceAgent, update_agent_inputs, NEGOTIATION_GAP_KEYS
from spec_compliance_agent.compare import check_value
from spec_compliance_agent.gaps import find_equivalents, price_item
from spec_compliance_agent.grades import satisfies
from spec_compliance_agent.params import match_param
from spec_compliance_agent.requirements import parse_requirement
from spec_compliance_agent.units import convert, split_value_unit

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
sys.path.insert(0, DATA)
from generate_spec_pack import GOOD, NAMES, SPEC  # noqa: E402  (test-only: names the generator writes)


@pytest.fixture(scope="module")
def agent():
    return SpecComplianceAgent(DATA)


@pytest.fixture(scope="module")
def report(agent):
    return agent.run()


# --------------------------------------------------------------- units and grades
def test_units():
    assert convert(2.5, "MVA", "kVA")[0] == pytest.approx(2500)
    assert convert(2, "h", "min")[0] == pytest.approx(120)
    assert convert(11000, "V", "kV")[0] == pytest.approx(11)
    assert convert(1600, "kWe", "kVA")[0] is None                          # no power factor: not checkable
    assert convert(1600, "kW", "kVA", power_factor=0.8)[0] == pytest.approx(2000)
    assert convert(5, "mm", "kVA")[0] is None
    assert split_value_unit("1,600 kWe") == (1600.0, "kWe")


@pytest.mark.parametrize("offered,required,ok", [
    ("Fe500", "Fe500D", False), ("Fe500D", "Fe500", True), ("Fe550", "Fe500D", False), ("Fe550D", "Fe500D", True),
    ("E350", "E250", True), ("CPCB II", "CPCB IV+", False), ("M40", "M35", True), ("53 grade OPC", "OPC 53", True),
    ("Grade A", "Fe500D", None)])
def test_grades(offered, required, ok):
    assert satisfies(offered, required) is ok


@pytest.mark.parametrize("text,unit,op", [
    ("not less than 500", "N/mm2", "at_least"), ("not more than 0.45", "", "at_most"), ("6.25 +/- 10%", "%", "range"),
    ("Fe500D or better", "", "grade_min"), ("Yes", "", "yes"), ("11", "kV", "equals"), ("Dyn11", "", "equals_text"),
    ("Reputed make", "", "not_checkable")])
def test_requirement_parsing(text, unit, op):
    assert parse_requirement(text, unit)["op"] == op


def test_range_with_percent_tolerance():
    r = parse_requirement("6.25 +/- 10%", "%")
    assert (r["low"], r["high"]) == pytest.approx((5.625, 6.875))
    assert check_value(r, {"raw": "7.2", "value": 7.2, "unit": "%"})[0] == "deviates"


# --------------------------------------------------------------- parameter names
def _reqs(item):
    return [{"parameter": p, "rule": parse_requirement(r, u)} for _, p, r, u, _ in SPEC[item][3]]


def test_every_generator_name_matches_its_requirement():
    for (item, key), names in NAMES.items():
        want = next(p for k, p, *_ in SPEC[item][3] if k == key)
        for style, n in enumerate(names):
            unit = GOOD[(item, key)][style][1]
            r, _, how = match_param(n, unit, _reqs(item))
            assert r is not None and r["parameter"] == want, how


def test_no_wrong_matches_on_unseen_names():
    held = json.load(open(os.path.join(ROOT, "eval", "heldout_param_names.json")))
    spec_unit = {(i, k): u for i, v in SPEC.items() for k, p, r, u, md in v[3]}
    name_of = {(i, k): p for i, v in SPEC.items() for k, p, *_ in v[3]}
    for split in ("dev", "test"):
        for item, name, key in held[split]:
            r, _, _ = match_param(name, spec_unit[(item, key)], _reqs(item))
            assert r is None or r["parameter"] == name_of[(item, key)]   # unmatched is fine; wrong is not


# --------------------------------------------------------------- end to end (demo)
def _gaps(report, b):
    return {g["item_id"] for g in report["bidders"][b]["technical_scope_gaps"]}


def test_demo_findings(report):
    assert _gaps(report, "A") == {"I01"} and _gaps(report, "B") == {"I10"} and _gaps(report, "D") == {"I07"}
    assert _gaps(report, "C") == set() and report["bidders"]["C"]["counts"]["deviates"] == 0
    assert any("I05 Impedance" in m for m in report["bidders"]["D"]["minor_deviations"])
    review_b = " ".join(report["bidders"]["B"]["needs_human_review"])
    assert "power factor" in review_b and "I09" in review_b
    assert report["citations"]["citations_rejected"] == 0


def test_mtc_worst_heat(agent):
    c = agent.check("A", "I01")
    elong = next(r for r in c["results"] if r["parameter"] == "Elongation")
    assert elong["status"] == "deviates" and "HA102" in elong["offered_source"]


def test_conflict_between_bid_line_and_datasheet(agent):
    c = agent.check("D", "I07")
    rating = next(r for r in c["results"] if r["parameter"] == "Rating")
    assert rating["status"] == "deviates" and "conflict" in rating


def test_fire_rating_in_hours_converts(agent):
    c = agent.check("C", "I10")
    assert next(r for r in c["results"] if r["parameter"] == "Fire rating")["status"] == "complies"


def test_pricing(report, agent):
    a = next(g for g in report["bidders"]["A"]["technical_scope_gaps"] if g["item_id"] == "I01")
    assert a["cost_to_close_inr"] == pytest.approx((58000 - 54520) * 1800) and a["must_fix"]
    rows = [{"status": "deviates", "mandatory": True, "parameter": "Rating", "detail": "x", "clause": "4.3",
             "offered_evidence": None}]
    g = price_item("Z", "I07", rows, {"unit_rate_inr": 5_000_000}, agent.pack)
    assert g["cost_to_close_inr"] == 0 and g["confidence"] == "low"       # offered above compliant market rate


def test_equivalents(agent):
    eq = find_equivalents("I07", agent.item_requirements("I07"), agent.pack)
    assert [p["model"] for p in eq["compliant"]] == ["FS-M500"]
    assert find_equivalents("I02", agent.item_requirements("I02"), agent.pack)["summary"].startswith("no compliant")


def test_not_quoted_items_are_left_to_agent_1(agent):
    assert "skipped" in agent.check("A", "I10")


# --------------------------------------------------------------- contract
def test_negotiation_contract(report):
    for row in report["negotiation_inputs"]:
        for g in row["scope_gaps"]:
            assert set(g) == set(NEGOTIATION_GAP_KEYS)


def test_merge_replaces_stub_keeps_commercial(report, tmp_path):
    src = tmp_path / "in.json"
    json.dump({"bidders": [{"bidder_id": "A", "scope_gaps": [
        {"item_id": "I01", "description": "stub", "cost_to_close_inr": 7200000,
         "source": "Spec-compliance agent (stub): Bid A p.4", "confidence": "high"},
        {"item_id": "I10", "description": "Fire-rated cable sealing not quoted (excluded)", "cost_to_close_inr": 4560000,
         "source": "Bid intelligence agent: excluded", "confidence": "medium"}]}]}, open(src, "w"))
    out = update_agent_inputs(str(src), str(tmp_path / "out.json"), report)
    gaps = {g["item_id"]: g for g in out["bidders"][0]["scope_gaps"]}
    assert set(gaps) == {"I01", "I10"}
    assert gaps["I01"]["cost_to_close_inr"] == pytest.approx(6264000) and gaps["I10"]["cost_to_close_inr"] == 4560000


# --------------------------------------------------------------- edge cases
def test_spec_page_that_cannot_be_read_goes_to_a_human(tmp_path, monkeypatch):
    d = tmp_path / "data"
    shutil.copytree(DATA, d)
    a = SpecComplianceAgent(str(d))
    a.pack.spec.tables[1] = a.pack.spec.tables[1][:1]                      # one table lost on page 2
    from spec_compliance_agent.requirements import read_spec
    _, problems = read_spec(a.pack.spec, a.pack.boq)
    assert any("need a human" in p for p in problems)


def test_vague_requirement_is_not_checked():
    assert check_value(parse_requirement("Reputed make", ""), {"raw": "Anything"})[0] == "not_checkable"
