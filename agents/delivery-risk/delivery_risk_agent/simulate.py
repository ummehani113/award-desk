"""
Step 2. When will each item really arrive? Simulate it many times.

For one bidder and one item, each of the n runs moves the shipment through its
route, stage by stage:

    promised arrival  = PO date + quoted lead time (from the bid)
    production ends   = promised arrival - normal days of all later stages
                        + supplier slip           (step 1: late with prob 1 - reliability,
                                                   reliability drawn fresh each run)
    each later stage  + base days x small noise   (triangular 0.9 / 1.0 / 1.3)
                      + for every risk factor that matches this stage, its tags and the
                        CALENDAR MONTH WHEN THE SHIPMENT REACHES THIS STAGE:
                        with its probability, a delay (min / typical / max, triangular)

With no delays at all, the item arrives exactly on the promised date.

The month is checked per run at the moment the shipment reaches the stage, so a
production slip that pushes a truck from February into March changes which
risks it meets.

Every run also records how many days each cause added. Step 3 uses these
records to say what drove a late project.
"""

import numpy as np

from .reliability import group_of
from .schemas import Leg
from .timeline import season_of_month

NOISE = (0.9, 1.0, 1.3)
FALLBACK_ROAD_DAYS = 3.0


def _fallback_route():
    return [Leg(1, "production", "unknown", "unknown", 0.0, ()),
            Leg(2, "road", "unknown", "site", FALLBACK_ROAD_DAYS, ("unknown",),
                "FALLBACK: route missing, typical road days used")]


def simulate_item(ctx, model, timeline, bidder, item_id, n, rng, shift_days=0.0, legs_override=None):
    flags = []
    item = ctx.items[item_id]
    quote = ctx.quotes.get((bidder, item_id))
    if quote is None:
        norm = ctx.norms.get(item.category)
        weeks = norm.p50_weeks if norm else 12.0
        flags.append(f"no quoted lead time for {item_id}: used category norm {weeks} weeks (low confidence)")
        quote_src = "lead_time_norms.csv (fallback)"
    else:
        weeks, quote_src = quote.lead_weeks, quote.source

    legs = legs_override or ctx.routes.get((bidder, item_id))
    if not legs:
        legs = _fallback_route()
        flags.append(f"route missing for {bidder}/{item_id}: used {FALLBACK_ROAD_DAYS:.0f} typical road days, "
                     "no city assumed (low confidence)")
    later = [l for l in legs if l.stage != "production"]

    po_day = timeline.day(ctx.tender.po_date)
    promise = po_day + weeks * 7 - shift_days
    prod_end = promise - sum(l.base_days for l in later)
    season = season_of_month(timeline.month(prod_end))
    group = group_of(item.category)

    slip = model.sample_slip(bidder, season, group, n, rng)
    t = prod_end + slip
    comps = {"supplier_slip": slip.copy(), "normal_variation": np.zeros(n)}

    for leg in later:
        months = timeline.months(t)
        factor_draw = rng.random((len(ctx.factors), n))
        size_draw = rng.random((len(ctx.factors), n))
        noise = rng.triangular(*NOISE, n)
        extra = leg.base_days * (noise - 1.0)
        t = t + leg.base_days + extra
        comps["normal_variation"] += extra
        for k, f in enumerate(ctx.factors):
            if not f.applies_to(leg):
                continue
            in_season = np.isin(months, f.months) if f.months else np.ones(n, bool)
            hit = in_season & (factor_draw[k] < f.probability)
            delay = _triangular_from_uniform(size_draw[k], f.min_days, f.typical_days, f.max_days)
            add = np.where(hit, delay, 0.0)
            t = t + add
            comps[f.factor_id] = comps.get(f.factor_id, np.zeros(n)) + add

    return {
        "item_id": item_id, "arrival": t, "components": comps, "promise_day": promise,
        "production_end_day": prod_end, "season": season, "group": group,
        "quoted_weeks": weeks, "quote_source": quote_src, "legs": legs, "flags": flags,
    }


def _triangular_from_uniform(u, a, c, b):
    """Inverse CDF of a triangular(min a, mode c, max b) distribution. Using fixed uniforms
    keeps the random numbers identical when a lever changes the route (fair comparison)."""
    if b <= a:
        return np.full_like(u, a, dtype=float)
    fc = (c - a) / (b - a)
    left = a + np.sqrt(u * (b - a) * (c - a))
    right = b - np.sqrt((1 - u) * (b - a) * (b - c))
    return np.where(u < fc, left, right)
