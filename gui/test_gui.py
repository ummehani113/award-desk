"""GUI engine tests: python -m pytest gui/test_gui.py"""
import io
import json
import os
import shutil
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import engine  # noqa: E402
import explain  # noqa: E402


@pytest.fixture(scope="module")
def state(tmp_path_factory):
    engine.COMPANY = str(tmp_path_factory.mktemp("company"))
    shutil.rmtree(engine.COMPANY)
    engine.RUNS = str(tmp_path_factory.mktemp("runs"))
    engine.ensure_company_data()
    return engine.run_agents(engine.new_run(engine.demo_bids()), runs=10_000)


def test_demo_result(state):
    r4 = engine.negotiate(state)
    assert r4["winner"] == "C" and r4["held_above_winner"] == ["A"]
    assert r4["closest_pair"]["statistical_tie"]


def test_clearing_collusion_makes_a_winner(state):
    d = engine.default_decisions()
    d["cleared"] = ["A"]
    assert engine.negotiate(state, d)["winner"] == "A"


def test_waiving_must_fix_removes_its_cost(state):
    d = engine.default_decisions()
    base = next(r for r in engine.negotiate(state)["ranking"] if r["bidder_id"] == "B")
    d["waived"] = [["B", "I10"]]
    after = next(r for r in engine.negotiate(state, d)["ranking"] if r["bidder_id"] == "B")
    assert round(base["risk_adjusted_cost_inr"] - after["risk_adjusted_cost_inr"]) == 240000


def test_rate_correction_changes_quote(state):
    d = engine.default_decisions()
    d["corrections"] = {"C|I02": 380.0}
    c0 = next(r for r in engine.negotiate(state)["ranking"] if r["bidder_id"] == "C")["quoted_total_inr"]
    line = next(l for l in state["bid_lines"]["C"] if l["item_id"] == "I02")
    c1 = next(r for r in engine.negotiate(state, d)["ranking"] if r["bidder_id"] == "C")["quoted_total_inr"]
    assert round(c1 - c0) == round((380.0 - line["unit_rate_inr"]) * line["qty"])


def test_thresholds_are_computed(state):
    th = engine.thresholds(state, engine.default_decisions())
    flip = next(t for t in th if t["before"][0] == "B" and t["after"][0] == "C")
    assert 40_000 < flip["at"] < 60_000       # B wins only below ~Rs 50k/day
    top = next(t for t in th if t["before"][3] == "A" and t["after"][3] == "C")
    assert 1_500_000 < top["at"] < 1_600_000  # C overtakes A at ~Rs 15.6 lakh/day


def test_builtin_answers(state):
    d = engine.default_decisions()
    F = explain.facts(state, engine.negotiate(state), d)
    ans, used = explain.builtin_answer("Why did C win?", F)
    assert "C is recommended" in ans and "collusion" in ans and used


def test_ai_answer_with_invented_number_is_discarded(state, monkeypatch):
    F = explain.facts(state, engine.negotiate(state), engine.default_decisions())

    class Fake(io.BytesIO):
        def __enter__(self): return self
        def __exit__(self, *a): pass
    monkeypatch.setattr(explain.urllib.request, "urlopen",
                        lambda *a, **k: Fake(json.dumps({"response": "C won because it is Rs 9.99 crore cheaper [2]"}).encode()))
    ans, used, note = explain.ollama_answer("Why did C win?", F, [], "llama3.2")
    assert "9.99" not in ans and "discarded" in note


def test_ai_down_falls_back(state, monkeypatch):
    F = explain.facts(state, engine.negotiate(state), engine.default_decisions())
    def boom(*a, **k): raise OSError("no server")
    monkeypatch.setattr(explain.urllib.request, "urlopen", boom)
    ans, used, note = explain.ollama_answer("Why is A held?", F, [], "llama3.2")
    assert "collusion" in ans and "unavailable" in note


def test_save_to_history(state):
    r4 = engine.negotiate(state)
    assert engine.save_to_history(state, r4, "C", {"C": 49.5}) == 4
    rows = engine.read_csv("negotiation/past_tenders.csv")
    mine = [r for r in rows if r["tender_id"] == state["inputs"]["tender"]["tender_id"]]
    assert len(mine) == 4 and any(r["won"] == "True" and r["bidder_id"] == "C" for r in mine)


def test_lowest_quote_answer_is_about_the_cheapest_bid(state):
    F = explain.facts(state, engine.negotiate(state), engine.default_decisions())
    ans, _ = explain.builtin_answer("Why not the lowest quote (A)?", F)
    assert ans.startswith("- The lowest quote is A") and "true cost" in ans


def test_collusion_stats_in_plain_words():
    out = explain.humanize("pricing p = 1.4e-05; typical spread 0.012")
    assert "about 1 in 71,000" in out and "1.2%" in out and "e-05" not in out
