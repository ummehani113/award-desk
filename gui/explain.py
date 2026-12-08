"""
"Ask Award Desk": answers questions about a run from the run's own report.

Two modes:
  built-in  rules pick the relevant facts and answer in fixed sentences (no AI, always works)
  ollama    a local model (Ollama, nothing leaves the machine) writes the answer from the same facts.
            Code checks the answer: every number in it must appear in the facts. If not, or if Ollama
            is down, the built-in answer is shown instead. The AI can explain, never change a number.
"""

import json
import os
import re
import urllib.request

import _gui_paths  # noqa: F401
from award_common import fmt_inr


def facts(state, r4, decisions, thresholds=None):
    """The run as a list of short, sourced facts: (topic, bidder or None, text, source)."""
    r1, r2, r3 = state["r1"], state["r2"], state["r3"]
    F = []
    add = lambda topic, b, text, src: F.append({"topic": topic, "bidder": b, "text": text, "source": src})
    t = state["inputs"]["tender"]
    add("tender", None, f"Tender {t['tender_id']}: {t['package']} for {t['site']}. Delay cost "
        f"{fmt_inr(t['delay_cost_per_day_inr'])} per day ({t.get('delay_cost_source', '')}).", "tender")
    win = r4.get("winner")
    add("winner", win, f"{win} is recommended: the lowest true cost (price + scope gaps + delay risk) among bids "
        f"not on hold.", "Negotiation agent ranking")
    add("status", None, f"Status: {r4['status']}. {r4.get('status_reason') or ''}", "Negotiation agent")
    for row in r4["ranking"]:
        b, p = row["bidder_id"], row["parts"]
        tag = " On hold for the collusion review." if row.get("collusion_flag") else ""
        add("ranking", b, f"{b} ranks {row['rank']}: true cost {fmt_inr(row['risk_adjusted_cost_inr'])} = "
            f"quote {fmt_inr(p['quoted_price']['value'])} + scope gaps {fmt_inr(p['scope_gaps']['value'])} + expected "
            f"delay cost {fmt_inr(p['expected_delay_cost']['value'])}.{tag}", "Negotiation agent ranking")
        add("gaps", b, f"{b}'s scope gap sources: {p['scope_gaps']['source']}", p["scope_gaps"]["source"][:80])
        add("delivery", b, f"{b}'s delay estimate: {p['expected_delay_cost']['source']}", "Delivery risk agent")
    cheapest = min(r4["ranking"], key=lambda r: r["quoted_total_inr"])
    cp_ = cheapest["parts"]
    add("cheapest", cheapest["bidder_id"], f"The lowest quote is {cheapest['bidder_id']} at "
        f"{fmt_inr(cheapest['quoted_total_inr'])}. Adding its scope gaps ({fmt_inr(cp_['scope_gaps']['value'])}) and "
        f"expected delay cost ({fmt_inr(cp_['expected_delay_cost']['value'])}) gives a true cost of "
        f"{fmt_inr(cheapest['risk_adjusted_cost_inr'])}.", "Negotiation agent ranking")
    cp = r4.get("closest_pair")
    if cp:
        a, b = cp["bidders"]
        add("tie", a, (f"{a} and {b} are a statistical tie: gap {fmt_inr(cp['gap_inr'])} is inside the delivery "
                       f"simulation's error of +/- {fmt_inr(cp['noise_band_inr'])}.") if cp["statistical_tie"] else
            f"{a} vs {b}: gap {fmt_inr(cp['gap_inr'])}, larger than the simulation error of "
            f"+/- {fmt_inr(cp['noise_band_inr'])}, so it is a real difference.", "Negotiation agent, closest pair")
    for b, x in r1["bidders"].items():
        if x.get("collusion_group"):
            cleared = b in decisions.get("cleared", [])
            note = humanize(x["collusion_note"].replace(" This is a flag, not an accusation.", "").rstrip(". "))
            add("collusion", b, (f"{b} was flagged for possible collusion and cleared by the reviewer. " if cleared else
                                 f"{b} is on hold for possible collusion (a flag, not an accusation). ") + note + ".",
                "Bid intelligence agent, collusion screen")
        for g in x.get("commercial_scope_gaps", []):
            add("gaps", b, f"{b}: {g['description']} (priced at {fmt_inr(g['cost_to_close_inr'])}).",
                g.get("source", "Bid intelligence agent"))
        for d in x.get("commercial_terms", {}).get("deviations", []):
            add("terms", b, f"{b} terms: {d}", "Bid intelligence agent")
    for b, x in r2.get("bidders", {}).items():
        for g in x.get("technical_scope_gaps", []):
            waived = [b, g["item_id"]] in [list(w) for w in decisions.get("waived", [])]
            add("mustfix", b, f"{b} must fix {g['item_id']}: {g['description']} (cost to close "
                f"{fmt_inr(g['cost_to_close_inr'])})" + (" - waived by the reviewer." if waived else "."),
                g.get("source", "Spec compliance agent"))
    for b, x in r3.get("bidders", {}).items():
        add("delivery", b, f"{b}: {x['p_late']['value']:.0%} chance the project is late, "
            f"{x['days_late_if_late']['value']:.1f} days when late; main driver: {x['delay_driver']}.",
            "Delivery risk agent, 10,000-run simulation")
    for b, d in r4.get("deals", {}).items():
        if d.get("suggested_ask_text"):
            add("deal", b, f"{b}: {d['suggested_ask_text']}. {d.get('basis', '')}", "Negotiation agent")
        if d.get("gap_to_win_text"):
            add("deal", b, f"{b}: {d['gap_to_win_text']}.", "Negotiation agent")
        rd = d.get("recommended_deal")
        if rd:
            steps = "; ".join(s["ask"] for s in rd["steps"])
            add("deal", b, f"{b} can win with: {steps}. Total value {fmt_inr(rd['total_value_inr'])}, beats the "
                f"winner by {fmt_inr(rd['beats_winner_by_inr'])} ({rd['feasibility']}).", "Negotiation agent")
        be = d.get("delay_cost_break_even")
        if be and be.get("text"):
            add("whatif", b, be["text"] + ".", "Negotiation agent, break-even")
        if d.get("status") == "withheld":
            add("deal", b, f"No deal or email for {b}: {d.get('status_reason') or 'withheld until the collusion review'}.",
                "Negotiation agent")
    for t in thresholds or []:
        add("whatif", None, describe_threshold(t), "Negotiation agent re-run across delay costs")
    for b, qs in ((x["bidder_id"], x.get("clarifications", [])) for x in state["inputs"]["bidders"]):
        for q in qs:
            add("clarify", b, f"Question for {b}: {q}", "Agents 1 and 2, open questions")
    return F


def describe_threshold(t):
    (w0, tie0, r0, top0), (w1, tie1, r1, top1) = t["before"], t["after"]
    at = fmt_inr(t["at"])
    if w0 != w1:
        return f"Below about {at} per day, {w0} is the winner; above it, {w1} is."
    if top0 != top1:
        held = " (held for the collusion review)" if top0 != w1 and top0 != w0 else ""
        return f"Above about {at} per day, {top1} overtakes {top0}{held} at the top of the ranking."
    if tie0 != tie1:
        return (f"Above about {at} per day, {w1} beats {r1} by more than the simulation error: no longer a tie." if tie0 else
                f"Above about {at} per day, {w1} and {r1} become a statistical tie.")
    return f"At about {at} per day, the closest rival to {w1} changes from {r0} to {r1}."


def humanize(text):
    """Plain words for the collusion screen's statistics."""
    def odds(m):
        p = float(m.group(1))
        if p <= 0:
            return "almost no chance"
        n = 1 / p
        mag = 10 ** max(len(str(int(n))) - 2, 0)
        return f"about 1 in {int(round(n / mag) * mag):,}"
    text = re.sub(r"p\s*=\s*([0-9.]+e-?\d+|0\.\d+)", odds, text)
    text = re.sub(r"typical spread ([0-9.]+)", lambda m: f"bids usually differ by about {float(m.group(1)):.1%}", text)
    text = text.replace("chance under independent pricing about", "chance of this by coincidence: about")
    return text


# ---------------------------------------------------------------------------
# Built-in answers
# ---------------------------------------------------------------------------
TOPIC_WORDS = [
    ("collusion", r"collu|cartel|held|hold|rig|cover|flag|turn"),
    ("tie", r"\btie\b|close|margin|error|noise|sure|confiden"),
    ("whatif", r"what if|delay cost|slider|per day|double|half|cheaper delay"),
    ("mustfix", r"must|fix|spec|grade|condition|comply|complian"),
    ("deal", r"deal|negotiat|ask|email|offer|discount|cut|beat"),
    ("delivery", r"late|delay|deliver|slip|generator|risk"),
    ("cheapest", r"cheap|lowest|price|quote"),
    ("clarify", r"question|clarif|confirm|unclear"),
]


def builtin_answer(question, F):
    q = question.lower()
    bidders = sorted({f["bidder"] for f in F if f["bidder"]})
    named = [b for b in bidders if re.search(rf"\b{b.lower()}\b|supplier {b.lower()}|bidder {b.lower()}", q)]
    topics = [t for t, rx in TOPIC_WORDS if re.search(rx, q)]
    winner = next(f["bidder"] for f in F if f["topic"] == "winner")

    if not topics and re.search(r"win|why|award|best|choose|pick|recommend", q):
        topics = ["winner"]
    if not topics and not named:
        return ("I can explain this run: why the winner won, why a bid is held, the must-fix items, delivery "
                "risk, the deals and emails, or what happens if the delay cost changes. Try \"Why did "
                f"{winner} win?\" or \"Why is the cheapest bid not the winner?\""), []

    cheapest = next(f["bidder"] for f in F if f["topic"] == "cheapest")
    lead = "winner"
    if "cheapest" in topics and set(named) <= {cheapest}:
        named, lead = [cheapest], "cheapest"
        topics = ["cheapest", "mustfix", "gaps", "collusion", "tie", "winner"]
    elif "winner" in topics:
        named = sorted(set(named) | {winner, cheapest})
        topics = ["ranking", "winner", "cheapest", "tie", "collusion", "mustfix", "gaps"]
    if "whatif" in topics:
        topics, named = ["whatif"], []
    picked = []
    for f in F:
        if f["topic"] in ("tender", "status"):
            continue
        if topics and f["topic"] not in topics and not (named and f["topic"] == "ranking"):
            continue
        if named and f["bidder"] not in named and f["topic"] not in ("winner", "tie", "cheapest"):
            continue
        picked.append(f)
    if not picked:
        picked = [f for f in F if f["bidder"] in named]
    order = ["winner", "ranking", "cheapest", "tie", "collusion", "mustfix", "gaps", "delivery", "deal", "whatif",
             "clarify", "terms"]
    order.remove(lead)
    order.insert(0, lead)
    picked.sort(key=lambda f: order.index(f["topic"]) if f["topic"] in order else 99)
    picked = [f for f in picked if not (f["topic"] in ("gaps", "delivery") and ("sources:" in f["text"]
              or "delay estimate:" in f["text"]))][:9]
    return "\n".join("- " + f["text"] for f in picked), picked


# ---------------------------------------------------------------------------
# Ollama (local) answers, checked by code
# ---------------------------------------------------------------------------
def ollama_host():
    return os.environ.get("OLLAMA_HOST", "http://localhost:11434")


def ollama_models(timeout=1.5):
    try:
        with urllib.request.urlopen(ollama_host() + "/api/tags", timeout=timeout) as r:
            return [m["name"] for m in json.loads(r.read()).get("models", [])]
    except Exception:
        return None


def _numbers(text):
    return {n.replace(",", "") for n in re.findall(r"\d[\d,]*\.?\d*", text) if any(c != "0" for c in n)}


def ollama_answer(question, F, history, model, timeout=90):
    """Returns (answer, used_facts, note). Falls back to the built-in answer if the check fails."""
    fallback, picked = builtin_answer(question, F)
    facts_text = "\n".join(f"[{i}] {f['text']}" for i, f in enumerate(F))
    convo = "".join(f"{m['role'].upper()}: {m['content']}\n" for m in history[-4:])
    prompt = ("You are Award Desk, a procurement assistant. Answer the buyer's question using ONLY the numbered "
              "facts below. Do not invent or compute any new number: copy numbers exactly as written in the "
              "facts. Cite the facts you used like [3]. Be brief (under 120 words), plain English. If the facts "
              "don't answer it, say so.\n\nFACTS:\n" + facts_text + "\n\n" + convo +
              f"USER: {question}\nASSISTANT:")
    try:
        req = urllib.request.Request(ollama_host() + "/api/generate", data=json.dumps(
            {"model": model, "prompt": prompt, "stream": False, "options": {"temperature": 0}}).encode(),
            headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            ans = json.loads(r.read())["response"].strip()
    except Exception as e:
        return fallback, picked, f"Local AI unavailable ({type(e).__name__}); built-in answer shown."
    allowed = _numbers(facts_text) | {str(i) for i in range(len(F))}
    bad = [n for n in _numbers(ans) if n not in allowed]
    if bad:
        return fallback, picked, (f"The AI answer used a number not in the report ({', '.join(bad[:3])}), so it "
                                  "was discarded and the built-in answer is shown.")
    used = [F[int(i)] for i in re.findall(r"\[(\d+)\]", ans) if int(i) < len(F)]
    return ans, used or picked, f"Written by local AI ({model}); every number checked against the report."
