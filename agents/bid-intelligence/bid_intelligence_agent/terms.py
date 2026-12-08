"""
Step 2a. Commercial terms and exclusions.

Every page is read, not just the "terms" page: conditions are often hidden in
a footnote under the price schedule. Table rows are removed first, then the
remaining text is split into clauses and each clause gets ONE label from a
fixed list:

    gst_extra, gst_inclusive, ex_works, delivered_to_site, validity (+days),
    escalation (+items affected), firm_price, exclusion (+item), payment, ld,
    subject_to, other

Labels come from keyword rules. Clauses on the terms page that no rule
explains are listed as "unclassified, human review" (never dropped). An
optional LLM may label those, but only from the same fixed list, and the
clause text must still pass verify_citation().

Known limit: the rules were written by the same team that wrote the synthetic
bids. Real bids will contain wordings the rules miss; that is why unclassified
clauses always reach a human.
"""

import re

from award_common import Evidence

BUYER = r"(buyer|purchaser|client|owner|employer)('s)?"
RULES = [
    ("gst_extra", r"(exclusive of (gst|all taxes|taxes)|gst\b[^.]*\bextra|plus gst|excluding gst|"
                  r"(igst|cgst|sgst|gst)\b[^.]*\b(payable additionally|additional|extra)|"
                  r"taxes?\b[^.]*\b(extra|additional|payable additionally))"),
    ("gst_inclusive", r"(inclusive of (gst|all taxes|taxes)|includ(e|es|ing) (gst|all taxes)|gst included)"),
    ("ex_works", r"(ex[- ]?works|ex[- ]?godown|ex[- ]?factory|\bexw\b|\bf\.?o\.?t\.?\b|"
                 r"freight\b[^.]*\b(extra|buyer's account|to buyer|to pay)|transportation\b[^.]*\bextra|"
                 r"carriage extra|(transit insurance|freight|transportation)\b[^.]*\b" + BUYER + ")"),
    ("delivered_to_site", r"(\bf\.?o\.?r\.?\s*(site|mahape|destination)|delivered to site|delivery at site|"
                          r"transportation up to site|door delivery|delivered basis)"),
    ("validity", r"(valid(ity)?\b|open for acceptance)[^.]*?(\d+)\s*(\([a-z ]+\)\s*)?days|"
                 r"valid (till|until|up to|upto)\s*(\d{1,2}[./-]\d{1,2}[./-]\d{2,4}|\d{4}-\d{2}-\d{2})"),
    ("escalation", r"(price variation|escalation|subject to (price )?(variation|revision|change|market fluctuation|"
                   r"fluctuation)|linked to [a-z ]*index|market fluctuation|\bpvc\b|ieema)"),
    ("firm_price", r"\bfirm\b"),
    ("exclusion", r"(excluded|not included|have not included|by others|not in our scope|outside our scope|"
                  r"(in|under) (the )?" + BUYER + r" scope|supplied by (the )?" + BUYER + ")"),
    ("payment", r"\bpayment\b|\badvance\b|\bcredit\b"),
    ("ld", r"liquidated damages|\bld\b"),
    ("subject_to", r"\bsubject to\b"),
]
HEADING = r"(commercial terms( and conditions)?|terms (and|&) conditions|commercial notes)"
TERMS_HEADINGS = re.compile(rf"^\s*{HEADING}\s*$", re.I | re.M)


def _table_lines(doc, page_no):
    out = set()
    for table in doc.tables[page_no - 1]:
        for row in table:
            out.add(re.sub(r"\s+", " ", " ".join(c or "" for c in row)).strip().lower())
    return out


def split_clauses(text):
    """Join wrapped lines, then split on numbering, bullets and sentence ends."""
    flat = re.sub(r"\s+", " ", text).strip()
    parts = re.split(r"(?:(?<=\s)|^)(?:\d{1,2}\.\s+|\*\s+)|(?<=[.;])\s+(?=[A-Z*])", flat)
    return [p.strip(" .;") + "." for p in parts if p and len(p.strip()) > 3]


def classify(clause):
    c = clause.lower()
    for label, pat in RULES:
        m = re.search(pat, c)
        if m:
            if label == "exclusion" and re.search(r"exclud(ed|ing)\s+gst|gst", c) and "scope" not in c:
                continue
            return label, m
    return "other", None


def match_items(clause, boq):
    """BOQ items named in a clause: share of an item's words found in the clause."""
    words = set(re.sub(r"[^a-z0-9 ]", " ", clause.lower()).split())
    hits = []
    for item_id, row in boq.items():
        iw = [w for w in re.sub(r"[^a-z0-9 ]", " ", row["item"].lower()).split() if len(w) > 2]
        if iw:
            share = sum(w in words for w in iw) / len(iw)
            if share >= 0.6:
                hits.append((share, item_id))
    return [i for _, i in sorted(hits, reverse=True)]


def validity_days(clause, bid_date=None):
    c = clause.lower()
    m = re.search(r"(\d+)\s*(\([a-z ]+\)\s*)?days", c)
    if m:
        return int(m.group(1))
    m = re.search(r"(\d{1,2})[./-](\d{1,2})[./-](\d{2,4})", c) or re.search(r"(\d{4})-(\d{2})-(\d{2})", c)
    if m and bid_date:
        from datetime import date
        g = [int(x) for x in m.groups()]
        try:
            until = date(g[0], g[1], g[2]) if g[0] > 31 else date(g[2] if g[2] > 99 else 2000 + g[2], g[1], g[0])
            return (until - date.fromisoformat(bid_date)).days
        except ValueError:
            return None
    return None


def read_terms(bidder, doc, boq, llm=None, citations=None, bid_date=None):
    clauses = []
    for page_no, text in enumerate(doc.pages, start=1):
        tl = _table_lines(doc, page_no)
        keep = [ln for ln in text.splitlines() if re.sub(r"\s+", " ", ln).strip().lower() not in tl]
        is_terms_page = bool(TERMS_HEADINGS.search(text))
        for clause in split_clauses("\n".join(keep)):
            if re.fullmatch(HEADING, clause.strip(" .").lower()):
                continue
            label, m = classify(clause)
            if label == "other" and not is_terms_page:
                continue  # cover letter / headings: not commercial terms
            if label == "other" and llm is not None:
                label = _llm_label(clause, llm) or "other"
            ev = Evidence(doc.name, page_no, clause.rstrip("."))
            if citations is not None and not citations.check(ev, {doc.name: doc}, f"clause {bidder}"):
                continue
            entry = {"label": label, "text": clause, "page": page_no,
                     "where": "terms page" if is_terms_page else f"note on page {page_no}",
                     "evidence": ev.to_dict()}
            if label == "validity":
                entry["days"] = validity_days(clause, bid_date)
            if label in ("exclusion", "escalation"):
                items = match_items(clause, boq)
                if label == "escalation" and not items and "steel" in clause.lower():
                    items = [i for i, r in boq.items() if "steel" in r["item"].lower()]
                entry["items"] = items
            if label in ("other", "subject_to"):
                entry["needs_review"] = ("Unclassified commercial clause: a human should read it" if label == "other"
                                         else "Conditional clause ('subject to'): a human should read it")
            clauses.append(entry)
    return clauses


def _llm_label(clause, llm):
    labels = [l for l, _ in RULES]
    try:
        ans = (llm("Label this bid clause with exactly one of: " + ", ".join(labels) + f"\nClause: {clause!r}")
               or "").strip().split()[0].strip(".,")
    except Exception:
        return None
    return ans if ans in labels else None


def summarise_terms(clauses, tender):
    """Basis for leveling + commercial deviations from the tender's requirements."""
    labels = {c["label"] for c in clauses}
    req = tender.get("requirements", {})
    gst = "extra" if "gst_extra" in labels else "inclusive" if "gst_inclusive" in labels else "not stated"
    freight = ("ex-works" if "ex_works" in labels else
               "delivered to site" if "delivered_to_site" in labels else "not stated")
    validity = min((c["days"] for c in clauses if c["label"] == "validity" and c.get("days") is not None),
                   default=None)
    deviations, conflicts = [], []

    def pages(label):
        return sorted({c["page"] for c in clauses if c["label"] == label})
    for a, b, what in [("gst_extra", "gst_inclusive", "GST both extra and inclusive"),
                       ("ex_works", "delivered_to_site", "freight both ex-works and delivered to site"),
                       ("escalation", "firm_price", "prices both firm and subject to variation")]:
        if a in labels and b in labels:
            conflicts.append(f"Bid contradicts itself: {what} (p.{pages(a)} vs p.{pages(b)}); "
                             f"the costlier reading is used, confirm with the bidder")
    if gst != "inclusive":
        deviations.append(f"GST basis: {gst} (tender asks for {req.get('gst_basis', 'inclusive')})")
    if freight != "delivered to site":
        deviations.append(f"Freight basis: {freight} (tender asks for {req.get('freight_basis', 'delivered')})")
    if validity is None:
        deviations.append("Offer validity not stated")
    elif validity < req.get("min_validity_days", 0):
        deviations.append(f"Offer valid for only {validity} days (tender asks for at least "
                          f"{req['min_validity_days']}); the award may not be possible in time")
    return {
        "gst_basis": gst, "freight_basis": freight, "validity_days": validity,
        "escalation_items": sorted({i for c in clauses if c["label"] == "escalation" for i in c.get("items", [])}),
        "excluded_items": sorted({i for c in clauses if c["label"] == "exclusion" for i in c.get("items", [])}),
        "unclassified": [c["text"] for c in clauses if c["label"] in ("other", "subject_to")],
        "deviations": deviations, "conflicts": conflicts,
    }
