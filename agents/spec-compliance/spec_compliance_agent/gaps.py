"""
Step 4. Price the gaps and find compliant equivalents.

Severity (a design choice an engineer should review, stated openly):
    critical   a MANDATORY requirement on strength, ductility, capacity, fire, emission,
               material, voltage or protection. Critical gaps are MUST FIX: they cannot be
               traded for a discount.
    minor      a mandatory requirement in MINOR_PARAMETERS (impedance, noise, slump ...)
               or any DESIRABLE requirement: a human decides to accept or reject.

Cost to close one item with a critical gap (one gap per item, never per parameter):

    cost_to_close = max(0, compliant market rate - offered rate) x BOQ quantity

i.e. what the buyer pays extra to get a compliant product. If the offered rate is
already at or above the compliant market rate, the cost is 0 and the note says the
bidder must supply a compliant product at its quoted rate (low confidence).

Equivalents: every catalogue product for the item is checked against ALL of the
item's requirements with the same comparator. A product is compliant only if every
mandatory requirement is stated and met; a requirement the catalogue doesn't state
makes it "unconfirmed", never compliant. Ranked by lead time (a replacement is usually
urgent; the delivery risk agent can then simulate it), then by the larger margin over spec.
If none qualify: "no compliant equivalent in the catalogue".
"""

from award_common import Figure, fmt_inr

from .compare import check_value
from .units import split_value_unit

MINOR_PARAMETERS = ("impedance", "noise", "slump", "hot-swap", "make")


def severity(row):
    if not row["mandatory"]:
        return "minor"
    p = row["parameter"].lower()
    return "minor" if any(m in p for m in MINOR_PARAMETERS) else "critical"


def price_item(bidder, item_id, rows, line, pack):
    critical = [r for r in rows if r["status"] == "deviates" and severity(r) == "critical"]
    if not critical:
        return None
    qty = pack.boq[item_id]["qty"]
    market = pack.market.get(item_id)
    offered = line["unit_rate_inr"]
    if market is None:
        cost, conf, note = 0.0, "low", "no compliant market rate available: a human must price this gap"
    elif offered >= market:
        cost, conf = 0.0, "low"
        note = "offered rate is already at or above the compliant market rate: bidder must supply a compliant " \
               "product at its quoted rate"
    else:
        cost, conf = (market - offered) * qty, "medium"
        note = f"({fmt_inr(market)} compliant market rate - {fmt_inr(offered)} offered) x {qty:g} {pack.boq[item_id]['unit']}"
    what = "; ".join(f"{r['parameter']}: {r['detail']}" for r in critical)
    cites = "; ".join(f"spec cl. {r['clause']} vs {r['offered_evidence']['doc']} p.{r['offered_evidence']['page']}"
                      for r in critical if r.get("offered_evidence"))
    return {
        "item_id": item_id, "description": f"{pack.boq[item_id]['item']} does not meet spec: {what}",
        "cost_to_close_inr": round(cost, 2),
        "source": f"Spec compliance agent: {cites}; priced {note}", "confidence": conf,
        "severity": "critical", "must_fix": True,
        "amount": Figure(cost, "INR", note, conf).to_dict(),
    }


def find_equivalents(item_id, item_reqs, pack):
    out = []
    for pid, prod in pack.catalogue.items():
        if prod["item_id"] != item_id:
            continue
        checks, margins, status = [], [], "compliant"
        for req in item_reqs:
            if req["rule"]["op"] == "not_checkable":
                continue
            key = _catalogue_key(req, prod["params"])
            if key is None:
                if req["mandatory"]:
                    status = "unconfirmed" if status == "compliant" else status
                checks.append({"parameter": req["parameter"], "status": "not stated in catalogue"})
                continue
            v, u = prod["params"][key]
            num, _ = split_value_unit(v)
            entry = {"raw": f"{v} {u}".strip() if num is None else v, "value": num, "unit": u}
            if num is None:
                entry["raw"] = v
            st, detail, _ = check_value(req["rule"], entry)
            checks.append({"parameter": req["parameter"], "status": st, "detail": detail})
            if st == "deviates" and req["mandatory"]:
                status = "fails"
            elif st == "not_checkable" and req["mandatory"] and status == "compliant":
                status = "unconfirmed"
            if st == "complies" and req["rule"]["op"] in ("at_least", "at_most") and num is not None:
                margins.append(abs(num - req["rule"]["value"]) / max(1e-9, abs(req["rule"]["value"])))
        out.append({"product_id": pid, "make": prod["make"], "model": prod["model"],
                    "lead_time_weeks": prod["lead_time_weeks"], "status": status,
                    "margin_over_spec": round(min(margins), 3) if margins else None, "checks": checks,
                    "source": "product_catalogue.csv (SYNTHETIC, fictional makes)"})
    ok = sorted([p for p in out if p["status"] == "compliant"],
                key=lambda p: (p["lead_time_weeks"], -(p["margin_over_spec"] or 0.0)))
    others = [p for p in out if p["status"] != "compliant"]
    return {"compliant": ok, "not_compliant_or_unconfirmed": others,
            "summary": (f"{len(ok)} compliant equivalent(s) in the catalogue" if ok
                        else "no compliant equivalent in the catalogue")}


# catalogue params use short keys; map them to the spec parameter by meaning
_CAT_KEYS = {
    "grade": ["grade"], "0.2% proof stress": ["proof_stress"], "tensile strength /": ["ts_ys_ratio"],
    "elongation": ["elongation"], "rating": ["rating"], "efficiency": ["efficiency"], "backup": ["backup"],
    "hot-swappable": ["hot_swap"], "fire rating": ["fire_rating"], "primary voltage": ["hv"],
    "secondary voltage": ["lv"], "type": ["type"], "vector group": ["vector"], "impedance": ["impedance"],
    "output voltage": ["voltage"], "frequency": ["frequency"], "emission": ["emission"], "noise": ["noise"],
    "finish": ["finish"], "zinc coating": ["zinc"], "sheet thickness": ["thickness"], "conductor": ["conductor"],
    "insulation": ["insulation"], "voltage grade": ["voltage_grade"], "armoured": ["armour"], "outer sheath": ["sheath"],
}


def _catalogue_key(req, params):
    p = req["parameter"].lower()
    for phrase, keys in sorted(_CAT_KEYS.items(), key=lambda kv: -len(kv[0])):
        if phrase in p:
            return next((k for k in keys if k in params), None)
    return None
