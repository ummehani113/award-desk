"""
Step 3. Should-cost: is each rate reasonable?

For every line:
    vs market  = rate / market benchmark rate          (market_prices.csv)
    vs peers   = rate / median of the other bidders' rates for the same item

Flags:
    vs market < 0.85   abnormally low: risk of a wrong product, missing scope or corner-cutting
    vs market > 1.15   above market: a negotiation target
    vs peers outside 0.80-1.20 (needs 2+ other bids)

The benchmark table is the same market_prices.csv the negotiation agent reads
for its cost floor, so both agents use one source.
"""

import statistics

LOW, HIGH = 0.85, 1.15
PEER_LOW, PEER_HIGH = 0.80, 1.20


def should_cost(extractions, pack):
    per_bidder = {b: [] for b in extractions}
    items = {}
    for item_id in pack.boq:
        rates = {b: l["unit_rate_inr"] for b, ex in extractions.items() for l in ex["lines"] if l["item_id"] == item_id}
        m = pack.market.get(item_id)
        market = float(m["market_rate_inr"]) if m else None
        items[item_id] = {"item": pack.boq[item_id]["item"], "market_rate_inr": market,
                          "market_source": m["source"] if m else None,
                          "bid_min": min(rates.values()) if rates else None,
                          "bid_median": statistics.median(rates.values()) if rates else None,
                          "bid_max": max(rates.values()) if rates else None}
        for b, r in rates.items():
            others = [v for k, v in rates.items() if k != b]
            row = {"item_id": item_id, "rate": r,
                   "vs_market": round(r / market, 3) if market else None,
                   "vs_peers": round(r / statistics.median(others), 3) if len(others) >= 2 else None}
            flags = []
            if row["vs_market"] is not None and row["vs_market"] < LOW:
                flags.append(f"abnormally low: {row['vs_market']:.0%} of market rate; check scope and product")
            if row["vs_market"] is not None and row["vs_market"] > HIGH:
                flags.append(f"above market: {row['vs_market']:.0%} of market rate; negotiation target")
            if row["vs_peers"] is not None and not PEER_LOW <= row["vs_peers"] <= PEER_HIGH:
                flags.append(f"{row['vs_peers']:.0%} of the other bids' median")
            row["flags"] = flags
            per_bidder[b].append(row)
    return {"items": items, "by_bidder": per_bidder}
