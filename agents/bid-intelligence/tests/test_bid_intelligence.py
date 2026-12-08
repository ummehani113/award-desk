"""
Tests for the bid intelligence agent. Run:  python -m pytest -q

(1) parsing and maths are right, (2) every edge case has a defined exit,
(3) the output fits the negotiation agent exactly.
"""

import csv
import json
import os
import shutil

import pytest
from reportlab.pdfgen import canvas

from award_common import CitationLog, Evidence, fmt_indian, parse_inr, verify_citation
from bid_intelligence_agent.agent import BidIntelligenceAgent, update_agent_inputs, NEGOTIATION_GAP_KEYS
from bid_intelligence_agent.collusion import is_odd
from bid_intelligence_agent.extract import find_columns, map_to_boq, norm_unit
from bid_intelligence_agent.loaders import load_pack
from bid_intelligence_agent.terms import classify, split_clauses

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
SWAPPED = os.path.join(ROOT, "eval", "scenario_swapped", "data")
CLEAN = os.path.join(ROOT, "eval", "scenario_clean", "data")
NEGOTIATION_KEYS = {"quoted_total_inr", "line_items", "scope_gaps", "collusion_group", "collusion_note",
                    "prequal_passed"}
HER_TOTALS = {"A": 486496000.0, "B": 492416000.0, "C": 500496000.0, "D": 498366680.0}


@pytest.fixture(scope="module")
def main():
    return BidIntelligenceAgent(DATA).run()


@pytest.fixture(scope="module")
def swapped():
    return BidIntelligenceAgent(SWAPPED).run()


@pytest.fixture(scope="module")
def clean():
    return BidIntelligenceAgent(CLEAN).run()


@pytest.fixture(scope="module")
def pack():
    return load_pack(DATA)


# --------------------------------------------------------------- shared pieces
@pytest.mark.parametrize("text,value", [("54,520.00", 54520.0), ("1,23,45,678.50", 12345678.5),
                                        ("Rs 4,185,000", 4185000.0), ("Rs 4.5 lakh", 450000.0),
                                        ("2.1 crore", 21000000.0), ("₹ 9,49,00,000/-", 94900000.0),
                                        ("abc", None), ("12,3456", None)])
def test_parse_inr(text, value):
    assert parse_inr(text) == value


def test_fmt_indian():
    assert fmt_indian(486496000) == "48,64,96,000.00"


def test_verify_citation_rejects_made_up_quotes():
    docs = {"x.pdf": ["page one text", "Offer valid for 15 days."]}
    assert verify_citation(Evidence("x.pdf", 2, "offer  valid for 15\ndays"), docs)
    assert not verify_citation(Evidence("x.pdf", 2, "valid for 90 days"), docs)
    assert not verify_citation(Evidence("x.pdf", 9, "Offer"), docs)
    log = CitationLog()
    log.check(Evidence("x.pdf", 1, "nope"), docs)
    assert log.summary()["citations_rejected"] == 1


# --------------------------------------------------------------- step 1
def test_header_variants():
    for h in (["S.No", "BOQ Ref", "Description", "Unit", "Qty", "Rate (Rs)", "Amount (Rs)"],
              ["Item description", "Qty", "UOM", "Unit Rate INR", "Total INR"],
              ["Sl.", "Description of item", "Quantity", "Unit", "Rate", "Amount"]):
        assert {"desc", "qty", "rate", "amount"} <= set(find_columns(h))
    assert find_columns(["Company", "Address"]) is None


def test_units():
    assert norm_unit("MT") == "tonne" and norm_unit("Rmt") == "m" and norm_unit("Nos") == "unit"


def test_boq_matching(pack):
    assert map_to_boq("TMT steel bars Fe500, 16 mm and 25 mm", "MT", "", pack.boq)[0] == "I01"
    assert map_to_boq("Galvanised cabel trays", "Rmt", "", pack.boq)[0] == "I09"
    assert map_to_boq("Office furniture", "Nos", "", pack.boq)[0] is None
    assert map_to_boq("Office furniture", "Nos", "I05", pack.boq)[0] is None   # ref and text disagree


def test_totals_match_negotiation_data(main):
    for b, total in HER_TOTALS.items():
        assert main["bidders"][b]["quoted_total_inr"] == pytest.approx(total)
    assert main["citations"]["citations_rejected"] == 0


def test_missing_items_and_arithmetic(main, swapped):
    assert main["bidders"]["A"]["missing_items"] == ["I10"] and main["bidders"]["D"]["missing_items"] == ["I10"]
    c = {l["item_id"]: l for l in main["bidders"]["C"]["line_items"]}
    assert "arithmetic_error" in c["I08"] and c["I08"]["amount_computed_inr"] == 67_200_000
    b = {l["item_id"]: l for l in swapped["bidders"]["B"]["line_items"]}
    assert b["I08"]["qty"] == pytest.approx(25) and "unit_conversion" in b["I08"]


# --------------------------------------------------------------- step 2
@pytest.mark.parametrize("clause,label", [
    ("GST extra as applicable.", "gst_extra"), ("Quoted rates include GST.", "gst_inclusive"),
    ("Prices ex-works; freight to buyer's account.", "ex_works"),
    ("Freight and transit insurance extra.", "ex_works"),
    ("Rates include transportation up to site.", "delivered_to_site"),
    ("This quotation is valid for 30 days.", "validity"),
    ("Rates for steel items are subject to escalation linked to the market index.", "escalation"),
    ("LT XLPE copper power cable - by others.", "exclusion"),
    ("Payment against delivery, 30 days credit.", "payment")])
def test_clause_labels(clause, label):
    assert classify(clause)[0] == label


def test_footnote_and_validity(main):
    b = main["bidders"]["B"]["commercial_terms"]
    assert b["freight_basis"] == "ex-works"
    fn = next(c for c in main["bidders"]["B"]["clauses"] if c["label"] == "ex_works")
    assert fn["where"].startswith("note on page 7")
    assert main["bidders"]["D"]["commercial_terms"]["validity_days"] == 15


def test_self_contradiction_is_flagged(swapped):
    assert any("freight both" in c for c in swapped["bidders"]["A"]["commercial_terms"]["conflicts"])
    assert any("firm" in c for c in swapped["bidders"]["D"]["commercial_terms"]["conflicts"])


def test_leveling(main):
    a = main["bidders"]["A"]
    gap = next(g for g in a["commercial_scope_gaps"] if g["item_id"] == "I10")
    assert gap["cost_to_close_inr"] == pytest.approx(11400 * 400)        # median of B and C
    b = main["bidders"]["B"]
    assert b["leveled_total_inr"]["expected"] == pytest.approx(b["quoted_total_inr"] * 1.015)
    for r in main["bidders"].values():
        lv = r["leveled_total_inr"]
        assert lv["low"] <= lv["expected"] <= lv["high"]


# --------------------------------------------------------------- steps 3, 4
def test_abnormally_low_line(swapped):
    flags = [f for row in swapped["bidders"]["B"]["price_check"] if row["item_id"] == "I07" for f in row["flags"]]
    assert any("abnormally low" in f for f in flags)


def test_collusion(main, swapped, clean):
    assert main["collusion_screen"]["groups"] == [["A", "D"]]
    assert swapped["collusion_screen"]["groups"] == [["B", "C"]]
    assert clean["collusion_screen"]["groups"] == []
    bc = main["collusion_screen"]["pairs"].get("B-C")
    assert bc is None or not bc["flagged"]                               # bid evidence alone is not enough


def test_round_numbers_are_not_odd():
    assert is_odd(1387.5) and is_odd(3563640.5) and not is_odd(4230000.0) and not is_odd(361.0)


def test_prequal(swapped):
    assert swapped["bidders"]["D"]["prequal_passed"] is False
    assert all(r["prequal_passed"] for b, r in swapped["bidders"].items() if b != "D")


# --------------------------------------------------------------- contract
def test_negotiation_contract(main):
    for row in main["negotiation_inputs"]:
        assert NEGOTIATION_KEYS <= set(row)
        for g in row["scope_gaps"]:
            assert set(g) <= set(NEGOTIATION_GAP_KEYS)


def test_merge_keeps_technical_gaps(main, tmp_path):
    src = tmp_path / "in.json"
    json.dump({"bidders": [{"bidder_id": "A", "quoted_total_inr": 1, "scope_gaps": [
        {"item_id": "I01", "description": "Quoted Fe500 instead of Fe500D", "cost_to_close_inr": 1,
         "source": "Spec-compliance agent (stub)", "confidence": "high"},
        {"item_id": "I10", "description": "Fire-rated cable sealing not quoted", "cost_to_close_inr": 2,
         "source": "stub", "confidence": "medium"}]}]}, open(src, "w"))
    out = update_agent_inputs(str(src), str(tmp_path / "out.json"), main)
    items = [g["item_id"] for g in out["bidders"][0]["scope_gaps"]]
    assert sorted(items) == ["I01", "I10"]                                # I10 replaced, I01 kept, no duplicate
    assert out["bidders"][0]["quoted_total_inr"] == pytest.approx(HER_TOTALS["A"])


# --------------------------------------------------------------- edge cases
def _copy(tmp_path):
    d = tmp_path / "data"
    shutil.copytree(DATA, d)
    return str(d)


def test_scanned_pdf_goes_to_human(tmp_path):
    d = _copy(tmp_path)
    c = canvas.Canvas(os.path.join(d, "bids", "Bid_E.pdf"))
    c.rect(50, 50, 200, 200)
    c.save()
    r = BidIntelligenceAgent(d).run()
    e = r["bidders"]["E"]
    assert any("No text layer" in i for i in e["issues"]) and e["needs_human_review"]
    assert "E" not in r["ranking_by_expected_leveled_total"]
    assert all(x["bidder_id"] != "E" for x in r["negotiation_inputs"])     # never handed over as a Rs 0 bid


def test_supplier_missing_from_registry(tmp_path):
    d = _copy(tmp_path)
    path = os.path.join(d, "supplier_registry.csv")
    rows = list(csv.DictReader(open(path, encoding="utf-8")))
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(r for r in rows if r["supplier_id"] != "C")
    r = BidIntelligenceAgent(d).run()
    assert r["bidders"]["C"]["prequal_passed"] is None and r["bidders"]["C"]["confidence"] == "low"


def test_clause_splitting_handles_wrapped_lines():
    text = "1. Rates are ex-works Pune. Transportation, loading and\nunloading shall be charged extra at actuals."
    parts = split_clauses(text)
    assert any("unloading shall be charged extra" in p for p in parts)


def test_conditional_clauses_go_to_a_human():
    from bid_intelligence_agent.terms import summarise_terms
    clauses = [{"label": "subject_to", "text": "Delivery subject to approval of drawings.", "page": 3}]
    assert summarise_terms(clauses, {"requirements": {}})["unclassified"]


def test_validity_from_a_date():
    from bid_intelligence_agent.terms import validity_days
    assert validity_days("The offer is valid till 31.12.2026.", "2026-11-30") == 31
