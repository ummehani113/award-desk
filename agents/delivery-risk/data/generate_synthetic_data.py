"""
Generate the SYNTHETIC data for the delivery risk agent.

Everything here is made up for the hackathon demo. Suppliers are fictional
("Demo Supplier A" ...). Cities are real places used only for geography.
Risk probabilities and delays are plausible round numbers, NOT measured facts.

Each supplier gets a hidden "story" (its true behaviour). The agent never reads
the story: it only sees the CSV files below and has to discover it.

    reliable          on time ~93% of the time, small slips
    q1_steel_queue    steel orders slip badly in Jan-Mar (year-end mill queue)
    imported_engine   generator engine is imported: sea -> JNPT port -> customs
    north_route       trays / cable / sealing ship from Ludhiana (winter fog)

Outputs (in --out, default: this folder)
    tender.json             tender facts (PO date, project start, delay cost)
    items.csv               the 10 package items (same ids as the negotiation agent)
    bid_lead_times.csv      quoted delivery lead time per bidder and item, with page cite
    delivery_history.csv    past orders with messy remarks
    routes.csv              stages of each bidder's route per item
    risk_factors.csv        outside delay factors by stage, tag and month
    lead_time_norms.csv     normal lead times per category (p10 / p50 / p90 weeks)
    schedule.csv            activities, durations, predecessors, materials
    levers.csv              actions the agent can test (cost is an estimate)
Hidden answer key (in --truth-out, default: ../eval/)
    hidden_truth.json       the stories and true parameters (agent never reads this)

In production these come from: the buyer's ERP / goods-received records
(history), the bids (lead times, via the bid agent), the project schedule (P6 /
MS Project export), routing tools such as OpenStreetMap (routes) and public
weather / port data (risk factors).

Run:
    python data/generate_synthetic_data.py                          # main demo
    python data/generate_synthetic_data.py --scenario swapped --seed 7 \
        --out eval/scenario_swapped/data --truth-out eval/scenario_swapped
"""

import argparse
import csv
import datetime as dt
import json
import math
import os

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))

TENDER = {
    "tender_id": "DDPL-MAH-DH1-2026-07",
    "buyer": "Demo Datacentres Pvt Ltd (fictional)",
    "site": "10 MW data centre, Mahape, Navi Mumbai (synthetic scenario)",
    "package": "Structural and power materials for Data Hall 1",
    "po_date": "2026-12-14",
    "project_start": "2027-01-04",
    "site_handling_days": 3,
    "materials_deadline": "2027-03-31",
    "delay_cost_per_day_inr": 1_500_000,
    "delay_cost_source": "Synthetic: hall pre-leased from 1 Jul 2027; lost rent per day of slip",
    "data_is_synthetic": True,
}

# id, name, category, group   (same item ids as the negotiation agent)
ITEMS = [
    ("I01", "TMT steel bars Fe500D, 16 mm and 25 mm", "rebar", "steel"),
    ("I02", "OPC 53 grade cement", "cement", "civil"),
    ("I03", "Ready-mix concrete M35", "rmc", "civil"),
    ("I04", "Structural steel roof beams", "structural_steel", "steel"),
    ("I05", "11 kV/433 V dry-type transformer, 2.5 MVA", "transformer", "electrical"),
    ("I06", "Diesel generator set, 2,000 kVA", "dg_set", "electrical"),
    ("I07", "Modular UPS, 500 kVA", "ups", "electrical"),
    ("I08", "LT XLPE copper power cable", "cable", "electrical"),
    ("I09", "Galvanised cable trays", "cable_tray", "steel"),
    ("I10", "Fire-rated cable sealing", "fire_sealing", "electrical"),
]
CATEGORY_OF = {i[0]: i[2] for i in ITEMS}
GROUP_OF_CATEGORY = {i[2]: i[3] for i in ITEMS}

# category: p10, p50, p90 lead time in weeks (synthetic norms)
NORMS = {
    "rebar": (2, 3, 5), "cement": (1, 2, 3), "rmc": (1, 1.5, 2),
    "structural_steel": (8, 10, 14), "transformer": (12, 16, 22), "dg_set": (18, 22, 28),
    "ups": (10, 14, 18), "cable": (6, 10, 14), "cable_tray": (4, 6, 9), "fire_sealing": (4, 6, 8),
}

# Quoted delivered lead time (weeks) per item, with per-story overrides
DEFAULT_QUOTE = {"I01": 3, "I02": 2, "I03": 2, "I04": 10, "I05": 16, "I06": 20,
                 "I07": 14, "I08": 10, "I09": 5, "I10": 6}
QUOTE_OVERRIDES = {
    "reliable": {"I06": 18},
    "imported_engine": {"I06": 21, "I07": 8},   # tight generator date, optimistic UPS quote
    "north_route": {"I09": 8},
    "q1_steel_queue": {},
}

# Base road days from a western Indian works to site, per category
WEST_ROAD_DAYS = {"rebar": 1, "cement": 1, "rmc": 1, "structural_steel": 2, "transformer": 2,
                  "dg_set": 2, "ups": 2, "cable": 2, "cable_tray": 2, "fire_sealing": 2}
NORTH_CATEGORIES = {"cable", "cable_tray", "fire_sealing"}

# Outside risk factors (SYNTHETIC values; production: port dwell-time data, IMD warnings)
RISK_FACTORS = [
    # id, name, stage, tag, months, prob, min, typical, max
    ("RF01", "Port congestion at JNPT", "port", "port=JNPT", "1;2;3;4;5", 0.45, 4, 8, 15),
    ("RF02", "Customs clearance hold", "customs", "imported", "all", 0.25, 3, 5, 10),
    ("RF03", "Dense fog on north India roads", "road", "region=north", "12;1;2", 0.60, 1, 3, 7),
    ("RF04", "Dense fog on north India rail", "rail", "region=north", "12;1;2", 0.30, 1, 2, 4),
    ("RF05", "Monsoon disruption, Konkan / west", "road", "region=west", "6;7;8;9", 0.35, 2, 4, 9),
]

SCHEDULE = [
    # id, name, duration, predecessors, materials, milestone
    ("A01", "Site mobilisation", 10, "", "", False),
    ("A02", "Foundations", 30, "A01", "I01;I02;I03", False),
    ("A03", "RCC frame", 45, "A02", "I01;I02;I03", False),
    ("A04", "Roof steel erection", 20, "A03", "I04", False),
    ("A05", "Building enclosure", 25, "A04", "", False),
    ("A06", "Cable tray installation (service trench)", 20, "A02", "I09", False),
    ("A07", "Transformer installation", 10, "A05", "I05", False),
    ("A08", "LT cabling", 12, "A05;A06", "I08", False),
    ("A09", "UPS installation", 12, "A05", "I07", False),
    ("A10", "Generator installation", 15, "A05", "I06", False),
    ("A11", "Fire-rated sealing", 3, "A08", "I10", False),
    ("A12", "Testing and commissioning", 30, "A07;A09;A10;A11", "", False),
    ("A13", "Data hall ready for fit-out", 0, "A12", "", True),
]

LEVERS = [
    # id, name, acts on stage, cost_inr, new leg (stage:base_days:tags), source
    ("L01", "Advance dispatch / place PO earlier", "production", 0, "",
     "Commercial ask; no direct cost assumed (estimate)"),
    ("L02", "Air-freight the imported part", "sea", 4_500_000, "air:4:imported;airport=BOM",
     "SYNTHETIC estimate of air-freight premium for the package"),
    ("L03", "Switch road leg to rail", "road", 150_000, "rail:+1",
     "SYNTHETIC estimate of rail booking and handling"),
]

STORY_TRUTH = {
    "reliable": {"on_time": 0.93, "slip_median": 3},
    "q1_steel_queue": {"on_time": 0.86, "slip_median": 5,
                       "q1_steel_on_time": 0.40, "q1_steel_slip_median": 11},
    "imported_engine": {"on_time": 0.72, "slip_median": 7},
    "north_route": {"on_time": 0.80, "slip_median": 6},
}
SLIP_SIGMA = 0.5

SCENARIOS = {
    "main": {"A": "q1_steel_queue", "B": "imported_engine", "C": "reliable", "D": "north_route"},
    "swapped": {"A": "north_route", "B": "q1_steel_queue", "C": "imported_engine", "D": "reliable"},
}

# History: category mix per story (other categories share the rest)
HISTORY_MIX = {
    "q1_steel_queue": {"rebar": 0.35, "structural_steel": 0.15, "cable_tray": 0.10},
    "imported_engine": {"dg_set": 0.30},
    "north_route": {"cable_tray": 0.20, "cable": 0.20, "fire_sealing": 0.10},
    "reliable": {},
}

SUPPLIER_REMARKS = {
    "q1_steel": ["mill allotment pending, yr end rush", "rolling schedule slipped at mill",
                 "mill allocation queue - despatch delayed", "Mill backlog, material not rolled"],
    "generic": ["vendor production backlog", "raw material shortage at works",
                "FAT slot not available, testing delayed", "manpower issue at vendor works",
                "despatch delayed by vendor"],
    "unknown": ["delayed", "late - followed up", "pending", "delay, see mail"],
}
EXTERNAL_REMARKS = {
    "RF01": ["held at JNPT, berth congestion", "container stuck at Nhava Sheva", "vessel waiting at port"],
    "RF02": ["customs query on BoE", "bill of entry pending clearance", "held in customs for duty assessment"],
    "RF03": ["fog on NH44, truck halted", "low visibility, convoy stopped near Panipat", "dense fog delay"],
    "RF04": ["rake delayed due to fog", "fog - train running late"],
    "RF05": ["heavy rain, ghat road closed", "monsoon flooding on route"],
}
ON_TIME_REMARKS = ["", "", "", "received OK", "GRN done", "ok"]


def d(s):
    return dt.date.fromisoformat(s)


def tri(rng, lo, mode, hi):
    return float(rng.triangular(lo, mode, hi)) if hi > lo else float(lo)


def route_for(story, item_id):
    """Stages for one bidder/item: list of (stage, from, to, base_days, tags)."""
    cat = CATEGORY_OF[item_id]
    if story == "imported_engine" and cat == "dg_set":
        return [("production", "Overseas engine plant (unnamed)", "Overseas port", 0, "origin=overseas"),
                ("sea", "Overseas port", "JNPT (Nhava Sheva)", 18, "imported"),
                ("port", "JNPT (Nhava Sheva)", "JNPT (Nhava Sheva)", 3, "port=JNPT;imported"),
                ("customs", "JNPT (Nhava Sheva)", "JNPT (Nhava Sheva)", 4, "imported"),
                ("road", "JNPT (Nhava Sheva)", "Site, Mahape", 1, "region=west")]
    if story == "north_route" and cat in NORTH_CATEGORIES:
        return [("production", "Supplier works, Ludhiana", "Supplier works, Ludhiana", 0, "region=north"),
                ("road", "Supplier works, Ludhiana", "Site, Mahape", 5, "region=north;region=west")]
    origin = "Local RMC plant, Turbhe" if cat == "rmc" else "Supplier works, Pune / Raigad"
    return [("production", origin, origin, 0, "region=west"),
            ("road", origin, "Site, Mahape", WEST_ROAD_DAYS[cat], "region=west")]


def factor_applies(f, stage, tags, month):
    _, _, f_stage, f_tag, f_months, *_ = f
    if f_stage != stage or f_tag not in tags.split(";"):
        return False
    return f_months == "all" or str(month) in f_months.split(";")


def truth_supplier(story, month, category):
    t = STORY_TRUTH[story]
    if story == "q1_steel_queue" and month in (1, 2, 3) and GROUP_OF_CATEGORY[category] == "steel":
        return t["q1_steel_on_time"], t["q1_steel_slip_median"]
    return t["on_time"], t["slip_median"]


def simulate_history_order(rng, story, order_date, category, item_id):
    lead = int(round(NORMS[category][1] * 7)) + int(rng.integers(-3, 4))
    promised = order_date + dt.timedelta(days=lead)
    legs = route_for(story, item_id)
    transit_base = sum(l[3] for l in legs[1:])
    prod_end = promised - dt.timedelta(days=transit_base)
    on_time_p, median = truth_supplier(story, prod_end.month, category)
    slip = 0.0
    if rng.random() > on_time_p:
        slip = float(rng.lognormal(math.log(median), SLIP_SIGMA))
    t = dt.datetime.combine(prod_end, dt.time()) + dt.timedelta(days=slip)
    external = {}
    for stage, _, _, base, tags in legs[1:]:
        dur = base * tri(rng, 0.9, 1.0, 1.3)
        for f in RISK_FACTORS:
            if factor_applies(f, stage, tags, t.month) and rng.random() < f[5]:
                delay = tri(rng, f[6], f[7], f[8])
                external[f[0]] = external.get(f[0], 0.0) + delay
                dur += delay
        t = t + dt.timedelta(days=dur)
    actual = (t + dt.timedelta(days=float(rng.uniform(-2, 0.5)))).date()
    return promised, actual, slip, external, prod_end


def remark_for(rng, story, category, prod_end, late, slip, external):
    if not late:
        return str(rng.choice(ON_TIME_REMARKS))
    ext_total = sum(external.values())
    if ext_total > slip and external:
        top = max(external, key=external.get)
        return str(rng.choice(EXTERNAL_REMARKS[top]))
    if rng.random() < 0.15:
        return str(rng.choice(SUPPLIER_REMARKS["unknown"]))
    if story == "q1_steel_queue" and prod_end.month in (1, 2, 3) and GROUP_OF_CATEGORY[category] == "steel":
        return str(rng.choice(SUPPLIER_REMARKS["q1_steel"]))
    return str(rng.choice(SUPPLIER_REMARKS["generic"]))


def pick_category(rng, story):
    mix = dict(HISTORY_MIX[story])
    rest = [c for c in NORMS if c not in mix]
    left = max(0.0, 1.0 - sum(mix.values()))
    for c in rest:
        mix[c] = left / len(rest)
    cats = list(mix)
    p = np.array([mix[c] for c in cats])
    return cats[int(rng.choice(len(cats), p=p / p.sum()))]


def item_for_category(category):
    return next(i[0] for i in ITEMS if i[2] == category)


def write_csv(path, header, rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


def generate(out_dir, truth_dir, scenario="main", seed=42, orders_per_supplier=60):
    rng = np.random.default_rng(seed)
    stories = SCENARIOS[scenario]
    os.makedirs(out_dir, exist_ok=True)
    os.makedirs(truth_dir, exist_ok=True)

    with open(os.path.join(out_dir, "tender.json"), "w", encoding="utf-8") as f:
        json.dump(TENDER, f, indent=2)

    write_csv(os.path.join(out_dir, "items.csv"), ["item_id", "item", "category"],
              [(i[0], i[1], i[2]) for i in ITEMS])

    write_csv(os.path.join(out_dir, "lead_time_norms.csv"),
              ["category", "p10_weeks", "p50_weeks", "p90_weeks", "source"],
              [(c, *v, "SYNTHETIC norm. Production: buyer's past POs / industry lead-time surveys")
               for c, v in NORMS.items()])

    rows = []
    for bidder, story in stories.items():
        quotes = {**DEFAULT_QUOTE, **QUOTE_OVERRIDES[story]}
        for item_id, weeks in quotes.items():
            rows.append((bidder, item_id, weeks, f"Bid {bidder}, p.6 (delivery schedule)"))
    write_csv(os.path.join(out_dir, "bid_lead_times.csv"),
              ["bidder_id", "item_id", "quoted_lead_weeks", "source"], rows)

    rows = []
    for bidder, story in stories.items():
        for item_id, *_ in ITEMS:
            for k, (stage, frm, to, base, tags) in enumerate(route_for(story, item_id), start=1):
                rows.append((bidder, item_id, k, stage, frm, to, base, tags,
                             f"Bid {bidder}, p.7 (logistics plan)"))
    write_csv(os.path.join(out_dir, "routes.csv"),
              ["bidder_id", "item_id", "leg_order", "stage", "from", "to", "base_days", "tags", "source"], rows)

    write_csv(os.path.join(out_dir, "risk_factors.csv"),
              ["factor_id", "name", "stage", "applies_to_tag", "months", "probability",
               "min_days", "typical_days", "max_days", "source"],
              [(*f, "SYNTHETIC. Production: port dwell-time data / IMD warnings") for f in RISK_FACTORS])

    write_csv(os.path.join(out_dir, "schedule.csv"),
              ["activity_id", "name", "duration_days", "predecessors", "materials", "is_milestone"],
              SCHEDULE)

    write_csv(os.path.join(out_dir, "levers.csv"),
              ["lever_id", "name", "acts_on_stage", "cost_inr", "new_leg", "source"], LEVERS)

    hist = []
    start, end = d("2023-01-01"), d("2026-11-30")
    span = (end - start).days
    oid = 1
    for bidder, story in stories.items():
        for _ in range(orders_per_supplier):
            order_date = start + dt.timedelta(days=int(rng.integers(0, span)))
            cat = pick_category(rng, story)
            item_id = item_for_category(cat)
            promised, actual, slip, external, prod_end = simulate_history_order(rng, story, order_date, cat, item_id)
            actual_date = actual
            late = (actual_date - promised).days > 1
            qty = int(rng.integers(5, 200))
            received = qty if rng.random() > 0.08 else int(qty * rng.uniform(0.7, 0.95))
            hist.append((f"PO-{oid:04d}", bidder, cat, order_date.isoformat(), promised.isoformat(),
                         actual_date.isoformat(), qty, received,
                         remark_for(rng, story, cat, prod_end, late, slip, external),
                         "SYNTHETIC goods-received record. Production: buyer's ERP / GRN"))
            oid += 1
    hist.sort(key=lambda r: (r[1], r[3]))
    write_csv(os.path.join(out_dir, "delivery_history.csv"),
              ["order_id", "supplier_id", "item_category", "order_date", "promised_date", "actual_date",
               "qty_ordered", "qty_received", "remarks", "source"], hist)

    truth = {
        "scenario": scenario, "seed": seed, "stories": stories,
        "story_truth": STORY_TRUTH, "slip_sigma": SLIP_SIGMA,
        "expected_findings": expected_findings(stories),
        "note": "Hidden answer key. The agent never reads this file.",
    }
    with open(os.path.join(truth_dir, "hidden_truth.json"), "w", encoding="utf-8") as f:
        json.dump(truth, f, indent=2)


def expected_findings(stories):
    out = {}
    for bidder, story in stories.items():
        if story == "q1_steel_queue":
            out[bidder] = {"top_item": "I01", "top_cause": "supplier_slip", "critical": True,
                           "q1_steel_reliability_lower": True}
        elif story == "imported_engine":
            out[bidder] = {"top_item": "I06", "top_cause_any_of": ["RF01", "RF02"], "critical": True,
                           "optimistic_quote_item": "I07"}
        elif story == "north_route":
            out[bidder] = {"late_but_harmless_item": "I09", "harmless_cause": "RF03"}
        else:
            out[bidder] = {"lowest_risk": True}
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--scenario", default="main", choices=list(SCENARIOS))
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--out", default=HERE)
    ap.add_argument("--truth-out", default=os.path.join(os.path.dirname(HERE), "eval"))
    a = ap.parse_args()
    generate(a.out, a.truth_out, a.scenario, a.seed)
    print(f"Wrote {a.scenario} scenario (seed {a.seed}) to {a.out}; answer key to {a.truth_out}")
