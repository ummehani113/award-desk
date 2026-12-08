"""
End-to-end: the four agents in order, with real hand-offs. Run from the repo root:  python -m pytest
"""

import json
import os

import pytest

import _paths  # noqa: F401
from run_award_desk import OUT, run_award_desk


@pytest.fixture(scope="module")
def chain():
    report = run_award_desk(runs=3000, refresh_negotiation_data=False, verbose=False)
    with open(os.path.join(OUT, "award_desk_report.json"), encoding="utf-8") as f:
        return report, json.load(f)


def test_agent_2_uses_agent_1_lines(chain):
    _, full = chain
    a1 = {l["item_id"] for l in full["bid_intelligence"]["bidders"]["A"]["line_items"]}
    a2 = {c["item_id"] for c in full["spec_compliance"]["bidders"]["A"]["items"]}
    assert a1 == a2 and "I10" not in a2           # A's missing item is agent 1's gap, not checked twice


def test_every_gap_once_per_bidder_and_item(chain):
    _, full = chain
    with open(os.path.join(OUT, "negotiation_data", "agent_inputs.json"), encoding="utf-8") as f:
        inputs = json.load(f)
    for b in inputs["bidders"]:
        ids = [g["item_id"] for g in b["scope_gaps"]]
        assert len(ids) == len(set(ids)), b["bidder_id"]
        assert not any("stub" in g["source"].lower() for g in b["scope_gaps"])
        for k, v in b.items():                                  # no placeholder source survives anywhere
            if k.endswith("_source"):
                assert "stub" not in str(v).lower(), (b["bidder_id"], k)


def test_negotiation_sees_real_values(chain):
    report, full = chain
    n = full["negotiation"]
    assert n["status"] == "needs_human_review"              # A and C too close to call
    assert set(n["conditions_of_award"]) == {"A", "B", "D"}  # must-fix gaps from agent 2
    for b in ("A", "D"):                                     # collusion flag from agent 1 holds emails
        assert n["emails"][b]["email"] is None
    assert report["citations"]["rejected"] == 0


def test_must_fix_bidders_cannot_win_on_price_alone(chain):
    _, full = chain
    for b, deal in full["negotiation"]["deals"].items():
        if deal.get("conditions_of_award") and deal.get("role") == "challenger":
            assert deal["levers"]["price"]["feasibility"] == "not_allowed"


def test_clean_bid_wins_over_held_flagged_bid(chain):
    _, full = chain
    n = full["negotiation"]
    assert n["ranking"][0]["bidder_id"] == "A" and n["ranking"][0]["held_above_winner"]
    assert n["winner"] == "C"
    assert "best and final" in n["emails"]["C"]["email"]


def test_delivery_levers_reach_b_deal_in_process(chain):
    _, full = chain
    steps = full["negotiation"]["deals"]["B"]["recommended_deal"]["steps"]
    assert any(s["lever"] == "delivery_action" and s["item_id"] == "I06" for s in steps)
    assert not any(s["lever"] == "price_cut" for s in steps)


def test_a_and_c_reported_as_statistical_tie(chain):
    _, full = chain
    cp = full["negotiation"]["closest_pair"]
    assert set(cp["bidders"]) == {"A", "C"} and cp["noise_band_inr"] > 0


def test_clarifications_from_agents_1_and_2_in_emails(chain):
    _, full = chain
    e = full["negotiation"]["emails"]
    assert "power factor" in e["B"]["email"]                 # agent 2: kWe without a power factor
    assert "I08" in e["C"]["email"]                          # agent 1: misprinted line amount


def test_chain_does_not_overwrite_negotiation_data_by_default():
    import run_award_desk as rad
    import inspect
    assert inspect.signature(rad.run_award_desk).parameters["refresh_negotiation_data"].default is False


def test_ask_to_winner_is_the_smaller_of_threat_and_history(chain):
    _, full = chain
    n = full["negotiation"]
    w = n["deals"][n["winner"]]
    b = w["ask_basis"]
    assert n["winner"] == "C" and b["threat_from"] == "B"
    assert w["suggested_ask_inr"] == pytest.approx(min(b["threat_inr"], b["history_inr"], b["realistic_room_inr"]))
    assert w["suggested_ask_inr"] < b["history_inr"]                    # competition, not habit, sets it here
