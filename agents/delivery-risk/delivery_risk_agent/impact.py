"""
Step 3b. Does lateness actually hurt the project, and what caused it?

For one bidder:
  1. simulate every item's arrival (step 2), n runs, same random numbers per item
  2. replay the schedule in every run (schedule.py)
  3. per run: project slip; if late, trace back to the material that held things up
     and split the slip across that material's recorded causes:

        share of cause c in run r = (days c added to the material) / (all positive days added)
        slip days blamed on c     = share x project slip in run r

Outputs per bidder (what the negotiation agent reads):
    p_late            = share of runs where the project slips (more than half a day)
    days_late_if_late = average slip in those runs
    delay_driver      = the material + causes that account for most slip days

Outputs per item (the "late but harmless" vs "critical" view):
    p_arrive_late     = share of runs where it arrives after its need-by date
    p_causes_slip     = share of runs where it is the material that delays the project
    float_days        = spare time of the activities that use it
"""

import zlib

import numpy as np

from .schemas import Figure
from .simulate import simulate_item

LATE_THRESHOLD_DAYS = 0.5


def bidder_seed_index(ctx, bidder):
    return ctx.bidders.index(bidder) if bidder in ctx.bidders else zlib.crc32(bidder.encode()) % 10_000


def simulate_bidder(ctx, model, timeline, schedule, bidder, n, seed, overrides=None):
    """Raw simulation: arrivals per item, project slip, binding constraints."""
    overrides = overrides or {}
    b_idx = bidder_seed_index(ctx, bidder)
    sims = {}
    for i_idx, item_id in enumerate(sorted(ctx.items)):
        rng = np.random.default_rng([seed, b_idx, i_idx])
        ov = overrides.get(item_id, {})
        sims[item_id] = simulate_item(ctx, model, timeline, bidder, item_id, n, rng,
                                      shift_days=ov.get("shift_days", 0.0),
                                      legs_override=ov.get("legs"))
    arrivals = {i: s["arrival"] for i, s in sims.items() if schedule.users_of(i)}
    slip, binding = schedule.replay(arrivals)
    return sims, slip, binding


def label_of(ctx, comp):
    if comp == "supplier_slip":
        return "supplier slip"
    if comp == "normal_variation":
        return "normal transit variation"
    f = next((f for f in ctx.factors if f.factor_id == comp), None)
    return (f.name[0].lower() + f.name[1:]) if f else comp


def attribute(ctx, schedule, sims, slip, binding):
    """Which material and which cause account for the slip days."""
    late_runs = np.flatnonzero(slip > LATE_THRESHOLD_DAYS)
    cause = np.full(len(slip), "", dtype=object)
    for r in late_runs:
        cause[r] = schedule.trace_cause(binding, r) or ""
    by_item = {}
    for item_id in set(cause[late_runs]) - {""}:
        runs = late_runs[cause[late_runs] == item_id]
        comps = sims[item_id]["components"]
        names = list(comps)
        mat = np.vstack([np.maximum(comps[c][runs], 0.0) for c in names])
        total = mat.sum(axis=0)
        total[total == 0] = 1.0
        days = (mat / total) * slip[runs]
        by_item[item_id] = {
            "runs": int(len(runs)),
            "slip_days": float(slip[runs].sum()),
            "by_cause": {c: float(days[k].sum()) for k, c in enumerate(names) if days[k].sum() > 0},
        }
    return cause, by_item


def driver_text(ctx, by_item, p_late):
    if p_late < 0.02 or not by_item:
        return "No item is likely to delay the project"
    top = max(by_item, key=lambda i: by_item[i]["slip_days"])
    causes = by_item[top]["by_cause"]
    tot = sum(causes.values()) or 1.0
    parts = [f"{label_of(ctx, c)} {v / tot:.0%}" for c, v in sorted(causes.items(), key=lambda kv: -kv[1])
             if v / tot >= 0.05]
    return f"{ctx.items[top].name} ({top}): " + ", ".join(parts)


def assess_bidder(ctx, model, timeline, schedule, bidder, n=10_000, seed=42, overrides=None):
    sims, slip, binding = simulate_bidder(ctx, model, timeline, schedule, bidder, n, seed, overrides)
    cause, by_item = attribute(ctx, schedule, sims, slip, binding)
    late = slip > LATE_THRESHOLD_DAYS
    p_late = float(late.mean())
    days_if_late = float(slip[late].mean()) if late.any() else 0.0
    se = float(np.sqrt(p_late * (1 - p_late) / n))
    po_day = timeline.day(ctx.tender.po_date)

    items, flags, review = [], [], []
    total_slip_days = sum(v["slip_days"] for v in by_item.values()) or 1.0
    for item_id in sorted(ctx.items):
        s = sims[item_id]
        need = schedule.need_by(item_id)
        it = ctx.items[item_id]
        flags += s["flags"]
        if any("route missing" in f or "no quoted lead" in f for f in s["flags"]):
            review.append(item_id)
        norm = ctx.norms.get(it.category)
        row = {
            "item_id": item_id, "item": it.name,
            "quoted_lead_weeks": s["quoted_weeks"], "quote_source": s["quote_source"],
            "promised_arrival": timeline.date(s["promise_day"]),
            "arrival_p50": timeline.date(np.percentile(s["arrival"], 50)),
            "arrival_p80": timeline.date(np.percentile(s["arrival"], 80)),
            "production_season": s["season"],
            "route": " -> ".join(f"{l.stage}" for l in s["legs"]),
        }
        if norm and s["quoted_weeks"] < norm.p10_weeks:
            msg = (f"optimistic_quote: {item_id} quoted {s['quoted_weeks']:g} wk vs normal "
                   f"{norm.p10_weeks:g}-{norm.p90_weeks:g} wk (p10-p90, lead_time_norms.csv)")
            flags.append(msg)
            row["flag"] = "optimistic quote"
        if need is None:
            row.update({"need_by": None, "float_days": None, "p_arrive_late": None, "p_causes_slip": None,
                        "note": "Item not used by any activity in schedule.csv: impact cannot be computed"})
            review.append(item_id)
        else:
            arr_late = s["arrival"] > need
            row.update({
                "need_by": timeline.date(need),
                "float_days": schedule.item_float(item_id),
                "p_arrive_late": round(float(arr_late.mean()), 3),
                "avg_days_after_need_by_when_late": round(float((s["arrival"] - need)[arr_late].mean()), 1)
                if arr_late.any() else 0.0,
                "p_causes_slip": round(float((cause == item_id).mean()), 3),
                "share_of_project_slip_days": round(by_item.get(item_id, {}).get("slip_days", 0.0)
                                                    / total_slip_days, 3),
            })
            if po_day >= need:
                flags.append(f"order_after_need_by: {item_id} needed {timeline.date(need)}, "
                             f"PO only on {ctx.tender.po_date}; certain to be late")
                review.append(item_id)
            if row["p_arrive_late"] >= 0.3 and row["p_causes_slip"] < 0.05:
                row["verdict"] = "late but harmless: spare time absorbs it"
            elif row["p_causes_slip"] >= 0.10:
                row["verdict"] = "critical: often delays the project"
            else:
                row["verdict"] = "low impact"
        items.append(row)

    causes = {}
    for v in by_item.values():
        for c, d in v["by_cause"].items():
            causes[c] = causes.get(c, 0.0) + d
    tot = sum(causes.values()) or 1.0

    return {
        "bidder_id": bidder,
        "p_late": Figure(p_late, "probability",
                         f"Delivery risk agent: {n:,} simulated runs + CPM replay "
                         "(routes.csv, risk_factors.csv, schedule.csv, delivery_history.csv)",
                         "medium", note=f"simulation error margin +/- {1.96 * se:.3f}").to_dict(),
        "days_late_if_late": Figure(days_if_late, "days", "Average project slip in late runs", "medium").to_dict(),
        "slip_p50_days": round(float(np.percentile(slip, 50)), 1),
        "slip_p80_days": round(float(np.percentile(slip, 80)), 1),
        "expected_slip_days": round(float(slip.mean()), 2),
        # standard error of the expected slip from simulation noise alone (std / sqrt(runs));
        # lets the negotiation agent tell a real gap from a simulation tie
        "expected_slip_se_days": round(float(slip.std() / np.sqrt(n)), 4),
        "expected_delay_cost_inr": Figure(float(slip.mean()) * ctx.tender.delay_cost_per_day_inr, "INR",
                                          f"expected slip x delay cost per day ({ctx.tender.delay_cost_source})",
                                          "medium").to_dict(),
        "delay_driver": driver_text(ctx, by_item, p_late),
        "slip_days_by_cause": {label_of(ctx, c): round(d / tot, 3)
                               for c, d in sorted(causes.items(), key=lambda kv: -kv[1])},
        "item_risks": items,
        "flags": sorted(set(flags)),
        "needs_review_items": sorted(set(review)),
        "_by_item": by_item,
        "_mean_slip": float(slip.mean()),
    }
