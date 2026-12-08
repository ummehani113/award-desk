"""
Readable demo of the delivery risk agent on the synthetic data centre tender.

    python demo.py                                   # print + save output/delivery_risk_report.json
    python demo.py --runs 20000                      # more simulation runs
    python demo.py --agent-inputs ../negotiation-agent/data/agent_inputs.json
                                                     # also write output/agent_inputs.json for the
                                                     # negotiation agent, with real delivery values
"""

import argparse
import json
import os

from delivery_risk_agent.agent import DeliveryRiskAgent, update_agent_inputs
from delivery_risk_agent.money import fmt_inr

HERE = os.path.dirname(os.path.abspath(__file__))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=os.path.join(HERE, "data"))
    ap.add_argument("--runs", type=int, default=10_000)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--no-checks", action="store_true", help="skip the sensitivity checks")
    ap.add_argument("--agent-inputs", help="path to the negotiation agent's agent_inputs.json")
    a = ap.parse_args()

    agent = DeliveryRiskAgent(a.data, n=a.runs, seed=a.seed)
    report = agent.run(with_checks=not a.no_checks)
    if "error" in report:
        print(report["error"])
        return

    s = report["schedule"]
    print(f"\nTender {report['tender_id']}: {report['package']}")
    print(f"PO {report['po_date']}, planned finish {s['planned_finish']} ({s['final_milestone']})")
    print(f"Critical path: {' -> '.join(s['critical_path'])}")
    print(f"Delay cost: {fmt_inr(report['delay_cost_per_day_inr'])} per day. {report['runs']:,} runs per bidder.\n")

    for b, r in report["bidders"].items():
        rel = r["reliability"]
        print(f"=== Bidder {b} " + "=" * 50)
        print(f"Reliability {rel['overall']['on_time']['value']:.0%} "
              f"(90% range {rel['overall']['range_90'][0]:.0%}-{rel['overall']['range_90'][1]:.0%}, "
              f"{rel['overall']['n_orders']} orders); "
              + ", ".join(f"{k} {v['on_time']['value']:.0%}" for k, v in rel["by_season"].items()))
        print(f"P(project late) {r['p_late']['value']:.0%}, average slip when late "
              f"{r['days_late_if_late']['value']:.1f} days, P80 slip {r['slip_p80_days']} days")
        print(f"Expected delay cost {fmt_inr(r['expected_delay_cost_inr']['value'])}")
        print(f"Driver: {r['delay_driver']}")
        for it in r["item_risks"]:
            if it.get("p_arrive_late") and (it["p_arrive_late"] >= 0.1 or it["p_causes_slip"] >= 0.05):
                print(f"  {it['item_id']} {it['item'][:34]:34s} arrives late {it['p_arrive_late']:.0%}, "
                      f"delays project {it['p_causes_slip']:.0%}, spare time {it['float_days']:g} d "
                      f"-> {it['verdict']}")
        for f in r["flags"]:
            print(f"  FLAG {f}")
        for act in r["actions"]:
            if act["lever"] == "none":
                print(f"  ACTION {act['item_id']}: {act['advice']}")
            else:
                print(f"  ACTION {act['ask']}: saves {act['expected_slip_days_saved']:.1f} slip days, "
                      f"net {fmt_inr(act['net_value_inr']['value'])}"
                      + ("" if act["worth_it"] else " (not worth it)"))
        print(f"  Confidence {r['confidence']}: " + "; ".join(r["confidence_reasons"]) + "\n")

    dep = report["sensitivity"]["bidders_whose_ranking_depends_on"] if report["sensitivity"] else {}
    print("Sensitivity: " + ("ranking stable when each factor is halved or doubled" if not dep else
                             "; ".join(f"{b} depends on {', '.join(v)}" for b, v in dep.items())))

    cold = agent.reliability("E")
    print(f"\nCold start, new supplier E: {cold['overall']['on_time']['value']:.0%} "
          f"(90% range {cold['overall']['range_90'][0]:.0%}-{cold['overall']['range_90'][1]:.0%}). "
          f"{cold['cold_start']}")

    os.makedirs(os.path.join(HERE, "output"), exist_ok=True)
    out = os.path.join(HERE, "output", "delivery_risk_report.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=1, default=str)
    with open(os.path.join(HERE, "output", "negotiation_inputs.json"), "w", encoding="utf-8") as f:
        json.dump(report["negotiation_inputs"], f, indent=1)
    print(f"\nSaved {out} and output/negotiation_inputs.json")
    if a.agent_inputs:
        dst = os.path.join(HERE, "output", "agent_inputs.json")
        update_agent_inputs(a.agent_inputs, dst, report)
        print(f"Wrote {dst}: the negotiation agent's inputs with real delivery values")


if __name__ == "__main__":
    main()
