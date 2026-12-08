"""
Step 3. Compare each requirement with what was offered, by code.

Status per requirement:
    complies        the offered value meets the rule (after unit conversion)
    deviates        it does not
    conflicting     two sources disagree (e.g. bid line 500 kVA, datasheet 400 kVA);
                    compliance is then judged on the WORSE source
    missing         the submittal doesn't state this parameter (or no submittal at all)
    not_checkable   the rule or the value can't be compared (vague requirement,
                    kW vs kVA without a power factor, unknown unit, unparseable grade)

Every result cites both sides: the spec clause and the submittal page.
Confidence: values read from a table = high; anything converted with a stated
power factor = medium; not_checkable / missing = low.
"""

import re

from .grades import satisfies
from .units import convert


def _norm_text(s):
    return re.sub(r"[^a-z0-9+]", "", (s or "").lower().replace("galvanized", "galvanised").replace("hdg", "hotdipgalvanised"))


TEXT_EQUIV = {
    "copper": ["copper", "annealedcopper", "cu"],
    "xlpe": ["xlpe"],
    "frls": ["frls", "frlspvc", "pvcst2frls"],
    "hotdipgalvanised": ["hotdipgalvanised"],
    "drytypecastresin": ["drytypecastresin", "castresindrytype"],
    "dyn11": ["dyn11"],
}


def _text_matches(offered, required):
    o, r = _norm_text(offered), _norm_text(required)
    if o == r:
        return True
    for canon, forms in TEXT_EQUIV.items():
        if r in forms or r == canon:
            return o in forms or any(f in o for f in forms if len(f) > 3)
    return None if not o else False


def _yes(text):
    t = (text or "").lower()
    if t.startswith("yes") or "armoured" in t or t in ("provided", "available"):
        return True
    if t.startswith("no") or "unarmoured" in t or "not provided" in t:
        return False
    return None


def check_value(rule, entry, power_factor=None):
    """One offered value against one rule -> (status, detail, confidence)."""
    op = rule["op"]
    if op == "not_checkable":
        return "not_checkable", rule.get("why", "requirement not measurable"), "low"
    raw = entry.get("raw") or ""
    if op in ("at_least", "at_most", "range", "equals"):
        v, u = entry.get("value"), entry.get("unit", "")
        if v is None:
            return "not_checkable", f"no number in '{raw}'", "low"
        target_unit = rule.get("unit", "")
        conv_note, conf = "", "high"
        if target_unit or u:
            cv, note = convert(v, u or target_unit, target_unit or u, power_factor)
            if cv is None:
                return "not_checkable", note, "low"
            if note:
                conv_note, conf = f" ({note})", ("medium" if "power factor" in note else "high")
            v = cv
        if op == "at_least":
            ok, want = v >= rule["value"] - 1e-9, f">= {rule['value']:g}"
        elif op == "at_most":
            ok, want = v <= rule["value"] + 1e-9, f"<= {rule['value']:g}"
        elif op == "range":
            ok, want = rule["low"] - 1e-9 <= v <= rule["high"] + 1e-9, f"{rule['low']:g} to {rule['high']:g}"
        else:
            ok, want = abs(v - rule["value"]) <= 1e-6 * max(1.0, abs(rule["value"])), f"= {rule['value']:g}"
        return ("complies" if ok else "deviates"), f"offered {v:g} {target_unit}{conv_note}, needs {want}".strip(), conf
    if op == "grade_min":
        s = satisfies(raw, rule["value"])
        if s is None:
            return "not_checkable", f"cannot compare grade '{raw}' with '{rule['value']}'", "low"
        return ("complies" if s else "deviates"), f"offered {raw}, needs {rule['value']} or better", "high"
    if op in ("yes", "no"):
        y = _yes(raw)
        if y is None:
            return "not_checkable", f"cannot read yes/no from '{raw}'", "low"
        ok = y if op == "yes" else not y
        return ("complies" if ok else "deviates"), f"offered '{raw}', needs {op}", "high"
    if op == "equals_text":
        m = _text_matches(raw, rule["value"])
        if m is None:
            return "not_checkable", f"cannot compare '{raw}' with '{rule['value']}'", "low"
        return ("complies" if m else "deviates"), f"offered '{raw}', needs '{rule['value']}'", "high"
    return "not_checkable", f"unknown rule {op}", "low"


def check_item(item_reqs, values, power_factor, bid_line_values, mtc, submitted, spec_ev_of):
    results = []
    for req in item_reqs:
        name = req["parameter"]
        base = {"parameter": name, "requirement": req["requirement_text"], "mandatory": req["mandatory"],
                "clause": req["clause"], "spec_evidence": req["evidence"]}
        if not submitted:
            results.append({**base, "status": "missing", "detail": "no datasheet submitted for this item",
                            "confidence": "low", "offered_evidence": None})
            continue
        offered = list(values.get(name, []))
        low = name.lower()
        if mtc and "proof stress" in low and "tensile" not in low:
            h = mtc["proof_stress"]
            offered.append({"raw": f"{h['proof']:g}", "value": h["proof"], "unit": "N/mm2",
                            "evidence": h["evidence"], "source": f"MTC worst heat {h['heat']}"})
        if mtc and "tensile" in low:
            h = mtc["ratio"]
            offered.append({"raw": f"{h['ratio']:g}", "value": h["ratio"], "unit": "", "evidence": h["evidence"],
                            "source": f"MTC worst heat {h['heat']}: {h['tensile']:g} / {h['proof']:g}"})
        if mtc and "elongation" in low:
            h = mtc["elongation"]
            offered.append({"raw": f"{h['elongation']:g}", "value": h["elongation"], "unit": "%",
                            "evidence": h["evidence"], "source": f"MTC worst heat {h['heat']}"})
        bid = None
        if "grade" in low and "grade" in bid_line_values:
            bid = {"raw": bid_line_values["grade"], "source": "bid line description"}
        if ("rating" in low or "capacity" in low) and "rating" in bid_line_values:
            v, u = bid_line_values["rating"]
            bid = {"raw": f"{v:g} {u}", "value": v, "unit": u, "source": "bid line description"}
        if not offered:
            results.append({**base, "status": "missing", "detail": "parameter not stated in the submittal",
                            "confidence": "low", "offered_evidence": None,
                            **({"bid_line_says": bid["raw"]} if bid else {})})
            continue
        checks = [(o, *check_value(req["rule"], o, power_factor)) for o in offered]
        status_rank = {"deviates": 0, "not_checkable": 1, "complies": 2}
        worst = min(checks, key=lambda c: status_rank.get(c[1], 1))
        o, status, detail, conf = worst
        row = {**base, "status": status, "detail": detail, "confidence": conf,
               "offered": o.get("raw"), "offered_source": o.get("source", "datasheet"),
               "offered_evidence": o.get("evidence")}
        if bid is not None:
            b_status, b_detail, _ = check_value(req["rule"], bid, power_factor)
            row["bid_line_says"] = bid["raw"]
            # a conflict = both sources can be checked and one complies while the other does not
            if {b_status, status} == {"complies", "deviates"}:
                row["conflict"] = (f"bid line says '{bid['raw']}' ({b_status}), datasheet says '{o.get('raw')}' "
                                   f"({status}); judged on the worse")
                row["status"], row["detail"] = "deviates", (detail if status == "deviates" else b_detail)
        results.append(row)
    return results

