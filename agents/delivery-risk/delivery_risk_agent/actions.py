"""
Step 4a. What can we do about it?

Only items that actually delay the project (p_causes_slip >= 5%) get actions,
and only levers that target the item's real cause are tried:

    cause = supplier slip          -> L01 advance dispatch / place PO earlier
    route has a sea leg + port or  -> L02 air-freight the imported part
            customs delays
    road leg + fog / weather       -> L03 switch the road leg to rail

Each lever is tested by re-running the SAME simulation (same random numbers)
with one change, then:

    value of an action = (expected slip days before - after) x delay cost per day - lever cost

For "order earlier" the agent searches the smallest advance (in days) that cuts
the item's chance of delaying the project to 5% or less. Ordering earlier can
also move production out of a bad season (e.g. out of a Jan-Mar mill queue),
which the simulation picks up automatically through step 1's season scores.

Items that are often late but never delay the project get an explicit
"no action needed" so nobody pays to expedite them.
"""

import numpy as np

from .money import fmt_inr
from .schemas import Figure, Leg
from .simulate import simulate_item
from .impact import LATE_THRESHOLD_DAYS, bidder_seed_index

MIN_CAUSE_SHARE = 0.20
TARGET_P_CAUSES = 0.05
MAX_ADVANCE_DAYS = 60


class _Resim:
    """Re-simulate one item with a change, keep every other item's arrivals fixed."""

    def __init__(self, ctx, model, timeline, schedule, bidder, n, seed, sims):
        self.ctx, self.model, self.tl, self.sched = ctx, model, timeline, schedule
        self.bidder, self.n, self.seed = bidder, n, seed
        self.base = {i: s["arrival"] for i, s in sims.items() if schedule.users_of(i)}
        self.b_idx = bidder_seed_index(ctx, bidder)
        self.order = sorted(ctx.items)

    def run(self, item_id, shift_days=0.0, legs=None):
        rng = np.random.default_rng([self.seed, self.b_idx, self.order.index(item_id)])
        s = simulate_item(self.ctx, self.model, self.tl, self.bidder, item_id, self.n, rng,
                          shift_days=shift_days, legs_override=legs)
        arrivals = dict(self.base)
        arrivals[item_id] = s["arrival"]
        slip, binding = self.sched.replay(arrivals)
        late = np.flatnonzero(slip > LATE_THRESHOLD_DAYS)
        causes = sum(1 for r in late if self.sched.trace_cause(binding, r) == item_id)
        return {"mean_slip": float(slip.mean()), "p_late": float((slip > LATE_THRESHOLD_DAYS).mean()),
                "p_causes": causes / self.n, "season": s["season"]}


def _parse_new_leg(spec, old_leg):
    stage, days, *tags = spec.split(":")
    base = old_leg.base_days + float(days) if days.startswith("+") else float(days)
    tag_tuple = tuple(t for t in (tags[0].split(";") if tags else old_leg.tags) if t)
    return stage, base, tag_tuple


def _route_with_lever(legs, lever):
    """New list of legs; L02 replaces sea + port by one air leg, L03 swaps road for rail."""
    new, replaced = [], False
    for l in legs:
        if lever.acts_on_stage == "sea" and l.stage in ("sea", "port"):
            if not replaced:
                stage, base, tags = _parse_new_leg(lever.new_leg, l)
                new.append(Leg(l.leg_order, stage, l.origin, "Mumbai airport", base, tags, "lever"))
                replaced = True
            continue
        if lever.acts_on_stage == l.stage and lever.acts_on_stage != "sea" and lever.new_leg:
            stage, base, tags = _parse_new_leg(lever.new_leg, l)
            new.append(Leg(l.leg_order, stage, l.origin, l.destination, base, tags, "lever"))
            replaced = True
            continue
        new.append(l)
    return new if replaced else None


def _transit(legs):
    return sum(l.base_days for l in legs if l.stage != "production")


def _value(ctx, lever, before, after):
    saved = before["mean_slip"] - after["mean_slip"]
    gross = saved * ctx.tender.delay_cost_per_day_inr
    return saved, gross - lever.cost_inr


def suggest_actions(ctx, model, timeline, schedule, bidder, result, sims, n, seed):
    resim = _Resim(ctx, model, timeline, schedule, bidder, n, seed, sims)
    before = {"mean_slip": result["_mean_slip"], "p_late": result["p_late"]["value"]}
    actions = []
    for row in result["item_risks"]:
        item_id = row["item_id"]
        if row.get("p_causes_slip") is None:
            continue
        if row["p_causes_slip"] < TARGET_P_CAUSES:
            if row.get("verdict", "").startswith("late but harmless"):
                actions.append({"item_id": item_id, "lever": "none",
                                "advice": f"No action needed: arrives late in {row['p_arrive_late']:.0%} of runs "
                                          f"but has {row['float_days']:g} days of spare time"})
            continue
        causes = result["_by_item"].get(item_id, {}).get("by_cause", {})
        tot = sum(causes.values()) or 1.0
        share = {c: v / tot for c, v in causes.items()}
        legs = sims[item_id]["legs"]

        tried = []
        if share.get("supplier_slip", 0) >= MIN_CAUSE_SHARE and "L01" in ctx.levers:
            tried.append(("L01", None))
        port_like = sum(v for c, v in share.items()
                        if any(f.factor_id == c and f.stage in ("port", "customs", "sea") for f in ctx.factors))
        if any(l.stage == "sea" for l in legs) and port_like >= MIN_CAUSE_SHARE and "L02" in ctx.levers:
            tried.append(("L02", _route_with_lever(legs, ctx.levers["L02"])))
        road_like = sum(v for c, v in share.items()
                        if any(f.factor_id == c and f.stage == "road" for f in ctx.factors))
        if any(l.stage == "road" for l in legs) and road_like >= MIN_CAUSE_SHARE and "L03" in ctx.levers:
            tried.append(("L03", _route_with_lever(legs, ctx.levers["L03"])))

        for lever_id, new_legs in tried:
            lever = ctx.levers[lever_id]
            if lever_id == "L01":
                # binary search: the effect of ordering earlier grows with the number of days
                lo, hi = 0, MAX_ADVANCE_DAYS
                after_hi = resim.run(item_id, shift_days=float(hi))
                if after_hi["p_causes"] > TARGET_P_CAUSES:
                    days, after = hi, after_hi
                else:
                    best = (hi, after_hi)
                    while hi - lo > 1:
                        mid = (lo + hi) // 2
                        res = resim.run(item_id, shift_days=float(mid))
                        if res["p_causes"] <= TARGET_P_CAUSES:
                            hi, best = mid, (mid, res)
                        else:
                            lo = mid
                    days, after = best
                ask = f"Bring {item_id} dispatch forward by {days} days (or place its PO {days} days earlier)"
                old_season = sims[item_id]["season"]
                if after["season"] != old_season:
                    grp = sims[item_id]["group"]
                    def on_time(season):
                        nd = model.node(bidder, season, grp)
                        return nd["a"] / (nd["a"] + nd["b"])
                    before_s, after_s = on_time(old_season), on_time(after["season"])
                    ask += (f"; production moves from {old_season} ({before_s:.0%} on time for this supplier) "
                            f"into {after['season']} ({after_s:.0%})")
            else:
                if not new_legs:
                    continue
                keep_prod = _transit(legs) - _transit(new_legs)  # production end stays the same
                after = resim.run(item_id, shift_days=keep_prod, legs=new_legs)
                ask = f"{lever.name} for {item_id}"
            saved, net = _value(ctx, lever, before, after)
            actions.append({
                "item_id": item_id, "lever": lever_id, "ask": ask,
                "p_late_after": round(after["p_late"], 3),
                "item_p_causes_slip_after": round(after["p_causes"], 3),
                "expected_slip_days_saved": round(saved, 2),
                "net_value_inr": Figure(net, "INR",
                                        f"(slip days saved x {fmt_inr(ctx.tender.delay_cost_per_day_inr)}/day) "
                                        f"- lever cost ({lever.source})", "low",
                                        note=f"lever cost {fmt_inr(lever.cost_inr)}").to_dict(),
                "worth_it": net > 0,
            })
    actions.sort(key=lambda a: -(a.get("net_value_inr", {}).get("value", 0.0)))
    return actions
