"""
Step 1. Turn the spec into checkable rules.

The spec has one table per clause (Parameter | Requirement | Unit | M/D) under a
heading that names the BOQ item. Each requirement cell is parsed by code into:

    at_least   "not less than 500", "min. 500", ">= 500"
    at_most    "not more than 0.45", "max 75"
    range      "6.25 +/- 10%"  -> 5.625 to 6.875;   "100 +/- 25" -> 75 to 125
    grade_min  "Fe500D or better"
    yes / no   "Yes"
    equals     "11" (kV), "Dyn11", "Copper", "XLPE"
    not_checkable   "Reputed make", "approved", "suitable" ... (a human decides)

The requirement keeps its clause, mandatory/desirable flag and Evidence on the
spec page. A requirement the parser cannot read is kept as not_checkable,
never dropped. (In production an LLM can propose the same fields; code still
checks that the value and unit appear in the clause.)
"""

import re

from award_common import Evidence

from .units import split_value_unit

VAGUE = ("reputed", "approved", "suitable", "standard make", "good quality", "as required", "to be decided")


def parse_requirement(text, unit):
    t = (text or "").strip()
    low = t.lower()
    if not t or any(v in low for v in VAGUE):
        return {"op": "not_checkable", "why": "requirement is not measurable"}
    m = re.match(r"^(not less than|min(imum)?\.?|at least|>=|≥)\s*([\d.,]+)", low)
    if m:
        return {"op": "at_least", "value": float(m.group(3).replace(",", "")), "unit": unit}
    m = re.match(r"^(not more than|max(imum)?\.?|at most|<=|≤)\s*([\d.,]+)", low)
    if m:
        return {"op": "at_most", "value": float(m.group(3).replace(",", "")), "unit": unit}
    m = re.match(r"^([\d.,]+)\s*(\+/-|±)\s*([\d.,]+)\s*(%?)$", low)
    if m:
        c, d = float(m.group(1).replace(",", "")), float(m.group(3).replace(",", ""))
        d = c * d / 100 if m.group(4) else d
        return {"op": "range", "low": c - d, "high": c + d, "nominal": c, "unit": unit}
    m = re.match(r"^(.+?)\s+or better", t, re.I)
    if m:
        return {"op": "grade_min", "value": m.group(1).strip()}
    if low in ("yes", "required"):
        return {"op": "yes"}
    if low == "no":
        return {"op": "no"}
    v, rest = split_value_unit(t)
    if v is not None and not rest:
        return {"op": "equals", "value": v, "unit": unit}
    return {"op": "equals_text", "value": t}


def _item_headings(text):
    return re.findall(r"Clause\s+([\d.]+)\s+(.+?)\s*\(BOQ item (I\d+)\)", text)


def read_spec(doc, boq, citations=None):
    reqs, problems = [], []
    for page_no, (text, tables) in enumerate(zip(doc.pages, doc.tables), start=1):
        heads = _item_headings(text)
        req_tables = [t for t in tables if t and (t[0][0] or "").strip().lower() == "parameter"]
        if len(heads) != len(req_tables):
            problems.append(f"p.{page_no}: {len(heads)} clause headings but {len(req_tables)} tables; "
                            "requirements on this page need a human")
            continue
        for (clause, title, item_id), table in zip(heads, req_tables):
            if item_id not in boq:
                problems.append(f"clause {clause} names unknown BOQ item {item_id}")
                continue
            for row in table[1:]:
                param, req, unit, md = (list(row) + ["", "", "", ""])[:4]
                ev = Evidence(doc.name, page_no, f"{param} {req}".strip())
                if citations is not None:
                    citations.check(ev, {doc.name: doc}, "spec requirement")
                parsed = parse_requirement(req, unit or "")
                reqs.append({"item_id": item_id, "clause": clause, "parameter": (param or "").strip(),
                             "requirement_text": f"{req} {unit}".strip(), "mandatory": (md or "M").strip() == "M",
                             "rule": parsed, "evidence": ev.to_dict()})
    return reqs, problems
