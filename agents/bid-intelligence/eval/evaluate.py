"""
Does the agent find the planted traps, without inventing any?

    python eval/evaluate.py

Three scenarios. The agent reads only the tender pack; this script then opens
each answer_key.json and compares, trap by trap:

    main      the demo (the negotiation agent's numbers)
    swapped   traps moved to other bidders, clauses reworded, table layouts changed
    clean     honest bids, no traps: every finding here is a false alarm

Scores: precision (of what it flagged, how much was real), recall (of what was
planted, how much it found), false alarms on the clean scenario, and citation
checks (accepted / rejected).
"""

import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from bid_intelligence_agent.agent import BidIntelligenceAgent  # noqa: E402

SCENARIOS = {
    "main": (os.path.join(ROOT, "data"), os.path.join(ROOT, "eval", "answer_key.json"), None),
    "swapped": (os.path.join(ROOT, "eval", "scenario_swapped", "data"),
                os.path.join(ROOT, "eval", "scenario_swapped", "answer_key.json"), ("swapped", 7)),
    "clean": (os.path.join(ROOT, "eval", "scenario_clean", "data"),
              os.path.join(ROOT, "eval", "scenario_clean", "answer_key.json"), ("clean", 11)),
}


def ensure(name):
    data, key, gen = SCENARIOS[name]
    if gen and not os.path.exists(key):
        subprocess.run([sys.executable, os.path.join(ROOT, "data", "generate_tender_pack.py"), "--scenario", gen[0],
                        "--seed", str(gen[1]), "--out", data, "--truth-out", os.path.dirname(key)], check=True)


def facts_from_key(k):
    f = set()
    for cat in ("missing_items", "exclusion_clause_items", "arithmetic_errors", "unit_conversions", "abnormally_low"):
        for b, items in k[cat].items():
            f |= {(cat, b, i) for i in items}
    for cat in ("freight_ex_works", "gst_extra", "escalation", "short_validity", "prequal_fail"):
        f |= {(cat, b, "") for b in k[cat]}
    f |= {("collusion_group", "-".join(sorted(g)), "") for g in k["collusion_groups"]}
    return f


def facts_from_report(r, min_validity):
    f = set()
    for b, x in r["bidders"].items():
        t = x["commercial_terms"]
        f |= {("missing_items", b, i) for i in x["missing_items"]}
        f |= {("exclusion_clause_items", b, i) for i in t["excluded_items"]}
        f |= {("arithmetic_errors", b, l["item_id"]) for l in x["line_items"] if "arithmetic_error" in l}
        f |= {("unit_conversions", b, l["item_id"]) for l in x["line_items"] if "unit_conversion" in l}
        f |= {("abnormally_low", b, row["item_id"]) for row in x["price_check"]
              if any("abnormally low" in fl for fl in row["flags"])}
        if t["freight_basis"] == "ex-works":
            f.add(("freight_ex_works", b, ""))
        if t["gst_basis"] == "extra":
            f.add(("gst_extra", b, ""))
        if t["escalation_items"]:
            f.add(("escalation", b, ""))
        if t["validity_days"] is not None and t["validity_days"] < min_validity:
            f.add(("short_validity", b, ""))
        if x["prequal_passed"] is False:
            f.add(("prequal_fail", b, ""))
    f |= {("collusion_group", "-".join(sorted(g)), "") for g in r["collusion_screen"]["groups"]}
    return f


def main():
    results, total_tp, total_fp, total_fn = {}, 0, 0, 0
    for name in SCENARIOS:
        ensure(name)
        data, key_path, _ = SCENARIOS[name]
        key = json.load(open(key_path, encoding="utf-8"))
        agent = BidIntelligenceAgent(data)
        r = agent.run()
        truth = facts_from_key(key)
        found = facts_from_report(r, agent.pack.tender["requirements"]["min_validity_days"])
        tp, fp, fn = truth & found, found - truth, truth - found
        total_tp, total_fp, total_fn = total_tp + len(tp), total_fp + len(fp), total_fn + len(fn)
        cit = r["citations"]
        print(f"\n=== {name}: {len(truth)} planted, {len(found)} flagged")
        for f in sorted(tp):
            print(f"  [FOUND]       {f[0]:24s} {f[1]:5s} {f[2]}")
        for f in sorted(fn):
            print(f"  [MISSED]      {f[0]:24s} {f[1]:5s} {f[2]}")
        for f in sorted(fp):
            print(f"  [FALSE ALARM] {f[0]:24s} {f[1]:5s} {f[2]}")
        print(f"  citations: {cit['citations_accepted']} accepted, {cit['citations_rejected']} rejected")
        results[name] = {"planted": len(truth), "found": len(tp), "missed": sorted(map(list, fn)),
                         "false_alarms": sorted(map(list, fp)), "citations": {k: cit[k] for k in
                                                                              ("citations_accepted",
                                                                               "citations_rejected")}}
    from bid_intelligence_agent.terms import classify
    held = json.load(open(os.path.join(ROOT, "eval", "heldout_clauses.json"), encoding="utf-8"))
    print("\n=== Clause wordings NOT used by the generator (eval/heldout_clauses.json)")
    results["heldout_clauses"] = {}
    for split in ("dev", "test"):
        got = [classify(c)[0] for c, _ in held[split]]
        exp = [e for _, e in held[split]]
        ok = sum(g == e for g, e in zip(got, exp))
        human = sum(g == "other" for g in got)
        wrong = len(exp) - ok - human
        print(f"  {split}: {ok}/{len(exp)} correct, {human} sent to a human, {wrong} wrong label"
              + ("   (dev = used to improve the rules)" if split == "dev" else "   (test = frozen, never tuned on)"))
        results["heldout_clauses"][split] = {"correct": ok, "to_human": human, "wrong": wrong, "n": len(exp)}
    print("  Before the rules were improved: dev 2/12, test 5/12 (1 wrong label in each)")

    precision = total_tp / max(1, total_tp + total_fp)
    recall = total_tp / max(1, total_tp + total_fn)
    print(f"\nOverall: precision {precision:.0%}, recall {recall:.0%} "
          f"({total_tp} found, {total_fn} missed, {total_fp} false alarms)")
    results["overall"] = {"precision": precision, "recall": recall}
    with open(os.path.join(ROOT, "eval", "results.json"), "w", encoding="utf-8") as f:
        json.dump(results, f, indent=1)
    print("Saved eval/results.json")
    return 0 if total_fn == 0 and total_fp == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
