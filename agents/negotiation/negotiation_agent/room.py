"""
How much "room" does each bidder have to drop its price?

We estimate it THREE independent ways, then combine them. Three rough
estimates that agree are far more trustworthy than one clever one.

  1. Cost floor   (economics)   quote - what the goods cost them + a minimum margin
  2. Auction theory (game theory) how much a rational bidder pads its bid,
                                  given how many rivals it faces
  3. History      (statistics)  how much this supplier usually drops after
                                  negotiation in past tenders

Every result is an ESTIMATE and is labelled that way.
"""

import statistics

from .schemas import Figure
from .money import fmt_inr

CONF_WEIGHT = {"high": 3, "medium": 2, "low": 1}


# ---------------------------------------------------------------------------
# Method 1: cost floor
# ---------------------------------------------------------------------------
def cost_floor_room(bidder, benchmarks):
    """
    walk-away price = sum over quoted items of  qty x estimated unit cost x (1 + minimum margin)
    room            = quote - walk-away price

    Below the walk-away price the supplier loses money (or cuts corners), so we
    never ask for more than this.
    """
    walk_away = 0.0
    used = 0
    for item_id, line in bidder.line_items.items():
        bm = benchmarks.get(item_id)
        if bm is None:
            continue
        walk_away += line["qty"] * bm.est_unit_cost_inr * (1 + bm.min_margin_pct / 100)
        used += 1

    if used == 0:  # no line items -> cannot use this method
        return Figure(0.0, "INR", "Cost floor: no line items available", "low",
                      note="Method skipped")

    room = bidder.quoted_total_inr - walk_away
    note = f"Estimated walk-away price {fmt_inr(walk_away)} ({used} items priced from benchmark)"
    if room <= 0:
        note += ". Quote is already at or below the estimated cost floor: pushing harder risks a supplier who cuts corners."
    return Figure(max(room, 0.0), "INR",
                  "Market price benchmark (market_prices.csv; SYNTHETIC, production: public price index) "
                  "+ minimum margin per item", "medium", note=note)


# ---------------------------------------------------------------------------
# Method 2: sealed-bid auction (game theory)
# ---------------------------------------------------------------------------
def count_competitors(bidders):
    """Suspected colluders act as ONE competitor, so a cartel of 2 counts once."""
    groups = set()
    for b in bidders:
        groups.add(b.collusion_group or f"solo-{b.bidder_id}")
    return len(groups)


def auction_room(bidder, all_bidders, benchmarks, upper_buffer=0.05):
    """
    Textbook first-price sealed-bid procurement auction (lowest price wins).
    If each bidder's cost is somewhere between a low and a high value (uniform),
    the equilibrium strategy for a bidder with cost c facing N competitors is:

        bid = c + (c_high - c) / N

    i.e. "pad your cost by 1/N of the distance to the worst plausible cost".
    Turn it around to read the padding (shading) straight off the bid b:

        shading = b - c = (c_high - b) / (N - 1)

    c_high = the highest plausible package cost = the larger of the highest
             quote and the market benchmark total, plus a 5% buffer.
    """
    n = count_competitors(all_bidders)
    if n < 2:
        return Figure(0.0, "INR", "Auction model needs 2+ competitors", "low", note="Method skipped")

    market_total = sum(bm.qty * bm.market_rate_inr for bm in benchmarks.values())
    highest_quote = max(b.quoted_total_inr for b in all_bidders)
    c_high = max(highest_quote, market_total) * (1 + upper_buffer)
    shading = max((c_high - bidder.quoted_total_inr) / (n - 1), 0.0)

    note = (f"N = {n} independent competitors"
            + (" (suspected colluders counted as one)" if n < len(all_bidders) else "")
            + f"; c_high = {fmt_inr(c_high)}; shading = (c_high - bid) / (N - 1)")
    return Figure(shading, "INR",
                  "Game theory: equilibrium of a first-price sealed-bid auction with uniform costs (model assumption)",
                  "low", note=note)


# ---------------------------------------------------------------------------
# Method 3: history (with a Bayesian-style "shrinkage" for small samples)
# ---------------------------------------------------------------------------
def history_room(bidder, past_tenders, prior_strength=2):
    """
    Average % drop after negotiation in past tenders, shrunk toward the
    market-wide average when we have few data points:

        shrunk = (n x supplier_avg + k x everyone_avg) / (n + k)      k = 2

    A brand-new supplier (n = 0) simply gets the market average.
    """
    def drop(p):
        return (p.quoted_total_cr - p.final_total_cr) / p.quoted_total_cr

    negotiated = [p for p in past_tenders if p.negotiated]
    if not negotiated:
        return Figure(0.0, "INR", "No past negotiations on record", "low", note="Method skipped")

    everyone_avg = statistics.mean(drop(p) for p in negotiated)
    mine = [drop(p) for p in negotiated if p.bidder_id == bidder.bidder_id]
    n = len(mine)
    mine_avg = statistics.mean(mine) if mine else everyone_avg
    shrunk = (n * mine_avg + prior_strength * everyone_avg) / (n + prior_strength)

    confidence = "high" if n >= 4 else "medium" if n >= 2 else "low"
    note = (f"{n} past negotiations; supplier avg drop {mine_avg * 100:.1f}%, "
            f"market avg {everyone_avg * 100:.1f}%, shrunk estimate {shrunk * 100:.1f}%")
    if n == 0:
        note += " (no history: using market average)"
    return Figure(bidder.quoted_total_inr * shrunk, "INR",
                  "Past tenders (past_tenders.csv; SYNTHETIC, production: buyer's records / GeM)",
                  confidence, note=note)


# ---------------------------------------------------------------------------
# Combine the three
# ---------------------------------------------------------------------------
def estimate_room(bidder, all_bidders, benchmarks, past_tenders):
    """
    realistic room = confidence-weighted average of the three methods,
                     but never more than the cost-floor room
                     (we don't ask a supplier to sell at a loss)
    stretch room   = the most optimistic method, again capped by the cost floor
    """
    methods = {
        "cost_floor": cost_floor_room(bidder, benchmarks),
        "auction_theory": auction_room(bidder, all_bidders, benchmarks),
        "history": history_room(bidder, past_tenders),
    }
    usable = {k: f for k, f in methods.items() if f.note != "Method skipped"}
    if not usable:
        realistic = stretch = 0.0
        conf = "low"
    else:
        total_w = sum(CONF_WEIGHT[f.confidence] for f in usable.values())
        realistic = sum(f.value * CONF_WEIGHT[f.confidence] for f in usable.values()) / total_w
        stretch = max(f.value for f in usable.values())
        if "cost_floor" in usable:
            cap = usable["cost_floor"].value
            realistic, stretch = min(realistic, cap), min(stretch, cap)
        values = [f.value for f in usable.values()]
        spread = (max(values) - min(values)) / max(realistic, 1.0)
        # Agreement between methods drives our confidence
        conf = "medium" if spread < 1.0 and len(usable) == 3 else "low"

    q = bidder.quoted_total_inr
    return {
        "bidder_id": bidder.bidder_id,
        "methods": {k: f.to_dict() for k, f in methods.items()},
        "realistic_room": Figure(realistic, "INR", "Confidence-weighted blend of 3 methods, capped at cost floor",
                                 conf, note=f"{realistic / q * 100:.1f}% of quote").to_dict(),
        "stretch_room": Figure(stretch, "INR", "Most optimistic method, capped at cost floor",
                               "low", note=f"{stretch / q * 100:.1f}% of quote").to_dict(),
    }
