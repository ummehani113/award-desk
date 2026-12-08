"""
Does the agent find the hidden stories, and are its probabilities honest?

    python eval/evaluate.py

For two scenarios (the demo, and a second one with a new seed and the stories
SWAPPED between suppliers), the agent runs on the CSV files only. Then this
script, and only this script, opens hidden_truth.json and checks:

  1. Story checks   did it find each supplier's real problem?
  2. Calibration    "reality" = 5,000 deliveries simulated from the TRUE supplier
                    behaviour (different random numbers). Brier score of the
                    agent's p_late against those outcomes (0 = perfect, lower is better),
                    compared with a naive 50% guess and, for the demo scenario,
                    the placeholder values in the negotiation agent's agent_inputs.json.

Passing on the swapped scenario is the proof that nothing is hard-coded.
"""

import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from delivery_risk_agent.agent import DeliveryRiskAgent          # noqa: E402
from delivery_risk_agent.impact import simulate_bidder, LATE_THRESHOLD_DAYS  # noqa: E402
from delivery_risk_agent.reliability import TruthModel          # noqa: E402

EVAL = os.path.join(ROOT, "eval")
SCENARIOS = {
    "main (demo)": (os.path.join(ROOT, "data"), os.path.join(EVAL, "hidden_truth.json")),
    "swapped (seed 7)": (os.path.join(EVAL, "scenario_swapped", "data"),
                         os.path.join(EVAL, "scenario_swapped", "hidden_truth.json")),
}
PLACEHOLDER_P_LATE = {"A": 0.50, "B": 0.85, "C": 0.10, "D": 0.45}   # stubs in negotiation agent_inputs.json
RUNS, REALITY_RUNS = 10_000, 5_000


def ensure_swapped():
    data, truth = SCENARIOS["swapped (seed 7)"]
    if not os.path.exists(truth):
        subprocess.run([sys.executable, os.path.join(ROOT, "data", "generate_synthetic_data.py"),
                        "--scenario", "swapped", "--seed", "7", "--out", data,
                        "--truth-out", os.path.dirname(truth)], check=True)


def story_checks(report, agent, truth):
    results = []
    bidders = report["bidders"]
    for b, exp in truth["expected_findings"].items():
        r = bidders[b]
        story = truth["stories"][b]
        if story == "q1_steel_queue":
            m = agent.model
            q1 = m.figure(b, "Jan-Mar", "steel")["on_time"]["value"]
            rest = m.figure(b, "rest of year", "steel")["on_time"]["value"]
            results += [
                (b, story, "driver is rebar (I01) via supplier slip",
                 "(I01)" in r["delay_driver"] and "supplier slip" in r["delay_driver"]),
                (b, story, f"Jan-Mar steel on-time ({q1:.0%}) below rest of year ({rest:.0%})", q1 < rest - 0.1),
                (b, story, "suggests ordering rebar earlier", any(x["lever"] == "L01" and x["item_id"] == "I01"
                                                                   for x in r["actions"])),
            ]
        elif story == "imported_engine":
            causes = r["slip_days_by_cause"]
            port_customs = sum(v for k, v in causes.items() if "port" in k.lower() or "customs" in k.lower())
            results += [
                (b, story, "driver is generators (I06)", "(I06)" in r["delay_driver"]),
                (b, story, f"port + customs share of slip days {port_customs:.0%} (>= 30%)", port_customs >= 0.3),
                (b, story, "flags optimistic UPS quote (I07)", any("optimistic_quote: I07" in f for f in r["flags"])),
                (b, story, "suggests air-freight", any(x["lever"] == "L02" for x in r["actions"])),
            ]
        elif story == "north_route":
            trays = next(i for i in r["item_risks"] if i["item_id"] == "I09")
            results += [
                (b, story, f"trays often late ({trays['p_arrive_late']:.0%}) but harmless "
                           f"({trays['p_causes_slip']:.0%} cause a slip)",
                 trays["p_arrive_late"] >= 0.3 and trays["p_causes_slip"] <= 0.02),
                (b, story, "no paid action for trays", all(x["lever"] == "none" for x in r["actions"]
                                                            if x["item_id"] == "I09")),
            ]
        else:
            lowest = min(bidders, key=lambda x: bidders[x]["p_late"]["value"])
            results.append((b, story, f"lowest P(late) (lowest is {lowest})", lowest == b))
    return results


def calibration(agent, report, truth, use_placeholder):
    truth_model = TruthModel(truth)
    rows = []
    for b in agent.ctx.bidders:
        _, slip, _ = simulate_bidder(agent.ctx, truth_model, agent.timeline, agent.schedule, b,
                                     REALITY_RUNS, seed=12345)
        outcome = (slip > LATE_THRESHOLD_DAYS).astype(float)
        p = report["bidders"][b]["p_late"]["value"]

        def brier(q):
            return float(((q - outcome) ** 2).mean())
        rows.append({
            "bidder": b, "story": truth["stories"][b], "agent_p_late": round(p, 3),
            "true_rate": round(float(outcome.mean()), 3),
            "brier_agent": round(brier(p), 4), "brier_naive_50pct": round(brier(0.5), 4),
            "brier_placeholder": round(brier(PLACEHOLDER_P_LATE[b]), 4) if use_placeholder else None,
        })
    return rows


def main():
    ensure_swapped()
    all_out, ok_all = {}, True
    for name, (data, truth_path) in SCENARIOS.items():
        truth = json.load(open(truth_path, encoding="utf-8"))
        agent = DeliveryRiskAgent(data, n=RUNS)
        report = agent.run(with_checks=False)
        checks = story_checks(report, agent, truth)
        cal = calibration(agent, report, truth, use_placeholder=name.startswith("main"))
        print(f"\n=== Scenario: {name}  stories: {truth['stories']}")
        for b, story, what, passed in checks:
            print(f"  [{'PASS' if passed else 'FAIL'}] {b} ({story}): {what}")
            ok_all &= passed
        print("  Calibration (Brier score, lower is better):")
        for r in cal:
            extra = f", placeholder {r['brier_placeholder']}" if r["brier_placeholder"] is not None else ""
            print(f"    {r['bidder']}: agent P(late) {r['agent_p_late']:.2f} vs true rate {r['true_rate']:.2f}"
                  f" | Brier agent {r['brier_agent']}, naive 50% {r['brier_naive_50pct']}{extra}")
        all_out[name] = {"stories": truth["stories"],
                         "checks": [{"bidder": b, "story": s, "check": w, "passed": p} for b, s, w, p in checks],
                         "calibration": cal}
    passed = sum(c["passed"] for v in all_out.values() for c in v["checks"])
    total = sum(len(v["checks"]) for v in all_out.values())
    print(f"\nStory checks passed: {passed}/{total}")
    with open(os.path.join(EVAL, "results.json"), "w", encoding="utf-8") as f:
        json.dump(all_out, f, indent=1)
    print("Saved eval/results.json")
    return 0 if ok_all else 1


if __name__ == "__main__":
    sys.exit(main())
