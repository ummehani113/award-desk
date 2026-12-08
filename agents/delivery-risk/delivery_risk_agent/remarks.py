"""
Step 1a. Tag the messy remarks in the delivery history.

Each remark gets exactly one label:
    supplier        the supplier's own fault (mill queue, backlog, testing slot ...)
    external:RFxx   an outside factor from risk_factors.csv (port, customs, fog, rain ...)
    unknown         late, but the remark doesn't say why ("delayed", "see mail")
    none            no delay mentioned ("GRN done", blank)

Why it matters: an outside delay (a crowded port) is already modelled by the
risk factor table, so it must NOT also lower the supplier's own score.
Otherwise the same delay is counted twice.

Keyword rules run first and always work offline. An optional LLM can label
what the rules miss, but its answer is only accepted if it is one of the
allowed labels; anything else is ignored. The LLM never produces a number.
"""

import re

SUPPLIER_WORDS = ["mill", "allot", "rolling", "backlog", "raw material", "manpower", "fat slot",
                  "testing", "production", "capacity", "despatch delayed by vendor", "vendor"]
EXTERNAL_RULES = [
    # (keywords, how to find the factor in risk_factors.csv)
    (["berth", "jnpt", "nhava", "port", "vessel", "container"], ("stage", "port")),
    (["customs", "boe", "bill of entry", "duty"], ("stage", "customs")),
    (["fog", "visibility", "smog"], ("name", "fog")),
    (["rain", "flood", "monsoon", "landslide", "ghat"], ("name", "monsoon")),
]
NONE_WORDS = ["received ok", "grn done", "ok", "delivered", "on time"]


def _find_factor(factors, how, rail=False):
    kind, value = how
    for f in factors:
        hit = (f.stage == value) if kind == "stage" else (value in f.name.lower())
        if hit and (not rail or f.stage == "rail"):
            return f.factor_id
    for f in factors:
        if (f.stage == value) if kind == "stage" else (value in f.name.lower()):
            return f.factor_id
    return None


def _first_position(text, words):
    pos = [text.find(w) for w in words if w in text]
    return min(pos) if pos else None


def keyword_tag(remark, factors):
    """Return (label, matched_word_or_reason). Earliest keyword in the text wins."""
    text = (remark or "").strip().lower()
    if not text:
        return "none", "blank remark"
    candidates = []
    p = _first_position(text, SUPPLIER_WORDS)
    if p is not None:
        candidates.append((p, "supplier"))
    for words, how in EXTERNAL_RULES:
        p = _first_position(text, words)
        if p is not None:
            fid = _find_factor(factors, how, rail=("rake" in text or "train" in text))
            if fid:
                candidates.append((p, f"external:{fid}"))
    if candidates:
        return min(candidates)[1], "keyword rule"
    if any(re.fullmatch(rf"\W*{re.escape(w)}\W*", text) for w in NONE_WORDS) or text in NONE_WORDS:
        return "none", "keyword rule"
    return "unknown", "no rule matched"


def allowed_labels(factors):
    return ["supplier", "unknown", "none"] + [f"external:{f.factor_id}" for f in factors]


def llm_tag(remark, factors, llm):
    """Ask an LLM for ONE label from a fixed list. Anything else is rejected."""
    labels = allowed_labels(factors)
    menu = "\n".join([f"- external:{f.factor_id} = {f.name}" for f in factors])
    prompt = (
        "Classify this delivery remark from a construction goods-received record.\n"
        f"Remark: {remark!r}\n"
        "Answer with exactly one label and nothing else:\n"
        "- supplier = the supplier's own production problem\n"
        f"{menu}\n- unknown = late but no reason given\n- none = no delay mentioned"
    )
    try:
        answer = (llm(prompt) or "").strip().split()[0].strip(".,")
    except Exception as exc:  # LLM offline: keep the rule result
        return None, f"LLM unavailable ({type(exc).__name__})"
    if answer in labels:
        return answer, "LLM label (validated against allowed list)"
    return None, f"LLM answer {answer!r} rejected: not an allowed label"


# Words that say "it was late" but give no reason. A remark made only of these has no cause in
# it, so it stays "unknown" (counted against the supplier) and is never sent to the AI: a model
# asked to label "delayed" can only guess, and a guess could excuse a supplier's own delay.
NO_REASON_WORDS = {"delay", "delayed", "delays", "late", "pending", "see", "mail", "email", "followed",
                   "follow", "up", "followup", "chased", "reminder", "sent", "still", "awaited", "wip",
                   "na", "tbd", "noted", "as", "per", "discussed", "call", "called"}


def has_no_reason(remark):
    words = re.findall(r"[a-z]+", (remark or "").lower())
    return all(w in NO_REASON_WORDS for w in words)


def tag_remark(remark, factors, llm=None):
    """Keyword rules first; LLM only for remarks the rules could not explain."""
    label, how = keyword_tag(remark, factors)
    if label == "unknown" and llm is not None and has_no_reason(remark):
        return label, f"{how}; no reason given in the remark, so not sent to the AI"
    if label == "unknown" and llm is not None:
        llm_label, why = llm_tag(remark, factors, llm)
        if llm_label:
            return llm_label, why
        how = f"{how}; {why}"
    return label, how


def ollama_llm(model="llama3.2", host="http://localhost:11434"):
    """Optional local LLM (same idea as the negotiation agent's email polish). Returns a callable or None."""
    try:
        import json
        import urllib.request
    except ImportError:
        return None

    def call(prompt):
        body = json.dumps({"model": model, "prompt": prompt, "stream": False}).encode()
        req = urllib.request.Request(f"{host}/api/generate", data=body,
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.loads(r.read())["response"]
    return call
