"""
Tests for the negotiation agent. Run:  python -m pytest -q

They check (1) the maths is right, (2) every edge case from the team's
table has a defined exit, (3) emails never contain invented numbers.
"""

import copy
import os

import pytest

from negotiation_agent.agent import run_negotiation, run_negotiation_demo
from negotiation_agent.break_even import compute_deals, delay_cost_break_even, WIN_MARGIN_INR
from negotiation_agent.emails import polish_email, numbers_in
from negotiation_agent.loaders import load_demo_inputs
from negotiation_agent.risk_cost import risk_adjusted_cost
from negotiation_agent.schemas import ScopeGap
from negotiation_agent.room import auction_room, count_competitors, history_room, estimate_room

DATA = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")


@pytest.fixture
def demo():
    return load_demo_inputs(DATA, "agent_inputs_stub.json")   # fixed inputs: tests the maths, not the upstream agents


def by_id(bidders, bid_id):
    return next(b for b in bidders if b.bidder_id == bid_id)


# ---------------------------------------------------------------- the story
def test_demo_story_c_wins_cheapest_loses(demo):
    r = compute_deals(demo["tender"], demo["bidders"], demo["benchmarks"], demo["past_tenders"])
    assert r["winner"] == "C"
    cheapest = min(demo["bidders"], key=lambda b: b.quoted_total_inr)
    assert cheapest.bidder_id == "A"                      # cheapest on paper...
    assert r["ranking"][0]["bidder_id"] != "A"            # ...is not the best award


def test_risk_adjusted_cost_is_the_sum(demo):
    b = by_id(demo["bidders"], "B")
    rac = risk_adjusted_cost(b, demo["tender"])
    expected = (b.quoted_total_inr + sum(g.cost_to_close_inr for g in b.scope_gaps)
                + b.p_late * b.days_late_if_late * demo["tender"].delay_cost_per_day_inr)
    assert rac["total_inr"] == pytest.approx(expected)


# ---------------------------------------------------------------- the maths
def test_every_recommended_deal_closes_the_gap(demo):
    r = compute_deals(demo["tender"], demo["bidders"], demo["benchmarks"], demo["past_tenders"])
    for bid_id, d in r["deals"].items():
        if d["role"] == "challenger":
            assert d["recommended_deal"]["total_value_inr"] >= d["gap_to_win_inr"] - 1
            assert d["recommended_deal"]["beats_winner_by_inr"] >= WIN_MARGIN_INR - 1


def test_delivery_break_even_formula(demo):
    r = compute_deals(demo["tender"], demo["bidders"], demo["benchmarks"], demo["past_tenders"])
    b = by_id(demo["bidders"], "B")
    d = r["deals"]["B"]
    days = d["levers"]["delivery"]["days_to_cut"]
    assert days == pytest.approx(d["gap_to_win_inr"] / (b.p_late * 1_500_000), abs=0.1)


def test_delay_cost_break_even_really_ties(demo):
    t = demo["tender"]
    b, c = by_id(demo["bidders"], "B"), by_id(demo["bidders"], "C")
    x = delay_cost_break_even(b, c)["value_inr_per_day"]
    t.delay_cost_per_day_inr = x
    assert risk_adjusted_cost(b, t)["total_inr"] == pytest.approx(risk_adjusted_cost(c, t)["total_inr"], rel=1e-6)


def test_auction_shading_formula(demo):
    a = by_id(demo["bidders"], "C")
    f = auction_room(a, demo["bidders"], demo["benchmarks"])
    market = sum(bm.qty * bm.market_rate_inr for bm in demo["benchmarks"].values())
    c_high = max(market, max(b.quoted_total_inr for b in demo["bidders"])) * 1.05
    n = 3  # A and D share a collusion group -> count once
    assert f.value == pytest.approx((c_high - a.quoted_total_inr) / (n - 1))


def test_colluders_count_as_one_competitor(demo):
    assert count_competitors(demo["bidders"]) == 3
    clean = copy.deepcopy(demo["bidders"])
    for b in clean:
        b.collusion_group = None
    assert count_competitors(clean) == 4


def test_new_supplier_gets_market_average(demo):
    newbie = copy.deepcopy(by_id(demo["bidders"], "C"))
    newbie.bidder_id = "NEW"
    f = history_room(newbie, demo["past_tenders"])
    assert f.confidence == "low"
    assert "no history" in f.note


def test_room_never_exceeds_cost_floor(demo):
    for b in demo["bidders"]:
        r = estimate_room(b, demo["bidders"], demo["benchmarks"], demo["past_tenders"])
        floor = r["methods"]["cost_floor"]["value"]
        assert r["realistic_room"]["value"] <= floor + 1
        assert r["stretch_room"]["value"] <= floor + 1


def test_every_figure_has_source_and_confidence(demo):
    r = estimate_room(demo["bidders"][0], demo["bidders"], demo["benchmarks"], demo["past_tenders"])
    for fig in list(r["methods"].values()) + [r["realistic_room"], r["stretch_room"]]:
        assert fig["source"] and fig["confidence"] in ("high", "medium", "low")
        assert fig["is_estimate"] is True


# ---------------------------------------------------------------- edge cases
def test_collusion_flag_withholds_deal_and_email(demo):
    r = run_negotiation(demo["tender"], demo["bidders"], demo["benchmarks"], demo["past_tenders"])
    for bid_id in ("A", "D"):
        assert r["deals"][bid_id]["status"] == "withheld"
        assert r["emails"][bid_id]["email"] is None
    assert r["emails"]["B"]["email"] is not None
    assert "accusation" in r["collusion_warning"]


def test_prequal_failure_is_excluded(demo):
    bidders = copy.deepcopy(demo["bidders"])
    by_id(bidders, "C").prequal_passed = False
    r = compute_deals(demo["tender"], bidders, demo["benchmarks"], demo["past_tenders"])
    assert "C" not in [row["bidder_id"] for row in r["ranking"]]
    assert r["excluded"][0]["bidder_id"] == "C"


def test_single_bidder_needs_human_review(demo):
    one = [copy.deepcopy(by_id(demo["bidders"], "C"))]
    r = compute_deals(demo["tender"], one, demo["benchmarks"], demo["past_tenders"])
    assert r["status"] == "needs_human_review"
    assert "re-tendering" in r["status_reason"]


def test_too_close_to_call(demo):
    bidders = copy.deepcopy(demo["bidders"])
    c, b = by_id(bidders, "C"), by_id(bidders, "B")
    b.p_late, b.days_late_if_late = c.p_late, c.days_late_if_late
    b.quoted_total_inr = c.quoted_total_inr * 1.01   # 1% apart
    r = compute_deals(demo["tender"], bidders, demo["benchmarks"], demo["past_tenders"])
    assert r["status"] == "needs_human_review"
    assert "too close" in r["status_reason"]


def test_no_realistic_deal_draft_no_email(demo):
    bidders = copy.deepcopy(demo["bidders"])
    b = by_id(bidders, "B")
    b.quoted_total_inr *= 1.25    # 25% more expensive: no lever can close it
    b.p_late = 0.0
    r = run_negotiation(demo["tender"], bidders, demo["benchmarks"], demo["past_tenders"])
    assert r["deals"]["B"]["status"] == "no_realistic_deal"
    assert r["emails"]["B"]["email"] is None


def test_email_never_names_rivals(demo):
    r = run_negotiation_demo(DATA)
    email = r["emails"]["B"]["email"]
    for rival in ("Supplier A", "Supplier C", "Supplier D"):
        assert rival not in email


# ---------------------------------------------------------------- LLM safety
def test_llm_that_changes_a_number_is_rejected():
    template = "Please reduce price by Rs 65.70 lakh (1.33%)."
    sneaky = lambda prompt: "Kindly reduce price by Rs 60.00 lakh (1.33%)."
    out = polish_email(template, sneaky)
    assert out["polished"] is False and out["text"] == template


def test_llm_that_keeps_numbers_is_accepted():
    template = "Please reduce price by Rs 65.70 lakh (1.33%)."
    good = lambda prompt: "We would be grateful if you could reduce the price by Rs 65.70 lakh (1.33%)."
    out = polish_email(template, good)
    assert out["polished"] is True
    assert numbers_in(out["text"]) == numbers_in(template)


def test_llm_offline_falls_back_to_template():
    def broken(prompt):
        raise ConnectionError("offline")
    out = polish_email("Rs 1.00 lakh", broken)
    assert out["polished"] is False and "offline" in out["reason"]


# ---------------------------------------------------------------- must-fix gaps
def _with_must_fix(demo, bidder_id):
    d = copy.deepcopy(demo)
    b = by_id(d["bidders"], bidder_id)
    b.scope_gaps[0].must_fix = True
    return d


def test_must_fix_blocks_price_only_wins_and_is_always_in_the_deal(demo):
    d = _with_must_fix(demo, "A")                 # A's Fe500 gap becomes must-fix
    r = compute_deals(d["tender"], d["bidders"], d["benchmarks"], d["past_tenders"])
    deal = r["deals"]["A"]
    assert deal["levers"]["price"]["feasibility"] == "not_allowed"
    assert any(s.get("must_fix") for s in deal["recommended_deal"]["steps"])
    assert "A" in r["conditions_of_award"]


def test_must_fix_condition_reaches_the_email(demo):
    d = copy.deepcopy(demo)                        # B has no gaps in the stub: add a must-fix one
    by_id(d["bidders"], "B").scope_gaps.append(ScopeGap("I10", "Fire rating 90 min, needs 120", 240000, "test", "high",
                                                        must_fix=True))
    r = run_negotiation(d["tender"], d["bidders"], d["benchmarks"], d["past_tenders"])
    assert "Conditions of award" in r["emails"]["B"]["email"]


# ---------------------------------------------------- delivery risk agent link (8 Dec)
import json
from negotiation_agent.delivery_link import merge_delivery_report
from negotiation_agent.break_even import noise_band

FIXTURE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "delivery_risk_report.json")


def _raw():
    with open(os.path.join(DATA, "agent_inputs_stub.json"), encoding="utf-8") as f:
        inputs = json.load(f)
    with open(FIXTURE, encoding="utf-8") as f:
        report = json.load(f)
    return inputs, report


@pytest.fixture
def linked():
    return load_demo_inputs(DATA, "agent_inputs_stub.json", delivery_report=FIXTURE)


def test_delivery_report_fills_every_bidder():
    inputs, report = _raw()
    merged = merge_delivery_report(inputs, report)
    assert merged["_unmatched"] == []
    for b in merged["bidders"]:
        src = next(x for x in report["negotiation_inputs"] if x["bidder_id"] == b["bidder_id"])
        assert b["p_late"] == src["p_late"] and b["days_late_if_late"] == src["days_late_if_late"]
        assert b["delay_source"].startswith("Delivery risk agent")


def test_short_negotiation_inputs_list_also_works():
    inputs, report = _raw()
    merged = merge_delivery_report(inputs, report["negotiation_inputs"])
    assert all("delivery_actions" not in b for b in merged["bidders"])


def test_wrong_tender_is_refused():
    inputs, report = _raw()
    report["tender_id"] = "SOME-OTHER-TENDER"
    with pytest.raises(ValueError):
        merge_delivery_report(inputs, report)


def test_late_but_harmless_items_get_no_action():
    inputs, report = _raw()
    d = next(b for b in merge_delivery_report(inputs, report)["bidders"] if b["bidder_id"] == "D")
    assert d["delivery_actions"] == []
    assert any("No action needed" in n for n in d["delivery_notes"])


def test_delivery_action_value_follows_the_slider(linked):
    for cost in (1_500_000, 1_000_000):
        linked["tender"].delay_cost_per_day_inr = cost
        r = compute_deals(linked["tender"], linked["bidders"], linked["benchmarks"], linked["past_tenders"])
        for a in r["deals"]["B"]["levers"]["delivery_actions"]:
            assert a["value_to_buyer_inr"] == pytest.approx(a["days_saved"] * cost, abs=1)


def test_b_deal_uses_delivery_agent_lever_not_price(linked):
    r = compute_deals(linked["tender"], linked["bidders"], linked["benchmarks"], linked["past_tenders"])
    steps = r["deals"]["B"]["recommended_deal"]["steps"]
    assert any(s["lever"] == "delivery_action" and s["item_id"] == "I06" for s in steps)
    assert not any(s["lever"] == "price_cut" for s in steps)


def test_without_delivery_report_generic_lever_is_used(demo):
    r = compute_deals(demo["tender"], demo["bidders"], demo["benchmarks"], demo["past_tenders"])
    assert r["deals"]["B"]["levers"]["delivery_actions"] == []


# ---------------------------------------------------- collusion-flagged bid ranked first (8 Dec)
def _flagged_first(linked):
    d = copy.deepcopy(linked)
    by_id(d["bidders"], "A").scope_gaps = []          # A now clearly cheapest, still collusion-flagged
    return d


def test_flagged_bid_ranked_first_is_held_and_best_clean_bid_wins(linked):
    d = _flagged_first(linked)
    r = compute_deals(d["tender"], d["bidders"], d["benchmarks"], d["past_tenders"])
    assert r["ranking"][0]["bidder_id"] == "A" and r["ranking"][0]["held_above_winner"]
    assert r["winner"] == "C" and r["deals"]["C"]["role"] == "winner"
    assert r["deals"]["A"]["role"] == "held_above_winner" and r["deals"]["A"]["status"] == "withheld"
    assert r["status"] == "needs_human_review" and "held" in r["status_reason"]


def test_no_email_pressures_the_clean_winner_with_the_held_bid(linked):
    d = _flagged_first(linked)
    r = run_negotiation(d["tender"], d["bidders"], d["benchmarks"], d["past_tenders"])
    assert r["emails"]["A"]["email"] is None
    assert "best and final" in r["emails"]["C"]["email"]          # C asked as the winner, not as a challenger


# ---------------------------------------------------- simulation noise band (8 Dec)
def test_noise_band_formula(linked):
    a, c = by_id(linked["bidders"], "A"), by_id(linked["bidders"], "C")
    assert a.delay_se_days > 0
    expected = 1.96 * (a.delay_se_days ** 2 + c.delay_se_days ** 2) ** 0.5 * linked["tender"].delay_cost_per_day_inr
    assert noise_band(a, c, linked["tender"]) == pytest.approx(expected)


def test_gap_inside_noise_is_a_statistical_tie(linked):
    d = copy.deepcopy(linked)
    for b in d["bidders"]:
        b.delay_se_days = 50.0                           # huge simulation error: everything is a tie
    r = compute_deals(d["tender"], d["bidders"], d["benchmarks"], d["past_tenders"])
    assert r["closest_pair"]["statistical_tie"] and "statistical tie" in r["status_reason"]


# ---------------------------------------------------- emails (8 Dec)
def test_clarifications_reach_the_email_and_must_fix_is_stated_once(linked):
    d = copy.deepcopy(linked)
    b = by_id(d["bidders"], "B")
    b.scope_gaps.append(ScopeGap("I10", "Fire rating 90 min, needs 120", 240000, "test", "high", must_fix=True))
    b.clarifications = ["Please state the power factor for the generator"]
    r = run_negotiation(d["tender"], d["bidders"], d["benchmarks"], d["past_tenders"])
    email = r["emails"]["B"]["email"]
    assert "Please also confirm" in email and "power factor" in email
    assert email.count("Fire rating 90 min, needs 120") == 1


# ---------------------------------------------------------------- winner ask rule
def _winner_ask(r):
    w = r["deals"][r["winner"]]
    return w["suggested_ask_inr"], w["ask_basis"]


def test_winner_ask_never_exceeds_threat_history_or_room(demo):
    r = compute_deals(demo["tender"], demo["bidders"], demo["benchmarks"], demo["past_tenders"])
    ask, basis = _winner_ask(r)
    assert ask <= basis["history_inr"] + 1e-6 and ask <= basis["realistic_room_inr"] + 1e-6
    if basis["threat_from"]:
        assert ask <= basis["threat_inr"] + 1e-6
        assert ask == pytest.approx(min(basis["threat_inr"], basis["history_inr"], basis["realistic_room_inr"]))


def test_collusion_flagged_rival_is_never_the_threat(demo):
    r = compute_deals(demo["tender"], demo["bidders"], demo["benchmarks"], demo["past_tenders"])
    _, basis = _winner_ask(r)
    flagged = {b.bidder_id for b in demo["bidders"] if b.collusion_group}
    assert basis["threat_from"] not in flagged
