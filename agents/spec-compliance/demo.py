"""
Readable demo of the spec compliance agent on the synthetic data centre tender.

    python demo.py
    python demo.py --agent-inputs ../negotiation-agent/data/agent_inputs.json
        also writes output/agent_inputs.json with the technical scope gaps filled in
"""

import argparse
import json
import os

from spec_compliance_agent.agent import SpecComplianceAgent, update_agent_inputs
from award_common import fmt_inr

HERE = os.path.dirname(os.path.abspath(__file__))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=os.path.join(HERE, "data"))
    ap.add_argument("--agent-inputs", help="path to the negotiation agent's agent_inputs.json")
    a = ap.parse_args()

    report = SpecComplianceAgent(a.data).run()
    print(f"\nSpec: {report['requirements']} checkable rules read from the spec"
          + (f"; problems: {report['spec_problems']}" if report["spec_problems"] else "") + "\n")
    for b, r in report["bidders"].items():
        c = r["counts"]
        print(f"=== Bidder {b} " + "=" * 52)
        print(f"{c['complies']} comply, {c['deviates']} deviate, {c['missing']} missing, "
              f"{c['not_checkable']} not checkable; confidence {r['confidence']}")
        for g in r["technical_scope_gaps"]:
            print(f"  MUST FIX {g['item_id']}: {g['description'].split(': ', 1)[1]}")
            print(f"           cost to close {fmt_inr(g['cost_to_close_inr'])} [{g['confidence']}]; "
                  f"{g['equivalents']['summary']}: "
                  + ", ".join(f"{p['make']} {p['model']} ({p['lead_time_weeks']:g} wk)"
                              for p in g["equivalents"]["compliant"]))
        for m in r["minor_deviations"]:
            print(f"  minor    {m}")
        for m in r["needs_human_review"]:
            print(f"  review   {m}")
        print()
    cit = report["citations"]
    print(f"Citations checked: {cit['citations_accepted']} accepted, {cit['citations_rejected']} rejected")
    os.makedirs(os.path.join(HERE, "output"), exist_ok=True)
    with open(os.path.join(HERE, "output", "spec_compliance_report.json"), "w", encoding="utf-8") as f:
        json.dump(report, f, indent=1, default=str)
    with open(os.path.join(HERE, "output", "negotiation_inputs.json"), "w", encoding="utf-8") as f:
        json.dump(report["negotiation_inputs"], f, indent=1)
    print("Saved output/spec_compliance_report.json and output/negotiation_inputs.json")
    if a.agent_inputs:
        update_agent_inputs(a.agent_inputs, os.path.join(HERE, "output", "agent_inputs.json"), report)
        print("Wrote output/agent_inputs.json with the technical scope gaps")


if __name__ == "__main__":
    main()
