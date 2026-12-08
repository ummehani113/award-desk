"""
Break-even deals: "what is the smallest change that makes this bidder win?"

Because  risk-adjusted cost = price + gaps + P(late) x days late x cost/day
is a plain sum, each lever is ONE line of algebra. Let

    gap_to_win = (this bidder's risk-adjusted cost) - (current winner's risk-adjusted cost)
                 + Rs 1 lakh  (so the deal WINS rather than ties)

Lever 1, price cut:        cut needed        = gap_to_win
Lever 2, close a gap free: it wins if          cost_to_close >= gap_to_win
Lever 3, faster delivery:  days to cut       = gap_to_win / (P(late) x cost per day)
Lever 4, delivery actions: from the delivery risk agent (dispatch earlier, air-freight,
                           road -> rail), each worth  slip days saved x cost per day
Combined deal:             close gaps -> then the best delivery action (or, if the
                           delivery agent gave none, generic faster delivery) -> then
                           price, using only what is realistic for each lever.

Must-fix gaps (from the spec compliance agent, e.g. the wrong steel grade):
  - they still count in the risk-adjusted cost, like any gap
  - a price cut ALONE can never win for a bidder that has one ("not_allowed")
  - every deal for that bidder starts by fixing them, even if fixing is not needed to win
  - they are listed as conditions of award for every bidder, including the winner

Rules from the team's edge-case table:
  - price cut over 15%            -> "no realistic deal"
  - bidder failed pre-qual        -> excluded, no deal
  - suspected collusion           -> deal computed but WITHHELD, no email,
                                     until a human clears the flag
  - top two within 2%             -> "too close to call", human review
  - only one eligible bidder      -> no ranking, suggest re-tendering
"""

import math

from .money import fmt_inr, pct
from .risk_cost import risk_adjusted_cost
from .room import estimate_room

MAX_PRICE_CUT_PCT = 15.0
TOO_CLOSE_PCT = 2.0
NOISE_Z = 1.96             # 95% band for simulation noise in the delay cost
WIN_MARGIN_INR = 100_000   # deals aim to WIN by Rs 1 lakh, not just tie


def _must_fix(bidder):
    return [g for g in bidder.scope_gaps if getattr(g, "must_fix", False)]


def noise_band(a, b, tender):
    """95% simulation-noise band on the difference in expected delay cost between two bidders (INR)."""
    return NOISE_Z * math.hypot(a.delay_se_days, b.delay_se_days) * tender.delay_cost_per_day_inr


def _lever_price(gap_to_win, bidder, room):
    cut_pct = pct(gap_to_win, bidder.quoted_total_inr)
    if _must_fix(bidder):
        feasibility = "not_allowed"
        why = ("has a must-fix gap (" + "; ".join(g.item_id for g in _must_fix(bidder))
               + "): a price cut alone cannot make this bid acceptable")
    elif cut_pct > MAX_PRICE_CUT_PCT:
        feasibility = "unrealistic"
        why = f"needs a {cut_pct:.1f}% cut, above the {MAX_PRICE_CUT_PCT:.0f}% policy limit"
    elif gap_to_win <= room["realistic_room"]["value"]:
        feasibility, why = "realistic", "within the estimated realistic room"
    elif gap_to_win <= room["stretch_room"]["value"]:
        feasibility, why = "stretch", "beyond the realistic room but within the most optimistic estimate"
    else:
        feasibility, why = "unlikely", "beyond every estimate of this bidder's room"
    return {
        "lever": "price_cut",
        "ask": f"Reduce price by {fmt_inr(gap_to_win)} ({cut_pct:.2f}%)",
        "amount_inr": round(gap_to_win, 2),
        "percent": round(cut_pct, 2),
        "feasibility": feasibility,
        "why": why,
    }


def _lever_gaps(gap_to_win, bidder):
    levers = []
    for g in bidder.scope_gaps:
        wins = g.cost_to_close_inr >= gap_to_win
        levers.append({
            "lever": "close_scope_gap",
            "item_id": g.item_id,
            "ask": f"Fix at no extra charge: {g.description}",
            "value_to_buyer_inr": round(g.cost_to_close_inr, 2),
            "wins_alone": wins,
            "margin_inr": round(g.cost_to_close_inr - gap_to_win, 2),
            "source": g.source,
            "must_fix": getattr(g, "must_fix", False),
        })
    if len(bidder.scope_gaps) > 1:
        total = sum(g.cost_to_close_inr for g in bidder.scope_gaps)
        levers.append({
            "lever": "close_all_scope_gaps",
            "ask": "Fix every scope gap at no extra charge",
            "value_to_buyer_inr": round(total, 2),
            "wins_alone": total >= gap_to_win,
            "margin_inr": round(total - gap_to_win, 2),
        })
    return levers


def _lever_delivery(gap_to_win, bidder, tender):
    per_day = bidder.p_late * tender.delay_cost_per_day_inr  # value of 1 day faster
    if per_day <= 0:
        return {"lever": "faster_delivery", "feasibility": "not_applicable",
                "why": "no expected delay to remove"}
    days = gap_to_win / per_day
    max_days = bidder.days_late_if_late
    feasible = days <= max_days
    return {
        "lever": "faster_delivery",
        "ask": (f"Commit to delivering {math.ceil(days)} days (about {days / 7:.1f} weeks) earlier, "
                f"backed by a liquidated-damages clause") if feasible else
               "Even fully on-time delivery is not enough on its own",
        "days_to_cut": round(days, 1),
        "expected_slip_days": max_days,
        "value_per_day_inr": round(per_day, 2),
        "feasibility": "realistic" if feasible and days <= 0.75 * max_days else
                       "stretch" if feasible else "unrealistic",
        "driver": bidder.delay_driver,
    }


def _delivery_actions(gap_to_win, bidder, tender):
    """Concrete levers from the delivery risk agent, valued at today's delay cost (slider-aware)."""
    out = []
    for a in bidder.delivery_actions:
        value = a["expected_slip_days_saved"] * tender.delay_cost_per_day_inr
        out.append({
            "lever": "delivery_action",
            "item_id": a["item_id"],
            "ask": a["ask"],
            "days_saved": round(a["expected_slip_days_saved"], 2),
            "value_to_buyer_inr": round(value, 2),
            "wins_alone": value >= gap_to_win,
            "margin_inr": round(value - gap_to_win, 2),
            "confidence": a.get("confidence", "low"),
            "source": a.get("source", "Delivery risk agent"),
        })
    return sorted(out, key=lambda x: -x["value_to_buyer_inr"])


def _best_action_value(bidder, tender):
    """Value of the single best delivery action (actions on one item overlap, so we never add them up)."""
    if not bidder.delivery_actions:
        return None
    return max(a["expected_slip_days_saved"] for a in bidder.delivery_actions) * tender.delay_cost_per_day_inr


def delay_cost_break_even(bidder, winner):
    """
    The cost-per-day-of-delay at which this bidder and the winner are tied.
    Fixed part  F = price + scope gaps;  delay part = P(late) x days x X.
        F_b + p_b*d_b*X = F_w + p_w*d_w*X   ->   X = (F_b - F_w) / (p_w*d_w - p_b*d_b)
    Returns None if no positive X exists (the order never flips).
    """
    f_b = bidder.quoted_total_inr + sum(g.cost_to_close_inr for g in bidder.scope_gaps)
    f_w = winner.quoted_total_inr + sum(g.cost_to_close_inr for g in winner.scope_gaps)
    slope = winner.p_late * winner.days_late_if_late - bidder.p_late * bidder.days_late_if_late
    if slope == 0:
        return None
    x = (f_b - f_w) / slope
    if x <= 0:
        return None
    return {
        "value_inr_per_day": round(x, 2),
        "text": (f"{bidder.bidder_id} would beat {winner.bidder_id} if a day of delay cost "
                 f"{'less' if slope < 0 else 'more'} than {fmt_inr(x)}"),
    }


def _combined_deal(gap_to_win, bidder, tender, room):
    """Use the cheapest levers first: gaps, then delivery, then price (only up to the realistic room)."""
    remaining = gap_to_win
    steps = []
    # must-fix gaps first and always; then other gaps while still behind
    ordered = sorted(bidder.scope_gaps, key=lambda g: (not getattr(g, "must_fix", False), -g.cost_to_close_inr))
    for g in ordered:
        if remaining <= 0 and not getattr(g, "must_fix", False):
            break
        steps.append({"lever": "close_scope_gap", "ask": f"Fix at no extra charge: {g.description}",
                      "value_inr": round(g.cost_to_close_inr, 2), "must_fix": getattr(g, "must_fix", False)})
        remaining -= g.cost_to_close_inr

    actions = _delivery_actions(remaining, bidder, tender) if remaining > 0 else []
    if actions:
        # Delivery agent's levers cost the buyer nothing, so use the best one before any price cut.
        # Prefer the smallest action that still closes the gap; otherwise the biggest one.
        enough = [a for a in actions if a["wins_alone"]]
        a = min(enough, key=lambda x: x["value_to_buyer_inr"]) if enough else actions[0]
        steps.append({"lever": "delivery_action", "ask": a["ask"], "item_id": a["item_id"],
                      "days": a["days_saved"], "value_inr": a["value_to_buyer_inr"],
                      "source": a["source"]})
        remaining -= a["value_to_buyer_inr"]

    per_day = bidder.p_late * tender.delay_cost_per_day_inr
    if remaining > 0 and per_day > 0 and not bidder.delivery_actions:
        # Keep the realistic price room in reserve and let faster delivery cover
        # the rest (capped at the bidder's expected slip). Price covers what's left.
        delivery_needed = remaining - min(remaining, room["realistic_room"]["value"])
        days = min(math.ceil(delivery_needed / per_day), int(bidder.days_late_if_late)) if delivery_needed > 0 else 0
        if days > 0:
            steps.append({"lever": "faster_delivery",
                          "ask": f"Bring delivery forward by {days} days (about {days / 7:.1f} weeks); "
                                 f"main delay driver: {bidder.delay_driver}",
                          "days": days, "value_inr": round(days * per_day, 2)})
            remaining -= days * per_day
    if remaining > 0:
        price_part = remaining
        steps.append({"lever": "price_cut",
                      "ask": f"Reduce price by {fmt_inr(price_part)} "
                             f"({pct(price_part, bidder.quoted_total_inr):.2f}%)",
                      "value_inr": round(price_part, 2)})
        remaining -= price_part

    price_asked = sum(s["value_inr"] for s in steps if s["lever"] == "price_cut")
    realistic = price_asked <= room["realistic_room"]["value"] + 1  # +1 rupee rounding
    return {
        "steps": steps,
        "total_value_inr": round(sum(s["value_inr"] for s in steps), 2),
        "beats_winner_by_inr": round(sum(s["value_inr"] for s in steps) - gap_to_win + WIN_MARGIN_INR, 2),
        "feasibility": "realistic" if realistic else "stretch",
    }


def compute_deals(tender, bidders, benchmarks, past_tenders):
    """Rank bidders by risk-adjusted cost and work out a break-even deal for each."""
    eligible = [b for b in bidders if b.prequal_passed]
    excluded = [b for b in bidders if not b.prequal_passed]

    costs = {b.bidder_id: risk_adjusted_cost(b, tender) for b in bidders}
    rooms = {b.bidder_id: estimate_room(b, eligible, benchmarks, past_tenders) for b in eligible}
    ranking = sorted(eligible, key=lambda b: costs[b.bidder_id]["total_inr"])

    result = {
        "tender_id": tender.tender_id,
        "data_is_synthetic": tender.data_is_synthetic,
        "status": "ranked",
        "status_reason": "",
        "ranking": [],
        "deals": {},
        "excluded": [{"bidder_id": b.bidder_id, "reason": "Failed pre-qualification", "deal": None}
                     for b in excluded],
    }
    for i, b in enumerate(ranking, start=1):
        result["ranking"].append({
            "rank": i, "bidder_id": b.bidder_id, "name": b.name,
            "quoted_total_inr": round(b.quoted_total_inr, 2),
            "risk_adjusted_cost_inr": round(costs[b.bidder_id]["total_inr"], 2),
            "parts": costs[b.bidder_id]["parts"],
            "reliability_score": b.reliability_score,
            "collusion_flag": bool(b.collusion_group),
        })

    if len(ranking) == 0:
        result.update(status="needs_human_review", status_reason="No eligible bids")
        return result
    if len(ranking) == 1:
        result.update(status="needs_human_review",
                      status_reason="Single eligible bid: no competition to negotiate against, consider re-tendering")
        result["deals"][ranking[0].bidder_id] = {"role": "only_bidder", "room": rooms[ranking[0].bidder_id]}
        return result

    # The winner is the best bid WITHOUT a collusion flag. A flagged bid can still rank higher:
    # it is shown, held, and never used to pressure the clean bidders (team decision, 8 Dec).
    clean = [b for b in ranking if not b.collusion_group]
    winner = clean[0] if clean else ranking[0]
    w_cost = costs[winner.bidder_id]["total_inr"]
    held_ahead = ranking[:ranking.index(winner)]
    others = [b for b in ranking if b is not winner]
    trailing = [b for b in others if b not in held_ahead]
    runner_up_cost = costs[trailing[0].bidder_id]["total_inr"] if trailing else w_cost
    nearest = min(others, key=lambda b: abs(costs[b.bidder_id]["total_inr"] - w_cost))
    nearest_gap = abs(costs[nearest.bidder_id]["total_inr"] - w_cost)
    reasons = []
    if held_ahead:
        reasons.append(", ".join(b.bidder_id for b in held_ahead) + " ranks above " + winner.bidder_id
                       + " but is collusion-flagged and held; " + winner.bidder_id
                       + " is treated as the winner until a human clears the flag")
    band = noise_band(winner, nearest, tender)
    result["closest_pair"] = {"bidders": [winner.bidder_id, nearest.bidder_id],
                              "gap_inr": round(nearest_gap, 2), "noise_band_inr": round(band, 2),
                              "statistical_tie": nearest_gap <= band}
    if nearest_gap <= band:
        reasons.append(f"{winner.bidder_id} and {nearest.bidder_id} are a statistical tie: their gap is smaller "
                       f"than the delivery simulation's error (+/- {fmt_inr(band)})")
    elif pct(nearest_gap, w_cost) < TOO_CLOSE_PCT:
        reasons.append(f"{winner.bidder_id} and {nearest.bidder_id} within {TOO_CLOSE_PCT:.0f}% after risk "
                       f"adjustment: too close to call")
    if reasons:
        result.update(status="needs_human_review", status_reason="; ".join(reasons))
    if any(b.collusion_group for b in ranking):
        groups = sorted({b.collusion_group for b in ranking if b.collusion_group})
        result["collusion_warning"] = (
            "Signs of coordination between some bidders (collusion check). Deals for those bidders are "
            "withheld until a human reviews the evidence. This is a flag, not an accusation."
        )
        result["collusion_groups"] = groups

    # --- Deals for every non-winning bidder -------------------------------
    for b in held_ahead:
        ahead_by = w_cost - costs[b.bidder_id]["total_inr"]
        result["deals"][b.bidder_id] = {
            "role": "held_above_winner",
            "status": "withheld",
            "status_reason": f"Collusion flag: {b.collusion_note}",
            "ahead_of_winner_inr": round(ahead_by, 2),
            "ahead_text": ((f"Ranks {fmt_inr(ahead_by)} ahead of {winner.bidder_id} on risk-adjusted cost"
                            if ahead_by > noise_band(b, winner, tender) else
                            f"Level with {winner.bidder_id} within simulation error")
                           + f". If a human clears the flag, re-run the deals with {b.bidder_id} included."),
            "room": rooms[b.bidder_id],
        }

    for b in trailing:
        behind = costs[b.bidder_id]["total_inr"] - w_cost
        gap = behind + WIN_MARGIN_INR   # what must change for this bidder to win
        room = rooms[b.bidder_id]
        price = _lever_price(gap, b, room)
        gaps = _lever_gaps(gap, b)
        delivery = _lever_delivery(gap, b, tender)
        actions = _delivery_actions(gap, b, tender)
        combined = _combined_deal(gap, b, tender, room)

        any_lever_works = (price["feasibility"] in ("realistic", "stretch")
                           or any(g["wins_alone"] for g in gaps)
                           or delivery.get("feasibility") in ("realistic", "stretch")
                           or any(a["wins_alone"] for a in actions))
        if b.collusion_group:
            status, reason = "withheld", f"Collusion flag: {b.collusion_note}"
        elif price["feasibility"] == "unrealistic" and not any_lever_works and combined["feasibility"] != "realistic":
            status, reason = "no_realistic_deal", price["why"]
        elif not any_lever_works and combined["feasibility"] != "realistic":
            status, reason = "no_realistic_deal", "No single lever or realistic combination closes the gap"
        else:
            status, reason = "deal_available", ""

        result["deals"][b.bidder_id] = {
            "role": "challenger",
            "status": status,
            "status_reason": reason,
            "behind_winner_inr": round(behind, 2),
            "gap_to_win_inr": round(gap, 2),
            "gap_to_win_text": (f"{fmt_inr(behind)} behind {winner.bidder_id} on risk-adjusted cost; "
                                f"needs {fmt_inr(gap)} of improvement to win by {fmt_inr(WIN_MARGIN_INR)}"),
            "room": room,
            "levers": {"price": price, "scope_gaps": gaps, "delivery": delivery,
                       "delivery_actions": actions},
            "delivery_notes": b.delivery_notes,
            "recommended_deal": combined,
            "delay_cost_break_even": delay_cost_break_even(b, winner),
        }

    # --- What to ask the winner -------------------------------------------
    # The ask is the SMALLER of two numbers, each traceable to its source:
    #   threat  = how much the best unflagged rival's RECOMMENDED deal (the one its email
    #             actually asks for) would beat the winner by
    #   history = the drop this winner usually gives in negotiation (blended with the market
    #             average when its own history is thin)
    # capped at the winner's realistic room. "No more than the competition justifies, and no
    # more than the supplier usually gives." A suspected cartel is never counted as a threat.
    w_room = rooms[winner.bidder_id]
    history = w_room["methods"]["history"]["value"]
    threat, threat_id = 0.0, None
    for b in trailing:
        if b.collusion_group:
            continue
        deal = result["deals"].get(b.bidder_id, {}).get("recommended_deal") or {}
        if deal.get("feasibility") != "realistic":
            continue
        beats = deal.get("beats_winner_by_inr") or 0.0
        if beats > threat:
            threat, threat_id = beats, b.bidder_id
    if threat_id is not None:
        ask = min(threat, history, w_room["realistic_room"]["value"])
        basis = (f"{threat_id}'s recommended deal would beat the winner by {fmt_inr(threat)}; this supplier "
                 f"usually gives about {fmt_inr(history)}. Ask for the smaller, within its realistic room.")
        ask_basis = {"rule": "min(threat, history, realistic room)", "threat_inr": round(threat, 2),
                     "threat_from": threat_id, "history_inr": round(history, 2),
                     "realistic_room_inr": round(w_room["realistic_room"]["value"], 2)}
    else:
        ask = min(history, w_room["realistic_room"]["value"])
        basis = "No unflagged rival has a realistic deal that beats the winner: ask for the drop this supplier usually gives."
        ask_basis = {"rule": "min(history, realistic room)", "threat_inr": 0.0, "threat_from": None,
                     "history_inr": round(history, 2),
                     "realistic_room_inr": round(w_room["realistic_room"]["value"], 2)}
    result["deals"][winner.bidder_id] = {
        "role": "winner",
        "status": "deal_available" if not winner.collusion_group else "withheld",
        "room": w_room,
        "suggested_ask_inr": round(ask, 2),
        "suggested_ask_text": f"Best-and-final: ask for {fmt_inr(ask)} "
                              f"({pct(ask, winner.quoted_total_inr):.2f}%) off the quote",
        "basis": basis,
        "ask_basis": ask_basis,
        "lead_over_runner_up_inr": round(runner_up_cost - w_cost, 2),
    }
    result["winner"] = winner.bidder_id
    result["held_above_winner"] = [b.bidder_id for b in held_ahead]
    for row in result["ranking"]:
        row["held_above_winner"] = row["bidder_id"] in result["held_above_winner"]
    result["conditions_of_award"] = {
        b.bidder_id: [g.description for g in _must_fix(b)] for b in ranking if _must_fix(b)}
    for b_id, conds in result["conditions_of_award"].items():
        result["deals"][b_id]["conditions_of_award"] = conds
    return result
