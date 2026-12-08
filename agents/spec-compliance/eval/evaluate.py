"""
Does the agent find the planted deviations, without inventing any?

    python eval/evaluate.py

Three scenarios (the agent reads only the documents; this script then opens
each answer_key.json):
    main      the demo
    swapped   deviations moved to other bidders, other parameter names and units
    clean     every submittal complies: anything flagged is a false alarm

Plus the frozen parameter-name test: datasheet names the generator never uses,
written before the matching vocabulary existed.
"""

import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "data"))

from generate_spec_pack import GOOD, SPEC                      # noqa: E402  (eval only)
from spec_compliance_agent.agent import SpecComplianceAgent    # noqa: E402
from spec_compliance_agent.params import match_param            # noqa: E402
from spec_compliance_agent.requirements import parse_requirement  # noqa: E402

SCENARIOS = {
    "main": (os.path.join(ROOT, "data"), os.path.join(ROOT, "eval", "answer_key.json"), None),
    "swapped": (os.path.join(ROOT, "eval", "scenario_swapped", "data"),
                os.path.join(ROOT, "eval", "scenario_swapped", "answer_key.json"), ("swapped", 7)),
    "clean": (os.path.join(ROOT, "eval", "scenario_clean", "data"),
              os.path.join(ROOT, "eval", "scenario_clean", "answer_key.json"), ("clean", 11)),
}
NAME = {(i, k): p for i, v in SPEC.items() for k, p, *_ in v[3]}


def ensure(name):
    data, key, gen = SCENARIOS[name]
    if gen and not os.path.exists(key):
        subprocess.run([sys.executable, os.path.join(ROOT, "data", "generate_spec_pack.py"), "--scenario", gen[0],
                        "--seed", str(gen[1]), "--out", data, "--truth-out", os.path.dirname(key)], check=True)


def facts_from_report(agent):
    f = set()
    for b in agent.pack.bid_lines:
        for item in agent.pack.boq:
            c = agent.check(b, item)
            if "skipped" in c:
                continue
            if c["datasheet"] is None:
                f.add((b, item, "*", "missing_submittal"))
                continue
            for r in c["results"]:
                req = next(x for x in agent.item_requirements(item) if x["parameter"] == r["parameter"])
                if r["status"] == "deviates":
                    f.add((b, item, r["parameter"], "deviates"))
                if "conflict" in r:
                    f.add((b, item, r["parameter"], "conflicting"))
                if r["status"] == "not_checkable" and req["rule"]["op"] != "not_checkable":
                    f.add((b, item, r["parameter"], "not_checkable"))
                if r["status"] == "missing":
                    f.add((b, item, r["parameter"], "missing"))
    return f


def heldout():
    held = json.load(open(os.path.join(ROOT, "eval", "heldout_param_names.json"), encoding="utf-8"))
    spec_unit = {(i, k): u for i, v in SPEC.items() for k, p, r, u, md in v[3]}
    out = {}
    for split in ("dev", "test"):
        ok = none = wrong = 0
        for item, name, key in held[split]:
            unit = GOOD[(item, key)][0][1] if (item, key) in GOOD else spec_unit[(item, key)]
            reqs = [{"parameter": p, "rule": parse_requirement(r, u)} for _, p, r, u, _ in SPEC[item][3]]
            r, _, _ = match_param(name, unit, reqs)
            if r is None:
                none += 1
            elif r["parameter"] == NAME[(item, key)]:
                ok += 1
            else:
                wrong += 1
        out[split] = {"correct": ok, "to_human": none, "wrong": wrong, "n": len(held[split])}
    return out


def main():
    results, tp_all, fp_all, fn_all = {}, 0, 0, 0
    for name in SCENARIOS:
        ensure(name)
        data, key_path, _ = SCENARIOS[name]
        key = json.load(open(key_path, encoding="utf-8"))
        truth = {(f["bidder"], f["item_id"], "*" if f["param"] == "*" else NAME[(f["item_id"], f["param"])], f["status"])
                 for f in key["findings"]}
        agent = SpecComplianceAgent(data)
        rep = agent.run()                      # citations counted on this single pass
        found = facts_from_report(agent)
        tp, fp, fn = truth & found, found - truth, truth - found
        tp_all, fp_all, fn_all = tp_all + len(tp), fp_all + len(fp), fn_all + len(fn)
        print(f"\n=== {name}: {len(truth)} planted, {len(found)} flagged")
        for tag, s in (("FOUND", tp), ("MISSED", fn), ("FALSE ALARM", fp)):
            for f in sorted(s):
                print(f"  [{tag}] {f[0]} {f[1]} {f[2]}: {f[3]}")
        cit = rep["citations"]
        print(f"  citations: {cit['citations_accepted']} accepted, {cit['citations_rejected']} rejected")
        results[name] = {"planted": len(truth), "found": len(tp), "missed": sorted(map(list, fn)),
                         "false_alarms": sorted(map(list, fp)),
                         "citations": {k: cit[k] for k in ("citations_accepted", "citations_rejected")}}
    h = heldout()
    print("\n=== Datasheet parameter names NOT used by the generator (eval/heldout_param_names.json)")
    for split, v in h.items():
        print(f"  {split}: {v['correct']}/{v['n']} matched correctly, {v['to_human']} sent to a human, "
              f"{v['wrong']} wrong" + ("   (dev = used to build the synonym list)" if split == "dev"
                                       else "   (test = frozen, never tuned on)"))
    print("  Before the synonym list (text similarity + unit check only): dev 6/12, test 9/12, 0 wrong")
    results["heldout_param_names"] = h
    precision, recall = tp_all / max(1, tp_all + fp_all), tp_all / max(1, tp_all + fn_all)
    print(f"\nOverall: precision {precision:.0%}, recall {recall:.0%} "
          f"({tp_all} found, {fn_all} missed, {fp_all} false alarms)")
    results["overall"] = {"precision": precision, "recall": recall}
    with open(os.path.join(ROOT, "eval", "results.json"), "w", encoding="utf-8") as f:
        json.dump(results, f, indent=1)
    print("Saved eval/results.json")
    return 0 if fn_all == 0 and fp_all == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
