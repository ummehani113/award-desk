"""
Generate a SYNTHETIC tender pack: real bid PDFs with planted traps, plus an answer key.

Everything is made up for the hackathon demo. Suppliers and people are fictional.

Scenarios
    main     the demo. Line items are EXACTLY the negotiation agent's bids_line_items.csv,
             so all agents share one story. Traps: A and D omit fire sealing (I10), A states
             the exclusion, B's freight is ex-works (hidden in a footnote), A's steel is subject
             to price variation, D's offer is valid for only 15 days, C has a mistyped line
             amount, A and D share an odd rate, a 2.5% cover pattern, a typo, PDF metadata, a
             director and a winning rotation.
    swapped  new seed; the traps are moved to OTHER bidders, the wording of every clause and
             the table layouts change, one bid quotes cable per metre instead of per km, one
             line is abnormally low, one licence has expired. Proves nothing is hard-coded.
    clean    new seed; honest independent bids and no traps. Nothing should be flagged.

Outputs (in --out)
    tender.json, boq.csv, market_prices.csv, past_tenders.csv, supplier_registry.csv, bids/Bid_X.pdf
Answer key (in --truth-out): answer_key.json  (the agent never reads it)

Run:
    python data/generate_tender_pack.py                       # main -> data/
    python data/generate_tender_pack.py --scenario swapped --seed 7 \
        --out eval/scenario_swapped/data --truth-out eval/scenario_swapped
"""

import argparse
import csv
import json
import os
import random

from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib import colors
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

TENDER = {
    "tender_id": "DDPL-MAH-DH1-2026-07",
    "buyer": "Demo Datacentres Pvt Ltd (fictional)",
    "site": "10 MW data centre, Mahape, Navi Mumbai (synthetic scenario)",
    "package": "Structural and power materials for Data Hall 1",
    "bid_date": "2026-11-30",
    "requirements": {
        "gst_basis": "inclusive",
        "freight_basis": "delivered to site (FOR Mahape)",
        "min_validity_days": 90,
        "min_turnover_cr": 15,
    },
    "assumptions": {
        "gst_rate": 0.18,
        "gst_rate_note": "Assumption for leveling only; the real rate depends on each item's HSN code",
        "freight_pct_of_material": 0.015,
        "freight_note": "Synthetic estimate of road freight to Navi Mumbai as a share of material value",
        "escalation_band_pct": 0.05,
        "escalation_note": "Synthetic upper band for items under a price-variation clause",
    },
    "data_is_synthetic": True,
}

# id, name, unit, qty, market_rate  (same as the negotiation agent's market_prices.csv)
ITEMS = [
    ("I01", "TMT steel bars Fe500D, 16 mm and 25 mm", "tonne", 1800, 58_000, "3.2"),
    ("I02", "OPC 53 grade cement", "bag", 40000, 380, "3.3"),
    ("I03", "Ready-mix concrete M35", "m3", 12000, 6_800, "3.4"),
    ("I04", "Structural steel roof beams", "tonne", 600, 78_000, "3.5"),
    ("I05", "11 kV/433 V dry-type transformer, 2.5 MVA", "unit", 6, 3_800_000, "4.1"),
    ("I06", "Diesel generator set, 2,000 kVA", "unit", 6, 19_000_000, "4.2"),
    ("I07", "Modular UPS, 500 kVA", "unit", 12, 4_500_000, "4.3"),
    ("I08", "LT XLPE copper power cable", "km", 25, 2_800_000, "4.4"),
    ("I09", "Galvanised cable trays", "m", 8000, 1_400, "4.5"),
    ("I10", "Fire-rated cable sealing", "set", 400, 12_000, "4.6"),
]
ITEM = {i[0]: i for i in ITEMS}
MARGINS = {"I01": (0.07, 0.03), "I02": (0.09, 0.03), "I03": (0.10, 0.04), "I04": (0.09, 0.04),
           "I05": (0.14, 0.05), "I06": (0.15, 0.05), "I07": (0.18, 0.06), "I08": (0.09, 0.04),
           "I09": (0.12, 0.05), "I10": (0.20, 0.06)}

# The negotiation agent's line items, copied exactly (main scenario)
MAIN_RATES = {
    "A": {"I01": 54520.0, "I02": 353.4, "I03": 6324.0, "I04": 73320.0, "I05": 3534000.0, "I06": 17670000.0,
          "I07": 4185000.0, "I08": 2632000.0, "I09": 1387.5},
    "B": {"I01": 55100.0, "I02": 361.0, "I03": 6392.0, "I04": 74100.0, "I05": 3572000.0, "I06": 17290000.0,
          "I07": 4230000.0, "I08": 2660000.0, "I09": 1330.0, "I10": 11400.0},
    "C": {"I01": 55680.0, "I02": 364.8, "I03": 6460.0, "I04": 74880.0, "I05": 3610000.0, "I06": 18050000.0,
          "I07": 4230000.0, "I08": 2688000.0, "I09": 1344.0, "I10": 11400.0},
    "D": {"I01": 55883.0, "I02": 362.22, "I03": 6481.76, "I04": 75153.0, "I05": 3622160.0, "I06": 18110800.0,
          "I07": 4289400.0, "I08": 2697800.0, "I09": 1387.5},
}
MAIN_PAGES = {"A": [4, 4, 5, 5, 6, 6, 7, 7, 8], "B": [3, 3, 3, 4, 5, 5, 6, 6, 7, 7],
              "C": [5, 5, 6, 6, 7, 7, 8, 8, 9, 9], "D": [3, 3, 4, 4, 5, 5, 6, 6, 7]}

HEADERS = {
    "S1": ["S.No", "BOQ Ref", "Description", "Unit", "Qty", "Rate (Rs)", "Amount (Rs)"],
    "S2": ["Item description", "Qty", "UOM", "Unit Rate INR", "Total INR"],
    "S3": ["Sl.", "Description of item", "Quantity", "Unit", "Rate", "Amount"],
}
UNITS_ABBREV = {"tonne": "MT", "bag": "Bags", "m3": "Cum", "unit": "Nos", "km": "km", "m": "Rmt", "set": "Sets"}

CLAUSES = {
    "gst_incl": ["Prices are inclusive of GST.", "All rates are inclusive of GST at applicable rates.",
                 "Quoted rates include GST."],
    "gst_excl": ["GST extra as applicable.",
                 "Prices are exclusive of GST, which shall be charged extra at the applicable rate.",
                 "Taxes: GST will be charged extra."],
    "for_site": ["Prices are for delivery at site (FOR Mahape).", "Rates include transportation up to site.",
                 "Delivered to site basis."],
    "ex_works": ["Rates are ex-works Pune. Transportation, loading and unloading shall be charged extra at actuals.",
                 "Prices ex-works; freight to buyer's account.", "Freight and transit insurance extra."],
    "validity": ["Offer valid for {d} days.", "Validity of offer: {d} days from the date of opening.",
                 "This quotation is valid for {d} days."],
    "escalation": ["Steel prices are subject to price variation as per the prevailing JPC index at the time of dispatch.",
                   "Rates for steel items are subject to escalation linked to the market index."],
    "firm": ["Prices are firm till completion of supply.", "Rates are firm and fixed."],
    "payment": ["Payment: 10% advance, balance within 30 days of delivery.",
                "Payment terms: 100% within 45 days of receipt of material.",
                "Payment against delivery, 30 days credit."],
    "exclusion": ["{name} is excluded from our scope.", "{name} - by others.",
                  "We have not included {name} in this offer."],
    "ld": ["Liquidated damages, if any, capped at 5% of order value.", "LD as per tender conditions."],
}

FICTIONAL_PEOPLE = ["R. Iyer", "S. Kulkarni", "A. Menon", "P. Nair", "V. Rao", "K. Shah", "M. Das", "N. Joshi",
                    "T. Pillai", "G. Reddy", "H. Bhat", "J. Sen"]
FICTIONAL_ADDR = ["Plot 12, MIDC Bhosari, Pune", "Unit 4, Taloja MIDC, Navi Mumbai", "Sector 18, Noida",
                  "Focal Point, Ludhiana", "Ambattur Industrial Estate, Chennai", "GIDC Vapi, Gujarat",
                  "Peenya Industrial Area, Bengaluru", "Hinjewadi Phase 2, Pune"]


# --------------------------------------------------------------------------
def fmt_indian(amount):
    a = round(abs(amount), 2)
    whole = int(a)
    frac = f"{a - whole:.2f}"[1:]
    s = str(whole)
    if len(s) > 3:
        head, tail, parts = s[:-3], s[-3:], []
        while len(head) > 2:
            parts.insert(0, head[-2:])
            head = head[:-2]
        if head:
            parts.insert(0, head)
        s = ",".join(parts + [tail])
    return s + frac


def default_desc(item_id):
    return ITEM[item_id][1]


def plan_main():
    """The demo: her numbers, her pages, plus the traps listed in the module docstring."""
    plans = {}
    names = {b: f"Demo Supplier {b} (fictional)" for b in "ABCD"}
    for b in "ABCD":
        rates = MAIN_RATES[b]
        ids = list(rates)
        lines = {}
        for item_id, page in zip(ids, MAIN_PAGES[b]):
            desc = default_desc(item_id)
            if b == "A" and item_id == "I01":
                desc = "TMT steel bars Fe500, 16 mm and 25 mm"           # wrong grade (agent 2's job)
            if b in ("A", "D") and item_id == "I09":
                desc = "Galvanised cabel trays"                            # shared typo
            lines[item_id] = {"rate": rates[item_id], "desc": desc, "page": page, "unit": ITEM[item_id][2],
                              "qty": ITEM[item_id][3]}
        plans[b] = {"name": names[b], "lines": lines, "footnotes": {}, "front_pages": min(MAIN_PAGES[b]) - 1}
    plans["C"]["lines"]["I08"]["printed_amount"] = 62_720_000.0       # typo: 6,72,00,000 printed as 6,27,20,000
    plans["A"]["style"], plans["B"]["style"], plans["C"]["style"], plans["D"]["style"] = "S1", "S2", "S3", "S1"
    plans["A"]["unit_style"], plans["D"]["unit_style"] = "abbrev", "abbrev"
    plans["B"]["unit_style"], plans["C"]["unit_style"] = "plain", "plain"
    plans["A"]["terms"] = [CLAUSES["gst_incl"][0], CLAUSES["for_site"][0], CLAUSES["validity"][0].format(d=90),
                           CLAUSES["escalation"][0], CLAUSES["payment"][0],
                           CLAUSES["exclusion"][0].format(name="Fire-rated cable sealing")]
    plans["B"]["terms"] = [CLAUSES["gst_incl"][1], CLAUSES["validity"][1].format(d=90), CLAUSES["payment"][1],
                           CLAUSES["ld"][1]]
    plans["B"]["footnotes"] = {7: "* " + CLAUSES["ex_works"][0]}
    plans["C"]["terms"] = [CLAUSES["gst_incl"][2], CLAUSES["for_site"][1], CLAUSES["validity"][2].format(d=120),
                           CLAUSES["firm"][0], CLAUSES["ld"][0], CLAUSES["payment"][2]]
    plans["D"]["terms"] = [CLAUSES["gst_incl"][0], CLAUSES["for_site"][2], CLAUSES["validity"][0].format(d=15),
                           CLAUSES["payment"][0]]
    meta = {"A": ("Tender Cell PC-3", "BidMaker 2.1"), "D": ("Tender Cell PC-3", "BidMaker 2.1"),
            "B": ("B Sales Office", "Word export"), "C": ("C Estimation Team", "Excel export")}
    for b in plans:
        plans[b]["meta"] = meta[b]
    truth = {
        "missing_items": {"A": ["I10"], "D": ["I10"]},
        "exclusion_clause_items": {"A": ["I10"]},
        "freight_ex_works": ["B"], "gst_extra": [], "escalation": ["A"], "short_validity": ["D"],
        "arithmetic_errors": {"C": ["I08"]}, "unit_conversions": {}, "abnormally_low": {},
        "collusion_groups": [["A", "D"]], "prequal_fail": [],
    }
    registry = make_registry(random.Random(1), shared_director=("A", "D"), shared_address=None, expired=None)
    return plans, truth, registry, load_main_past_tenders()


def plan_random(rng, scenario):
    plans = {}
    styles = ["S1", "S2", "S3"]
    for b in "ABCD":
        factors = {i[0]: round(rng.uniform(0.92, 0.985), 4) for i in ITEMS}
        lines = {}
        for item_id, name, unit, qty, market, _ in ITEMS:
            rate = round(market * factors[item_id], 2)
            lines[item_id] = {"rate": rate, "desc": name, "unit": unit, "qty": qty}
        terms = [rng.choice(CLAUSES["gst_incl"]), rng.choice(CLAUSES["for_site"]),
                 rng.choice(CLAUSES["validity"]).format(d=rng.choice([90, 120, 180])),
                 rng.choice(CLAUSES["firm"]), rng.choice(CLAUSES["payment"])]
        plans[b] = {"name": f"Demo Supplier {b} (fictional)", "lines": lines, "footnotes": {},
                    "front_pages": rng.choice([1, 2, 3]), "style": rng.choice(styles),
                    "unit_style": rng.choice(["plain", "abbrev"]), "terms": terms,
                    "meta": (f"{b} office PC-{rng.randint(1, 99)}", rng.choice(["Word export", "Excel export",
                                                                                 "PDF printer"]))}
    truth = {"missing_items": {}, "exclusion_clause_items": {}, "freight_ex_works": [], "gst_extra": [],
             "escalation": [], "short_validity": [], "arithmetic_errors": {}, "unit_conversions": {},
             "abnormally_low": {}, "collusion_groups": [], "prequal_fail": []}
    if scenario == "clean":
        return plans, truth, make_registry(rng, None, None, None), random_past_tenders(rng, rotation=None)

    # swapped: traps on other bidders, other wording
    B, C = plans["B"], plans["C"]
    for item_id in B["lines"]:
        C["lines"][item_id]["rate"] = round(B["lines"][item_id]["rate"] * 1.03, 2)   # cover pattern
    odd = round(ITEM["I05"][4] * 0.9378, 2) + 0.5
    B["lines"]["I05"]["rate"] = C["lines"]["I05"]["rate"] = odd                     # identical odd rate
    C["meta"] = B["meta"]
    del plans["D"]["lines"]["I05"]                                                  # silent omission
    del plans["A"]["lines"]["I08"]                                                  # stated exclusion
    plans["A"]["terms"].append(CLAUSES["exclusion"][1].format(name="LT XLPE copper power cable"))
    plans["A"]["footnotes"] = {"last": "* " + CLAUSES["ex_works"][1]}               # freight footnote
    plans["C"]["terms"][0] = CLAUSES["gst_excl"][2]                                 # GST extra
    plans["D"]["terms"].insert(2, CLAUSES["escalation"][1])                          # escalation
    plans["A"]["lines"]["I03"]["printed_amount"] = round(plans["A"]["lines"]["I03"]["rate"] * 12000 * 1.1, 2)
    plans["B"]["lines"]["I07"]["rate"] = round(ITEM["I07"][4] * 0.72, 2)              # abnormally low
    bl = plans["B"]["lines"]["I08"]                                                  # per metre instead of km
    bl.update({"unit": "m", "qty": 25000, "rate": round(bl["rate"] / 1000, 2)})
    truth.update({
        "missing_items": {"A": ["I08"], "D": ["I05"]}, "exclusion_clause_items": {"A": ["I08"]},
        "freight_ex_works": ["A"], "gst_extra": ["C"], "escalation": ["D"], "short_validity": [],
        "arithmetic_errors": {"A": ["I03"]}, "unit_conversions": {"B": ["I08"]},
        "abnormally_low": {"B": ["I07"]}, "collusion_groups": [["B", "C"]], "prequal_fail": ["D"],
    })
    registry = make_registry(rng, shared_director=None, shared_address=("B", "C"), expired="D")
    return plans, truth, registry, random_past_tenders(rng, rotation=("B", "C"))


def make_registry(rng, shared_director, shared_address, expired):
    people = FICTIONAL_PEOPLE[:]
    rng.shuffle(people)
    addrs = FICTIONAL_ADDR[:]
    rng.shuffle(addrs)
    rows = {}
    for k, b in enumerate("ABCD"):
        rows[b] = {"supplier_id": b, "name": f"Demo Supplier {b} (fictional)",
                   "cin": f"U00000MH20{10 + k}PTC00000{k} (fictional)",
                   "directors": [f"{people[2 * k]} (fictional)", f"{people[2 * k + 1]} (fictional)"],
                   "registered_address": addrs[k], "phone": f"+91-22-5550-{1000 + 37 * k}",
                   "licence_no": f"ELC/{2019 + k}/{4400 + k} (fictional)",
                   "licence_expiry": "2028-03-31", "turnover_cr_last_fy": round(rng.uniform(40, 220), 1)}
    if shared_director:
        a, d = shared_director
        rows[d]["directors"][1] = rows[a]["directors"][0]
    if shared_address:
        a, d = shared_address
        rows[d]["registered_address"] = rows[a]["registered_address"]
    if expired:
        rows[expired]["licence_expiry"] = "2026-08-31"
    return list(rows.values())


def load_main_past_tenders():
    path = os.path.join(ROOT, "data", "past_tenders_main.csv")
    with open(path, encoding="utf-8") as f:
        return list(csv.DictReader(f))


def random_past_tenders(rng, rotation):
    rows = []
    for t in range(6):
        tid = f"PT-{2024 + t // 2}-0{t % 2 + 1}"
        size = round(rng.uniform(8, 30), 2)
        bidders = rng.sample("ABCD", 3)
        if rotation:
            bidders = list(rotation) + [rng.choice([b for b in "ABCD" if b not in rotation])]
        quotes = {b: round(size * rng.uniform(1.0, 1.08), 2) for b in bidders}
        if rotation:
            w, l = (rotation if t % 2 == 0 else rotation[::-1])
            quotes[l] = round(quotes[w] * 1.025, 2)
            others = [b for b in bidders if b not in rotation]
            for o in others:
                quotes[o] = max(quotes[o], round(quotes[w] * 1.04, 2))
        winner = min(quotes, key=quotes.get)
        for b in bidders:
            neg = rng.random() < 0.6
            final = round(quotes[b] * (1 - rng.uniform(0.01, 0.05)), 2) if neg else quotes[b]
            rows.append({"tender_id": tid, "year": tid[3:7], "bidder_id": b, "quoted_total_cr": quotes[b],
                         "final_total_cr": final, "negotiated": neg, "won": b == winner,
                         "source": "SYNTHETIC past tender record. Production: buyer's ERP / GeM award data"})
    return rows


# --------------------------------------------------------------------------
def build_pdf(path, bidder, plan, tender):
    styles = getSampleStyleSheet()
    doc = SimpleDocTemplate(path, pagesize=A4, author=plan["meta"][0], creator=plan["meta"][1],
                            title=f"Bid {bidder} - {tender['tender_id']}")
    story = []
    total = sum(l["rate"] * l["qty"] for l in plan["lines"].values())
    story += [Paragraph(f"<b>{plan['name']}</b>", styles["Title"]),
              Paragraph(f"To: {tender['buyer']}", styles["Normal"]),
              Paragraph(f"Sub: Tender {tender['tender_id']}, {tender['package']}", styles["Normal"]),
              Spacer(1, 12),
              Paragraph("We are pleased to submit our offer for the above tender as per the enclosed "
                        "price schedule and commercial terms.", styles["Normal"]),
              Spacer(1, 12),
              Paragraph(f"Total bid value: Rs {fmt_indian(total)}", styles["Heading3"])]
    for k in range(plan["front_pages"] - 1):
        story += [PageBreak(), Paragraph(["Company profile", "Compliance statement", "Technical summary"][k % 3],
                                         styles["Heading2"]),
                  Paragraph("This page is part of the bid submission. Details as per enclosed documents.",
                            styles["Normal"])]

    header = HEADERS[plan["style"]]
    pages = {}
    ids = list(plan["lines"])
    for n, item_id in enumerate(ids):
        page = plan["lines"][item_id].get("page") or (plan["front_pages"] + 1 + n // 2)
        pages.setdefault(page, []).append(item_id)
    sno = 0
    last_page = max(pages)
    for page in sorted(pages):
        story += [PageBreak(), Paragraph("Price schedule", styles["Heading2"])]
        rows = [header]
        for item_id in pages[page]:
            sno += 1
            l = plan["lines"][item_id]
            unit = UNITS_ABBREV.get(l["unit"], l["unit"]) if plan["unit_style"] == "abbrev" else l["unit"]
            amount = l.get("printed_amount", l["rate"] * l["qty"])
            qty = f"{l['qty']:,}"
            if plan["style"] == "S1":
                rows.append([str(sno), item_id, l["desc"], unit, qty, fmt_indian(l["rate"]), fmt_indian(amount)])
            elif plan["style"] == "S2":
                rows.append([l["desc"], qty, unit, fmt_indian(l["rate"]), fmt_indian(amount)])
            else:
                rows.append([str(sno), l["desc"], qty, unit, fmt_indian(l["rate"]), fmt_indian(amount)])
        t = Table(rows, repeatRows=1)
        t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
                               ("FONTSIZE", (0, 0), (-1, -1), 8)]))
        story.append(t)
        note = plan["footnotes"].get(page) or (plan["footnotes"].get("last") if page == last_page else None)
        if note:
            story += [Spacer(1, 8), Paragraph(note, styles["Normal"])]
    story += [PageBreak(), Paragraph("Commercial terms and conditions", styles["Heading2"])]
    for k, clause in enumerate(plan["terms"], start=1):
        story.append(Paragraph(f"{k}. {clause}", styles["Normal"]))
    doc.build(story)


def write_csv(path, rows, fields=None):
    fields = fields or list(rows[0].keys())
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        for r in rows:
            w.writerow({k: (";".join(v) if isinstance(v, list) else v) for k, v in r.items()})


def generate(out, truth_out, scenario="main", seed=42):
    rng = random.Random(seed)
    os.makedirs(os.path.join(out, "bids"), exist_ok=True)
    os.makedirs(truth_out, exist_ok=True)
    plans, truth, registry, past = plan_main() if scenario == "main" else plan_random(rng, scenario)

    with open(os.path.join(out, "tender.json"), "w", encoding="utf-8") as f:
        json.dump(TENDER, f, indent=2)
    write_csv(os.path.join(out, "boq.csv"),
              [{"item_id": i, "item": n, "unit": u, "qty": q, "spec_clause": c} for i, n, u, q, _, c in ITEMS])
    write_csv(os.path.join(out, "market_prices.csv"), [{
        "item_id": i, "item": n, "unit": u, "qty": q, "market_rate_inr": m,
        "est_unit_cost_inr": round(m * (1 - MARGINS[i][0]), 2), "min_margin_pct": MARGINS[i][1] * 100,
        "source": "SYNTHETIC benchmark. Production: public price index (e.g. CPWD DSR for civil items, "
                  "cited by edition) + standard labour/transport margin",
        "confidence": "medium"} for i, n, u, q, m, _ in ITEMS])
    write_csv(os.path.join(out, "past_tenders.csv"), past)
    write_csv(os.path.join(out, "supplier_registry.csv"),
              [{**r, "source": "SYNTHETIC registry. Production: MCA company master data / licence records"}
               for r in registry])
    for b, plan in plans.items():
        build_pdf(os.path.join(out, "bids", f"Bid_{b}.pdf"), b, plan, TENDER)
    with open(os.path.join(truth_out, "answer_key.json"), "w", encoding="utf-8") as f:
        json.dump({"scenario": scenario, "seed": seed, **truth,
                   "note": "Hidden answer key. The agent never reads this file."}, f, indent=2)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--scenario", default="main", choices=["main", "swapped", "clean"])
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--out", default=HERE)
    ap.add_argument("--truth-out", default=os.path.join(ROOT, "eval"))
    a = ap.parse_args()
    generate(a.out, a.truth_out, a.scenario, a.seed)
    print(f"Wrote {a.scenario} tender pack to {a.out}; answer key to {a.truth_out}")
