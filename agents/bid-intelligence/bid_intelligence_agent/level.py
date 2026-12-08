"""
Step 2b. Put every bid on the same basis, as a RANGE, not one number.

    expected = quoted total (sum of qty x rate)
             + missing items at the MEDIAN of other bidders' rates   (benchmark if < 2 others)
             + GST if quoted extra                                   (assumed rate, from tender.json)
             + freight if ex-works                                   (estimate, from tender.json)
    low      = same, with missing items at the LOWEST other rate and half the freight estimate
    high     = same, with missing items at the HIGHEST other rate, 1.5x freight,
               + escalation band on items under a price-variation clause
               + GST / freight if the bid does not say either way

Adjustments that cannot be priced are listed as "unpriced, needs human review".
Every adjustment is a Figure with a source, a confidence and is_estimate=True.

The commercial gaps are also written in the negotiation agent's scope_gaps format.
"""

import statistics

from award_common import Figure, fmt_inr


def _other_rates(item_id, bidder, extractions):
    return [l["unit_rate_inr"] for b, ex in extractions.items() if b != bidder
            for l in ex["lines"] if l["item_id"] == item_id]


def level_bid(bidder, extraction, terms, extractions, pack):
    a = pack.tender.get("assumptions", {})
    if extraction.get("unreadable") or not extraction["lines"]:
        return {"quoted_total_inr": None, "leveled": None, "adjustments": [], "commercial_scope_gaps": [],
                "unpriced": ["No readable price lines: this bid is NOT ranked or priced until a human reads it"]}
    quoted = extraction["totals"]["computed_total_inr"]
    adj, unpriced, gaps = [], [], []
    low = exp = high = quoted

    for item_id in extraction["missing_items"]:
        qty = pack.boq[item_id]["qty"]
        others = _other_rates(item_id, bidder, extractions)
        clause = next((c for c in terms["clauses"] if c["label"] == "exclusion" and item_id in c.get("items", [])),
                      None)
        why = (f"excluded in the bid: \"{clause['text']}\" (p.{clause['page']})" if clause else
               "absent from the price schedule (no line maps to this BOQ item)")
        if len(others) >= 2:
            lo, med, hi = min(others) * qty, statistics.median(others) * qty, max(others) * qty
            src, conf = f"median of {len(others)} other bids' rates x BOQ qty", "medium"
        else:
            m = float(pack.market[item_id]["market_rate_inr"]) if item_id in pack.market else None
            if m is None:
                unpriced.append(f"{item_id} missing and no rate to price it")
                continue
            lo = med = hi = m * qty
            src, conf = "market benchmark x BOQ qty (fewer than 2 other bids)", "low"
        low, exp, high = low + lo, exp + med, high + hi
        name = pack.boq[item_id]["item"]
        adj.append({"what": f"{name} ({item_id}) not quoted: {why}",
                    "amount": Figure(med, "INR", src, conf, note=f"range {fmt_inr(lo)} to {fmt_inr(hi)}").to_dict(),
                    "evidence": clause["evidence"] if clause else None})
        gaps.append({"item_id": item_id, "description": f"{name} not quoted ({'excluded' if clause else 'absent'})",
                     "cost_to_close_inr": round(med, 2),
                     "source": f"Bid intelligence agent: {why}; priced at {src}", "confidence": conf,
                     "gap_type": "commercial"})

    summary = terms["summary"]
    if summary["gst_basis"] == "extra":
        g = quoted * a.get("gst_rate", 0.18)
        low, exp, high = low + g, exp + g, high + g
        c = next(c for c in terms["clauses"] if c["label"] == "gst_extra")
        adj.append({"what": "GST quoted extra", "evidence": c["evidence"],
                    "amount": Figure(g, "INR", f"quoted total x assumed GST {a.get('gst_rate', 0.18):.0%} "
                                     f"({a.get('gst_rate_note', 'assumption')})", "low").to_dict()})
        gaps.append({"item_id": "GST", "description": "GST quoted extra; tender asks for GST-inclusive rates",
                     "cost_to_close_inr": round(g, 2), "source": f"Bid intelligence agent: \"{c['text']}\" "
                     f"(p.{c['page']}); assumed rate", "confidence": "low", "gap_type": "commercial"})
    elif summary["gst_basis"] == "not stated":
        high += quoted * a.get("gst_rate", 0.18)
        unpriced.append("GST basis not stated: added to the high end only; confirm with the bidder")

    if summary["freight_basis"] == "ex-works":
        f = quoted * a.get("freight_pct_of_material", 0.015)
        low, exp, high = low + 0.5 * f, exp + f, high + 1.5 * f
        c = next(c for c in terms["clauses"] if c["label"] == "ex_works")
        adj.append({"what": f"Freight extra (ex-works), found in {c['where']}", "evidence": c["evidence"],
                    "amount": Figure(f, "INR", f"{a.get('freight_pct_of_material', 0.015):.1%} of quoted value "
                                     f"({a.get('freight_note', 'estimate')})", "low",
                                     note="range 0.5x to 1.5x").to_dict()})
        gaps.append({"item_id": "FREIGHT", "description": "Freight to site not included (ex-works)",
                     "cost_to_close_inr": round(f, 2), "source": f"Bid intelligence agent: \"{c['text']}\" "
                     f"({c['where']}); estimated", "confidence": "low", "gap_type": "commercial"})
    elif summary["freight_basis"] == "not stated":
        high += 1.5 * quoted * a.get("freight_pct_of_material", 0.015)
        unpriced.append("Freight basis not stated: added to the high end only; confirm with the bidder")

    if summary["escalation_items"]:
        base = sum(l["amount_computed_inr"] for l in extraction["lines"] if l["item_id"] in summary["escalation_items"])
        e = base * a.get("escalation_band_pct", 0.05)
        high += e
        c = next(c for c in terms["clauses"] if c["label"] == "escalation")
        adj.append({"what": f"Price variation clause on {', '.join(summary['escalation_items'])}: high end only",
                    "evidence": c["evidence"],
                    "amount": Figure(e, "INR", f"{a.get('escalation_band_pct', 0.05):.0%} band on affected lines "
                                     f"({a.get('escalation_note', 'assumption')})", "low").to_dict()})

    for text in summary["unclassified"]:
        unpriced.append(f"Unclassified clause, read by a human: \"{text}\"")

    return {
        "quoted_total_inr": round(quoted, 2),
        "leveled": {"low": round(low, 2), "expected": round(exp, 2), "high": round(high, 2)},
        "adjustments": adj, "unpriced": unpriced, "commercial_scope_gaps": gaps,
    }
