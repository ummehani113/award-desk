"""
Readable demo of the bid intelligence agent on the synthetic data centre tender.

    python demo.py
    python demo.py --agent-inputs ../negotiation-agent/data/agent_inputs.json
        also writes output/agent_inputs.json for the negotiation agent with this agent's fields
"""

import argparse
import json
import os

from bid_intelligence_agent.agent import BidIntelligenceAgent, update_agent_inputs
from award_common import fmt_inr

HERE = os.path.dirname(os.path.abspath(__file__))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=os.path.join(HERE, "data"))
    ap.add_argument("--agent-inputs", help="path to the negotiation agent's agent_inputs.json")
    a = ap.parse_args()

    report = BidIntelligenceAgent(a.data).run()
    print(f"\nTender {report['tender_id']}: {report['package']}\n")
    for b in report["ranking_by_expected_leveled_total"]:
        r = report["bidders"][b]
        lv = r["leveled_total_inr"]
        print(f"=== Bidder {b} " + "=" * 52)
        print(f"Quoted {fmt_inr(r['quoted_total_inr'])}  ->  leveled {fmt_inr(lv['low'])} / "
              f"{fmt_inr(lv['expected'])} / {fmt_inr(lv['high'])}  (low / expected / high)")
        t = r["commercial_terms"]
        print(f"Terms: GST {t['gst_basis']}, freight {t['freight_basis']}, validity {t['validity_days']} days"
              + (f", price variation on {', '.join(t['escalation_items'])}" if t["escalation_items"] else ""))
        for adj in r["adjustments"]:
            print(f"  + {adj['what']}: {fmt_inr(adj['amount']['value'])} [{adj['amount']['confidence']}]")
        for d in t["deviations"] + t["conflicts"]:
            print(f"  ! {d}")
        for i in r["issues"]:
            print(f"  ! {i}")
        for row in r["price_check"]:
            for f in row["flags"]:
                print(f"  $ {row['item_id']}: {f}")
        for u in r["unpriced"]:
            print(f"  ? {u}")
        if r["collusion_group"]:
            print(f"  COLLUSION FLAG: {r['collusion_note']}")
        pq = r["prequal"]
        if pq["prequal_passed"] is False:
            print("  PRE-QUALIFICATION FAILED: " + "; ".join(c["detail"] for c in pq["checks"] if not c["passed"]))
        print(f"  Confidence {r['confidence']}; human review: {'yes' if r['needs_human_review'] else 'no'}\n")

    for b, why in report.get("not_ranked", {}).items():
        print(f"=== Bidder {b}: NOT RANKED, {why}\n")
    c = report["citations"]
    print(f"Citations checked: {c['citations_accepted']} accepted, {c['citations_rejected']} rejected")
    os.makedirs(os.path.join(HERE, "output"), exist_ok=True)
    with open(os.path.join(HERE, "output", "bid_intelligence_report.json"), "w", encoding="utf-8") as f:
        json.dump(report, f, indent=1, default=str)
    with open(os.path.join(HERE, "output", "negotiation_inputs.json"), "w", encoding="utf-8") as f:
        json.dump(report["negotiation_inputs"], f, indent=1)
    print("Saved output/bid_intelligence_report.json and output/negotiation_inputs.json")
    if a.agent_inputs:
        update_agent_inputs(a.agent_inputs, os.path.join(HERE, "output", "agent_inputs.json"), report)
        print("Wrote output/agent_inputs.json: the negotiation agent's inputs with this agent's fields")


if __name__ == "__main__":
    main()
