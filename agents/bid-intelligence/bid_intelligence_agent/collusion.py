"""
Step 4a. Collusion screen: do any bids look coordinated?

Evidence between each pair of bidders comes from three independent families:

  BIDS      identical ODD unit rates on the same item (e.g. Rs 1,387.50; round numbers
            like 42,30,000 are ignored because honest bidders round the same way)
            a CONSTANT RATIO between two bids across most lines (a cover bid: D = A x 1.025)
            the same rare word / typo in both bids ("cabel")
            the same PDF author and software
  REGISTRY  shared director, registered address or phone           (supplier_registry.csv)
  HISTORY   rotation: in past tenders where both bid, they take turns winning and the
            loser is always the same small % above the winner      (past_tenders.csv)

Constant-ratio test with a null model (is it just chance?):
    for each pair, r_k = log(rate_B / rate_A) on common items
    "matched" line = within +/- 0.3% of the pair's median ratio
    s = typical spread of r across ALL pairs in this tender (median of the pairs' std devs)
    under independent pricing, P(one line matched) ~ 2 x 0.003 / (s x sqrt(2 pi))
    p-value = P(at least m of k lines matched), binomial.  Signal only if p < 0.001.

Weights: constant ratio 3, identical odd rate 2, shared director/address/phone 2,
rotation 2, typo 1, PDF metadata 1. A pair is flagged when the score is >= 4 AND the
evidence comes from at least 2 families. Flagged pairs are joined into groups
(networkx connected components).

A flag is not an accusation: the group label and every piece of evidence go to a
human, and the negotiation agent holds those bidders' deals until a person clears them.
"""

import math
import re
import statistics
from itertools import combinations

import networkx as nx
from scipy import stats

from award_common import Evidence

DELTA = 0.003
P_MAX = 0.001
WEIGHTS = {"constant_ratio": 3, "identical_odd_rate": 2, "shared_director": 2, "shared_address": 2,
           "shared_phone": 2, "rotation": 2, "shared_rare_word": 1, "same_pdf_metadata": 1}
FAMILY = {"constant_ratio": "bids", "identical_odd_rate": "bids", "shared_rare_word": "bids",
          "same_pdf_metadata": "bids", "shared_director": "registry", "shared_address": "registry",
          "shared_phone": "registry", "rotation": "history"}
FLAG_SCORE, MIN_FAMILIES = 4, 2


def is_odd(rate):
    paise = round(rate * 100) % 100 != 0
    return paise or (rate >= 1000 and round(rate) % 100 != 0)


def _rates(ex):
    return {l["item_id"]: l for l in ex["lines"]}


def _log_ratios(ea, eb):
    ra, rb = _rates(ea), _rates(eb)
    common = sorted(set(ra) & set(rb))
    return common, [math.log(rb[i]["unit_rate_inr"] / ra[i]["unit_rate_inr"]) for i in common]


def _words(ex):
    return {w for l in ex["lines"] for w in re.findall(r"[a-z]{4,}", l["description_as_quoted"].lower())}


def screen(extractions, pack):
    bidders = sorted(extractions)
    spreads = [statistics.pstdev(r) for a, b in combinations(bidders, 2)
               for r in [_log_ratios(extractions[a], extractions[b])[1]] if len(r) >= 3]
    typical = statistics.median(spreads) if spreads else None
    boq_words = {w for r in pack.boq.values() for w in re.findall(r"[a-z]{4,}", r["item"].lower())}
    all_words = {b: _words(extractions[b]) - boq_words for b in bidders}

    pairs = {}
    for a, b in combinations(bidders, 2):
        sig = []
        ra, rb = _rates(extractions[a]), _rates(extractions[b])
        for item in sorted(set(ra) & set(rb)):
            if ra[item]["unit_rate_inr"] == rb[item]["unit_rate_inr"] and is_odd(ra[item]["unit_rate_inr"]):
                sig.append(("identical_odd_rate", f"same odd rate {ra[item]['rate_text']} on {item}",
                            [Evidence(pack.bids[a].name, ra[item]["page"], ra[item]["rate_text"]),
                             Evidence(pack.bids[b].name, rb[item]["page"], rb[item]["rate_text"])]))
        common, r = _log_ratios(extractions[a], extractions[b])
        if len(r) >= 5 and typical:
            med = statistics.median(r)
            m = sum(abs(v - med) <= DELTA for v in r)
            p1 = min(1.0, 2 * DELTA / (typical * math.sqrt(2 * math.pi)))
            pval = float(stats.binom.sf(m - 1, len(r), p1))
            if pval < P_MAX and abs(med) > 0.001:
                hi, lo = (b, a) if med > 0 else (a, b)
                sig.append(("constant_ratio",
                            f"{hi} is {math.exp(abs(med)) - 1:.1%} above {lo} on {m} of {len(r)} lines "
                            f"(chance under independent pricing p = {pval:.1e}; typical spread {typical:.3f})",
                            [Evidence(pack.bids[a].name, ra[i]["page"], ra[i]["rate_text"]) for i in common[:2]]))
        shared = (all_words[a] & all_words[b]) - set().union(*(all_words[c] for c in bidders if c not in (a, b)))
        for w in sorted(shared):
            pa = next(l for l in extractions[a]["lines"] if w in l["description_as_quoted"].lower())
            pb = next(l for l in extractions[b]["lines"] if w in l["description_as_quoted"].lower())
            sig.append(("shared_rare_word", f"both write '{w}', found in no BOQ item and no other bid",
                        [Evidence(pack.bids[a].name, pa["page"], pa["description_as_quoted"]),
                         Evidence(pack.bids[b].name, pb["page"], pb["description_as_quoted"])]))
        ma, mb = pack.bids[a].metadata, pack.bids[b].metadata
        if ma.get("Author") and (ma.get("Author"), ma.get("Creator")) == (mb.get("Author"), mb.get("Creator")):
            sig.append(("same_pdf_metadata", f"both PDFs: author '{ma.get('Author')}', software "
                                             f"'{ma.get('Creator')}'", []))
        sig += _registry_signals(a, b, pack)
        sig += _rotation_signals(a, b, pack)
        if sig:
            score = sum(WEIGHTS[s[0]] for s in sig)
            families = sorted({FAMILY[s[0]] for s in sig})
            pairs[(a, b)] = {"score": score, "families": families,
                             "flagged": score >= FLAG_SCORE and len(families) >= MIN_FAMILIES,
                             "signals": [{"type": t, "detail": d, "evidence": [e.to_dict() for e in ev]}
                                         for t, d, ev in sig]}

    g = nx.Graph()
    g.add_nodes_from(bidders)
    g.add_edges_from(p for p, v in pairs.items() if v["flagged"])
    groups = [sorted(c) for c in nx.connected_components(g) if len(c) > 1]
    label = {b: grp[0] for grp in groups for b in grp}
    return {"pairs": {f"{a}-{b}": v for (a, b), v in pairs.items()}, "groups": groups, "group_of": label,
            "typical_ratio_spread": typical,
            "method": f"flag = score >= {FLAG_SCORE} from >= {MIN_FAMILIES} evidence families; "
                      f"constant-ratio needs p < {P_MAX} under independent pricing"}


def _registry_signals(a, b, pack):
    ra, rb = pack.registry.get(a), pack.registry.get(b)
    if not ra or not rb:
        return []
    out = []

    def ev(sup, field):
        row = pack.registry[sup]
        idx = next((k for k, ln in enumerate(pack.registry_lines, start=1)
                    if ln.startswith(f"{sup},") and row[field].split(";")[0] in ln), None)
        return [Evidence("supplier_registry.csv", idx, row[field].split(";")[0])] if idx else []
    da, db = set(ra["directors"].split(";")), set(rb["directors"].split(";"))
    for d in sorted(da & db):
        out.append(("shared_director", f"both list director {d}", ev(a, "directors") + ev(b, "directors")))
    if ra["registered_address"] and ra["registered_address"] == rb["registered_address"]:
        out.append(("shared_address", f"same registered address: {ra['registered_address']}",
                    ev(a, "registered_address") + ev(b, "registered_address")))
    if ra["phone"] and ra["phone"] == rb["phone"]:
        out.append(("shared_phone", f"same phone {ra['phone']}", ev(a, "phone") + ev(b, "phone")))
    return out


def _rotation_signals(a, b, pack):
    by_t = {}
    for r in pack.past_tenders:
        by_t.setdefault(r["tender_id"], {})[r["bidder_id"]] = r
    both = {t: v for t, v in by_t.items() if a in v and b in v}
    if len(both) < 3:
        return []
    wins = {a: 0, b: 0}
    ratios = []
    for t, v in both.items():
        won = [x for x in (a, b) if str(v[x]["won"]) == "True"]
        if len(won) == 1:
            w, l = won[0], (b if won[0] == a else a)
            wins[w] += 1
            ratios.append(float(v[l]["quoted_total_cr"]) / float(v[w]["quoted_total_cr"]))
    pair_won = wins[a] + wins[b]
    if pair_won >= 0.8 * len(both) and min(wins.values()) >= 1 and len(ratios) >= 3 \
            and statistics.pstdev(ratios) < 0.005:
        return [("rotation", f"in {len(both)} past tenders together they won {pair_won} "
                             f"({a} {wins[a]}, {b} {wins[b]}); the loser was always "
                             f"{statistics.mean(ratios) - 1:.1%} above the winner", [])]
    return []
