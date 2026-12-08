"""Read the CSV / JSON input files in data/ into the dataclasses from schemas.py."""

import csv
import json
import os

from .schemas import (Activity, Context, HistoryRow, Item, Leg, Lever, Norm, Quote,
                      RiskFactor, Tender)


def _rows(path):
    with open(path, encoding="utf-8") as f:
        return list(csv.DictReader(f))


def _split(s):
    return tuple(x.strip() for x in (s or "").split(";") if x.strip())


def load_context(data_dir):
    with open(os.path.join(data_dir, "tender.json"), encoding="utf-8") as f:
        t = json.load(f)
    tender = Tender(
        tender_id=t["tender_id"], buyer=t["buyer"], package=t["package"], po_date=t["po_date"],
        project_start=t["project_start"], site_handling_days=int(t.get("site_handling_days", 3)),
        delay_cost_per_day_inr=float(t["delay_cost_per_day_inr"]),
        delay_cost_source=t.get("delay_cost_source", "Buyer input"),
        materials_deadline=t.get("materials_deadline", ""),
        data_is_synthetic=bool(t.get("data_is_synthetic", True)),
    )
    items = {r["item_id"]: Item(r["item_id"], r["item"], r["category"])
             for r in _rows(os.path.join(data_dir, "items.csv"))}

    quotes = {}
    for r in _rows(os.path.join(data_dir, "bid_lead_times.csv")):
        quotes[(r["bidder_id"], r["item_id"])] = Quote(r["bidder_id"], r["item_id"],
                                                        float(r["quoted_lead_weeks"]), r["source"])

    routes = {}
    for r in _rows(os.path.join(data_dir, "routes.csv")):
        leg = Leg(int(r["leg_order"]), r["stage"], r["from"], r["to"], float(r["base_days"]),
                  _split(r["tags"]), r.get("source", ""))
        routes.setdefault((r["bidder_id"], r["item_id"]), []).append(leg)
    for legs in routes.values():
        legs.sort(key=lambda l: l.leg_order)

    factors = []
    for r in _rows(os.path.join(data_dir, "risk_factors.csv")):
        months = () if r["months"].strip().lower() == "all" else tuple(int(m) for m in _split(r["months"]))
        factors.append(RiskFactor(r["factor_id"], r["name"], r["stage"], r["applies_to_tag"], months,
                                  float(r["probability"]), float(r["min_days"]),
                                  float(r["typical_days"]), float(r["max_days"]), r.get("source", "")))

    norms = {r["category"]: Norm(r["category"], float(r["p10_weeks"]), float(r["p50_weeks"]),
                                 float(r["p90_weeks"]), r.get("source", ""))
             for r in _rows(os.path.join(data_dir, "lead_time_norms.csv"))}

    activities = [Activity(r["activity_id"], r["name"], float(r["duration_days"]),
                           _split(r["predecessors"]), _split(r["materials"]),
                           str(r["is_milestone"]).strip().lower() == "true")
                  for r in _rows(os.path.join(data_dir, "schedule.csv"))]

    levers = {r["lever_id"]: Lever(r["lever_id"], r["name"], r["acts_on_stage"], float(r["cost_inr"]),
                                   r.get("new_leg", ""), r.get("source", ""))
              for r in _rows(os.path.join(data_dir, "levers.csv"))}

    history = [HistoryRow(r["order_id"], r["supplier_id"], r["item_category"], r["order_date"],
                          r["promised_date"], r["actual_date"], float(r["qty_ordered"]),
                          float(r["qty_received"]), r.get("remarks", "") or "", r.get("source", ""))
               for r in _rows(os.path.join(data_dir, "delivery_history.csv"))]

    bidders = sorted({b for (b, _) in quotes})
    return Context(tender, items, quotes, routes, factors, norms, activities, levers, history,
                   bidders, data_dir)
