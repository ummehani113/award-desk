"""
Step 2b. Read what each bidder offered.

Three sources, each value with Evidence on its page:
  1. Datasheet tables:  Parameter | Value | Unit   or   Parameter | Specification ("1,600 kWe")
  2. Mill test certificate (rebar): one row per heat. Code computes, per heat,
         tensile / 0.2% proof stress
     and the agent uses the WORST heat for each value (a single bad heat fails).
  3. The bid line description (from the bid intelligence agent): grade or rating
     written in the description ("Fe500", "500 kVA") is a second source. If it
     disagrees with the datasheet, the requirement is marked CONFLICTING, and the
     worse of the two is used for compliance.
"""

import re

from award_common import Evidence

from .params import match_param
from .units import split_value_unit


def read_datasheet(doc, item_reqs, citations=None):
    values, unmatched = {}, []
    power_factor = None
    for page_no, tables in enumerate(doc.tables, start=1):
        for table in tables:
            if not table or (table[0][0] or "").strip().lower() != "parameter":
                continue
            two_col = len(table[0]) == 2
            for row in table[1:]:
                name = (row[0] or "").strip()
                if two_col:
                    raw = (row[1] or "").strip()
                    v, u = split_value_unit(raw)
                    text = raw if v is None else None
                else:
                    raw = f"{row[1] or ''} {row[2] or ''}".strip()
                    v, _ = split_value_unit(row[1])
                    u = (row[2] or "").strip()
                    text = (row[1] or "").strip() if v is None or re.search(r"[a-z]", row[1] or "", re.I) else None
                if re.fullmatch(r"power factor|p\.?f\.?", name.lower()) and v is not None:
                    power_factor = v
                    continue
                ev = Evidence(doc.name, page_no, f"{name} {row[1] or ''}".strip())
                if citations is not None and not citations.check(ev, {doc.name: doc}, "datasheet value"):
                    continue
                req, score, how = match_param(name, u, item_reqs)
                entry = {"name": name, "raw": raw, "value": v, "unit": u, "text": text,
                         "evidence": ev.to_dict(), "match": how}
                if req is None:
                    unmatched.append(entry)
                else:
                    values.setdefault(req["parameter"], []).append(entry)
    return values, unmatched, power_factor


def read_mtc(doc, citations=None):
    """Worst heat for proof stress, tensile/proof ratio and elongation."""
    for page_no, tables in enumerate(doc.tables, start=1):
        for table in tables:
            head = [(c or "").lower() for c in table[0]]
            col = lambda *words: next((k for k, h in enumerate(head) if all(w in h for w in words)), None)
            ip, it, ie = col("proof"), col("tensile"), col("elongation")
            if None in (ip, it, ie):
                continue
            heats = []
            for row in table[1:]:
                try:
                    p, t, e = float(row[ip]), float(row[it]), float(row[ie])
                except (TypeError, ValueError):
                    continue
                ev = Evidence(doc.name, page_no, " ".join(c for c in row if c))
                if citations is not None and not citations.check(ev, {doc.name: doc}, "MTC heat"):
                    continue
                heats.append({"heat": row[0], "proof": p, "tensile": t, "elongation": e,
                              "ratio": round(t / p, 4), "evidence": ev.to_dict()})
            if heats:
                worst = lambda k: min(heats, key=lambda h: h[k])
                return {"heats": heats,
                        "proof_stress": worst("proof"), "ratio": worst("ratio"), "elongation": worst("elongation")}
    return None


def from_bid_line(description):
    """Grade or rating stated in the bid line description."""
    out = {}
    m = re.search(r"\b(Fe\s?\d{3}D?|E\d{3}|M\d{2}|OPC\s?\d{2})\b", description or "", re.I)
    if m:
        out["grade"] = m.group(1)
    m = re.search(r"([\d,.]+)\s*(kVA|MVA)\b", description or "", re.I)
    if m:
        out["rating"] = (float(m.group(1).replace(",", "")), m.group(2))
    return out
