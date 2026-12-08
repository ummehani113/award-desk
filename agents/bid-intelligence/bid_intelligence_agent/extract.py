"""
Step 1. Read every bid into line items, with citations.

For each bid PDF:
  1. Find price tables (pdfplumber): a table whose header has a description,
     a quantity and a rate column. Column names vary between bidders
     ("Rate (Rs)", "Unit Rate INR", "Rate"), so columns are found by keywords.
  2. Parse numbers by code (Indian formats: 1,23,45,678.50).
  3. Normalise units: MT = tonne, Rmt = m, Nos = unit, Cum = m3, ... and convert
     when the bid uses a different unit from the BOQ (m vs km, kg vs tonne).
  4. Match each row to a BOQ item:
        a BOQ reference column, if present, cross-checked against the description;
        otherwise text similarity on the description + a unit check.
     Accepted only if clearly best; otherwise an optional LLM may choose among the
     top 3 BOQ ids (or "none"), and anything else goes to a human.
  5. Arithmetic by code: qty x rate = printed amount? Lines add up to the stated
     total on the cover page? A mismatch is flagged with BOTH numbers and is
     never silently fixed.

Each line keeps Evidence(doc, page, quote) that verify_citation() checks.
"""

import difflib
import re

from award_common import Evidence, fmt_indian, parse_inr

UNIT_ALIASES = {
    "mt": "tonne", "t": "tonne", "tonne": "tonne", "tonnes": "tonne", "ton": "tonne", "kg": "kg",
    "bag": "bag", "bags": "bag", "cum": "m3", "m3": "m3", "cu.m": "m3", "cu m": "m3",
    "nos": "unit", "no": "unit", "no.": "unit", "unit": "unit", "units": "unit", "each": "unit",
    "set": "set", "sets": "set", "km": "km", "m": "m", "rmt": "m", "metre": "m", "meter": "m", "mtr": "m",
}
# bid unit -> (BOQ unit, factor): qty_in_boq_unit = qty x factor
CONVERSIONS = {("m", "km"): 0.001, ("km", "m"): 1000.0, ("kg", "tonne"): 0.001, ("tonne", "kg"): 1000.0}

ACCEPT_SCORE = 0.75
ACCEPT_WITH_MARGIN = (0.55, 0.15)


def norm_unit(u):
    return UNIT_ALIASES.get((u or "").strip().lower().rstrip("."), (u or "").strip().lower())


def _clean(s):
    return re.sub(r"[^a-z0-9 ]", " ", (s or "").lower())


def similarity(a, b):
    ta, tb = sorted(_clean(a).split()), sorted(_clean(b).split())
    seq = difflib.SequenceMatcher(None, " ".join(ta), " ".join(tb)).ratio()
    sa, sb = set(ta), set(tb)
    jac = len(sa & sb) / max(1, len(sa | sb))
    return 0.6 * seq + 0.4 * jac


def find_columns(header):
    cols = {}
    for k, cell in enumerate(header):
        h = (cell or "").strip().lower()
        if "rate" in h:
            cols.setdefault("rate", k)
        elif "amount" in h or "total" in h:
            cols.setdefault("amount", k)
        elif "boq" in h or h.endswith("ref"):
            cols.setdefault("boq", k)
        elif "desc" in h or "item" in h:
            cols.setdefault("desc", k)
        elif "qty" in h or "quantity" in h:
            cols.setdefault("qty", k)
        elif "unit" in h or "uom" in h:
            cols.setdefault("unit", k)
    return cols if {"desc", "qty", "rate"} <= set(cols) else None


def map_to_boq(desc, unit, boq_ref, boq, llm=None):
    """Return (item_id or None, score, how)."""
    if boq_ref and boq_ref.strip() in boq:
        ref = boq_ref.strip()
        s = similarity(desc, boq[ref]["item"])
        if s >= 0.5:
            return ref, s, "BOQ reference column, description agrees"
        return None, s, f"BOQ reference {ref} but description disagrees ({s:.2f})"
    scored = []
    for item_id, row in boq.items():
        s = similarity(desc, row["item"])
        u_bid, u_boq = norm_unit(unit), norm_unit(row["unit"])
        if unit and u_bid != u_boq and (u_bid, u_boq) not in CONVERSIONS:
            s *= 0.5
        scored.append((s, item_id))
    scored.sort(reverse=True)
    (best, best_id), (second, _) = scored[0], scored[1] if len(scored) > 1 else (0.0, None)
    if best >= ACCEPT_SCORE or (best >= ACCEPT_WITH_MARGIN[0] and best - second >= ACCEPT_WITH_MARGIN[1]):
        return best_id, best, f"description similarity {best:.2f} (next best {second:.2f})"
    if llm is not None:
        top = [i for _, i in scored[:3]]
        prompt = ("Which BOQ item is this bid line? Answer with one id from the list or 'none'.\n"
                  f"Bid line: {desc!r} ({unit})\n" + "\n".join(f"{i}: {boq[i]['item']} ({boq[i]['unit']})"
                                                               for i in top))
        try:
            ans = (llm(prompt) or "").strip().split()[0].strip(".,")
        except Exception:
            ans = ""
        if ans in top:
            return ans, best, "LLM choice among top 3 (validated)"
    return None, best, f"ambiguous: best {best_id} {best:.2f}, next {second:.2f}"


def _price_tables(doc):
    for page_no, tables in enumerate(doc.tables, start=1):
        for table in tables:
            if not table:
                continue
            cols = find_columns(table[0])
            if cols:
                yield page_no, table, cols


def stated_total(doc):
    pat = re.compile(r"(total bid value|grand total|total offer value)[^0-9]*([\d,]+(?:\.\d+)?)", re.I)
    for page_no, text in enumerate(doc.pages, start=1):
        m = pat.search(text)
        if m:
            return parse_inr(m.group(2)), Evidence(doc.name, page_no, m.group(0).strip())
    return None, None


def extract_bid(bidder, doc, boq, llm=None, citations=None):
    lines, unmapped, issues = [], [], []
    if not doc.has_text:
        return {"bidder_id": bidder, "lines": [], "unmapped": [], "missing_items": list(boq),
                "totals": {"computed_total_inr": None, "stated_total_inr": None, "stated_evidence": None},
                "issues": ["No text layer in the PDF (scanned?). OCR needed; sent to human review."],
                "needs_review": True, "unreadable": True}
    for page_no, table, cols in _price_tables(doc):
        for row in table[1:]:
            get = lambda c: (row[cols[c]] if c in cols and cols[c] < len(row) else "") or ""
            desc = re.sub(r"\s+", " ", get("desc")).strip()
            if not desc or desc.lower() == (table[0][cols["desc"]] or "").lower():
                continue
            qty, rate = parse_inr(get("qty")), parse_inr(get("rate"))
            amount_printed = parse_inr(get("amount")) if "amount" in cols else None
            unit_raw = get("unit").strip()
            ev = Evidence(doc.name, page_no, desc)
            if citations is not None:
                citations.check(ev, {doc.name: doc}, f"bid line {bidder}")
            if qty is None or rate is None:
                issues.append(f"p.{page_no}: could not read qty/rate for '{desc}'")
                unmapped.append({"desc": desc, "page": page_no, "reason": "unreadable numbers"})
                continue
            item_id, score, how = map_to_boq(desc, unit_raw, get("boq"), boq, llm)
            if item_id is None:
                unmapped.append({"desc": desc, "page": page_no, "reason": how})
                continue
            boq_unit = boq[item_id]["unit"]
            u = norm_unit(unit_raw) if unit_raw else norm_unit(boq_unit)
            conversion = None
            qty_boq, rate_boq = qty, rate
            if u != norm_unit(boq_unit):
                f = CONVERSIONS.get((u, norm_unit(boq_unit)))
                if f is None:
                    issues.append(f"p.{page_no}: unit '{unit_raw}' for {item_id} cannot be converted to "
                                  f"'{boq_unit}'")
                else:
                    qty_boq, rate_boq = qty * f, rate / f
                    conversion = f"{qty:g} {unit_raw} at {rate:g}/{unit_raw} = {qty_boq:g} {boq_unit} " \
                                 f"at {rate_boq:g}/{boq_unit}"
            computed = qty * rate
            arith_ok = amount_printed is None or abs(amount_printed - computed) <= max(1.0, 1e-6 * computed)
            line = {
                "item_id": item_id, "description_as_quoted": desc, "unit_as_quoted": unit_raw,
                "qty": qty_boq, "unit": boq_unit, "unit_rate_inr": round(rate_boq, 4),
                "rate_text": get("rate").strip(), "amount_printed_inr": amount_printed,
                "amount_computed_inr": round(computed, 2), "page": page_no,
                "source_page": f"Bid {bidder}, p.{page_no}", "evidence": ev.to_dict(),
                "mapping": {"score": round(score, 3), "how": how},
            }
            if conversion:
                line["unit_conversion"] = conversion
            if not arith_ok:
                line["arithmetic_error"] = (f"printed amount {fmt_indian(amount_printed)} but qty x rate = "
                                            f"{fmt_indian(computed)}; computed value used, flagged for confirmation")
                issues.append(f"{item_id} (p.{page_no}): {line['arithmetic_error']}")
            if abs(qty_boq - boq[item_id]["qty"]) > 1e-6 * max(1.0, boq[item_id]["qty"]):
                issues.append(f"{item_id}: quantity {qty_boq:g} {boq_unit} differs from BOQ "
                              f"{boq[item_id]['qty']:g}")
            lines.append(line)

    seen = {}
    for l in lines:
        if l["item_id"] in seen:
            issues.append(f"{l['item_id']} quoted twice (p.{seen[l['item_id']]} and p.{l['page']})")
        seen[l["item_id"]] = l["page"]

    total_lines = sum(l["amount_computed_inr"] for l in lines)
    stated, stated_ev = stated_total(doc)
    totals = {"computed_total_inr": round(total_lines, 2), "stated_total_inr": stated,
              "stated_evidence": stated_ev.to_dict() if stated_ev else None}
    if stated is None:
        issues.append("No stated total found on the cover page")
    elif abs(stated - total_lines) > max(1.0, 1e-6 * total_lines):
        totals["mismatch"] = f"stated {fmt_indian(stated)} vs sum of lines {fmt_indian(total_lines)}"
        issues.append("Stated total does not equal the sum of the lines")
    return {"bidder_id": bidder, "lines": lines, "unmapped": unmapped,
            "missing_items": [i for i in boq if i not in seen], "totals": totals, "issues": issues,
            "needs_review": bool(unmapped)}
