"""
Risk-adjusted cost: the number every bid is compared on.

    risk-adjusted cost = quoted price
                       + cost to close scope gaps
                       + P(late) x days late x cost per day of delay

This is the SAME formula the team's ranking uses. Because it is a plain sum,
every "break-even" in break_even.py is one line of algebra.
"""

from .schemas import Figure


def expected_delay_cost(bidder, tender):
    return bidder.p_late * bidder.days_late_if_late * tender.delay_cost_per_day_inr


def scope_gap_cost(bidder):
    return sum(g.cost_to_close_inr for g in bidder.scope_gaps)


def risk_adjusted_cost(bidder, tender):
    """Return the total plus each part, every part with its source."""
    gaps = scope_gap_cost(bidder)
    delay = expected_delay_cost(bidder, tender)
    total = bidder.quoted_total_inr + gaps + delay
    return {
        "total_inr": total,
        "parts": {
            "quoted_price": Figure(bidder.quoted_total_inr, "INR",
                                   f"Bid {bidder.bidder_id} price schedule", "high", is_estimate=False).to_dict(),
            "scope_gaps": Figure(gaps, "INR",
                                 "; ".join(g.source for g in bidder.scope_gaps) or "No gaps found",
                                 _weakest([g.confidence for g in bidder.scope_gaps]) if bidder.scope_gaps else "high").to_dict(),
            "expected_delay_cost": Figure(
                delay, "INR",
                f"{bidder.delay_source}: P(late)={bidder.p_late:.2f} x {bidder.days_late_if_late:g} days "
                f"x Rs {tender.delay_cost_per_day_inr:,.0f}/day ({tender.delay_cost_source})",
                "medium").to_dict(),
        },
    }


def _weakest(levels):
    order = {"high": 0, "medium": 1, "low": 2}
    return max(levels, key=lambda c: order.get(c, 2))
