"""
Step 4b. Honesty checks: how much do the answers depend on our assumptions?

Sensitivity: re-run every bidder with each risk factor's probability halved and
doubled. If the order of bidders by expected slip flips (for gaps bigger than a
quarter of a day), the affected bidders get LOW confidence and the report names
the factor the answer depends on.

The simulation's own error margin (+/- 1.96 x standard error of p_late) is
reported with every p_late in impact.py.
"""

import copy
from dataclasses import replace

from .impact import simulate_bidder

SCALES = (0.5, 2.0)
MIN_GAP_DAYS = 0.25


def _mean_slips(ctx, model, timeline, schedule, n, seed):
    out = {}
    for b in ctx.bidders:
        _, slip, _ = simulate_bidder(ctx, model, timeline, schedule, b, n, seed)
        out[b] = float(slip.mean())
    return out


def sensitivity(ctx, model, timeline, schedule, n=3000, seed=42):
    base = _mean_slips(ctx, model, timeline, schedule, n, seed)
    tests, affected = [], {}
    for f in ctx.factors:
        for scale in SCALES:
            c2 = copy.copy(ctx)
            c2.factors = [replace(x, probability=min(1.0, x.probability * scale)) if x.factor_id == f.factor_id
                          else x for x in ctx.factors]
            alt = _mean_slips(c2, model, timeline, schedule, n, seed)
            flips = []
            for i in ctx.bidders:
                for j in ctx.bidders:
                    if base[i] + MIN_GAP_DAYS < base[j] and alt[i] > alt[j]:
                        flips.append(f"{i} vs {j}")
                        affected.setdefault(i, set()).add(f.factor_id)
                        affected.setdefault(j, set()).add(f.factor_id)
            tests.append({"factor": f.factor_id, "name": f.name, "probability_x": scale,
                          "expected_slip_days": {b: round(v, 2) for b, v in alt.items()},
                          "ranking_flips": flips})
    return {
        "baseline_expected_slip_days": {b: round(v, 2) for b, v in base.items()},
        "tests": tests,
        "bidders_whose_ranking_depends_on": {b: sorted(v) for b, v in affected.items()},
        "method": "Each factor's probability x0.5 and x2; same random numbers; "
                  f"flip = order by expected slip reverses for a gap > {MIN_GAP_DAYS} day",
    }
