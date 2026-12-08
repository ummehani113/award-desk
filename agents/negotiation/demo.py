"""
Run the negotiation agent on the synthetic data centre tender and print a
readable report. Also saves the full JSON to output/negotiation_report.json.

    python demo.py
    python demo.py --delay-cost 500000      # what if a day of delay cost Rs 5 lakh?
    python demo.py --delivery-report ../delivery-risk/output/delivery_risk_report.json
                                            # add the delivery risk agent's levers (run_award_desk.py does
                                            # this in-process)
"""

import argparse
import json
import os

from negotiation_agent.agent import run_negotiation_demo
from negotiation_agent.money import fmt_inr


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--delay-cost", type=float, default=None, help="Rs per day of delay (default from data)")
    ap.add_argument("--delivery-report", default=None,
                    help="delivery risk agent's delivery_risk_report.json (adds its cause-matched levers)")
    args = ap.parse_args()

    r = run_negotiation_demo(delay_cost_per_day_inr=args.delay_cost, delivery_report=args.delivery_report)

    print("=" * 78)
    print("AWARD DESK - NEGOTIATION AGENT   (SYNTHETIC DATA, FICTIONAL SUPPLIERS)")
    print("=" * 78)
    print(f"Status: {r['status']}  {r['status_reason']}")
    cp = r.get("closest_pair")
    if cp:
        print(f"Closest pair: {cp['bidders'][0]} vs {cp['bidders'][1]}, gap {fmt_inr(cp['gap_inr'])}, "
              f"simulation noise +/- {fmt_inr(cp['noise_band_inr'])}"
              + ("  -> statistical tie" if cp["statistical_tie"] else ""))
    if r.get("collusion_warning"):
        print(f"WARNING: {r['collusion_warning']}")
    print("\nRanking by risk-adjusted cost:")
    print(f"  {'#':<3}{'Bidder':<8}{'Quoted':>18}{'Scope gaps':>16}{'Exp. delay':>16}{'Risk-adjusted':>18}")
    for row in r["ranking"]:
        p = row["parts"]
        flag = ("  [collusion flag, held]" if row.get("held_above_winner") else
                "  [collusion flag]" if row["collusion_flag"] else "")
        print(f"  {row['rank']:<3}{row['bidder_id']:<8}{fmt_inr(row['quoted_total_inr']):>18}"
              f"{fmt_inr(p['scope_gaps']['value']):>16}{fmt_inr(p['expected_delay_cost']['value']):>16}"
              f"{fmt_inr(row['risk_adjusted_cost_inr']):>18}{flag}")

    for bid_id, deal in r["deals"].items():
        print("\n" + "-" * 78)
        room = deal["room"]
        print(f"Bidder {bid_id}  ({deal['role']}, {deal.get('status', '')})")
        print(f"  Estimated room to drop: {fmt_inr(room['realistic_room']['value'])} realistic "
              f"({room['realistic_room']['note']}, confidence {room['realistic_room']['confidence']}), "
              f"{fmt_inr(room['stretch_room']['value'])} stretch")
        for name, m in room["methods"].items():
            print(f"    - {name:<15} {fmt_inr(m['value']):>16}  [{m['confidence']}]  {m['note']}")
        if deal["role"] == "held_above_winner":
            print(f"  {deal['ahead_text']}")
        if deal["role"] == "winner":
            print(f"  {deal['suggested_ask_text']}")
            print(f"  Why: {deal['basis']}")
        elif deal["role"] == "challenger":
            print(f"  {deal['gap_to_win_text']}")
            lv = deal["levers"]
            print(f"  One lever at a time:")
            print(f"    - Price: {lv['price']['ask']}  -> {lv['price']['feasibility']}")
            for g in lv["scope_gaps"]:
                print(f"    - {g['ask']} (worth {fmt_inr(g['value_to_buyer_inr'])})"
                      f"  -> {'wins alone' if g['wins_alone'] else 'not enough alone'}")
            for a in lv.get("delivery_actions", []):
                print(f"    - Delivery agent lever: {a['ask']} (saves {a['days_saved']:g} slip days, "
                      f"worth {fmt_inr(a['value_to_buyer_inr'])})"
                      f"  -> {'wins alone' if a['wins_alone'] else 'not enough alone'}")
            for note in deal.get("delivery_notes", []):
                print(f"    - Delivery agent: {note}")
            if lv["delivery"].get("ask") and not lv.get("delivery_actions"):
                print(f"    - Delivery: {lv['delivery']['ask']}  -> {lv['delivery']['feasibility']}")
            print(f"  Recommended combined deal ({deal['recommended_deal']['feasibility']}):")
            for s in deal["recommended_deal"]["steps"]:
                print(f"    * {s['ask']}  (worth {fmt_inr(s['value_inr'])})")
            print(f"    => beats {r['winner']} by {fmt_inr(deal['recommended_deal']['beats_winner_by_inr'])}")
            if deal.get("delay_cost_break_even"):
                print(f"  Slider: {deal['delay_cost_break_even']['text']}")
            if deal["status_reason"]:
                print(f"  Note: {deal['status_reason']}")

    print("\n" + "=" * 78)
    print("EMAIL DRAFTS (for human review, never sent automatically)")
    for bid_id, e in r["emails"].items():
        print("\n" + "-" * 78)
        if e["email"]:
            print(e["email"])
        else:
            print(f"Bidder {bid_id}: no email ({e['reason']})")

    os.makedirs("output", exist_ok=True)
    with open("output/negotiation_report.json", "w", encoding="utf-8") as f:
        json.dump(r, f, indent=2, ensure_ascii=False)
    print("\nFull JSON report: output/negotiation_report.json")
    print(r["disclaimer"])


if __name__ == "__main__":
    main()
