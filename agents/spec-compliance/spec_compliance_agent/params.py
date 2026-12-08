"""
Step 2a. Which spec requirement does a datasheet parameter answer?

Datasheets name things their own way ("Rated output", "Prime power", "% Z").
A datasheet parameter is matched to one of the SAME ITEM's spec parameters by:

    score = best text similarity to the spec name or any of its known aliases
          + 0.15 if the datasheet unit measures the same kind of thing as the spec unit
            (kVA with kVA or MVA, minutes with hours ...)

Accepted only if the best score is >= 0.5 and at least 0.1 ahead of the second
best; otherwise the parameter is listed as "unmatched" for a human. Aliases are
domain vocabulary (see ALIASES), extended only from documents used for
development, never from the frozen test set.
"""

import difflib
import re

from .units import family, norm

# concept in the spec name (regex) -> other names datasheets use for it (domain vocabulary)
ALIASES = {
    r"rating|capacity": ["rating", "rated output", "rated power", "rated capacity", "capacity", "prime power",
                         "continuous output", "output kva"],
    r"^primary voltage": ["hv voltage", "rated hv", "hv side voltage"],
    r"^secondary voltage": ["lv voltage", "rated lv", "lv side voltage"],
    r"^type$": ["transformer type", "construction", "type of construction"],
    r"vector group": ["vector grp", "connection symbol"],
    r"impedance": ["% z", "z %", "percentage impedance", "impedance voltage"],
    r"frequency": ["hz", "rated frequency"],
    r"emission": ["cpcb compliance", "emission compliance"],
    r"efficiency": ["online efficiency", "system efficiency"],
    r"backup": ["backup time", "battery backup", "autonomy"],
    r"hot-swappable": ["hot swap", "module hot-swap", "hot swappable"],
    r"armoured": ["armour", "armouring"],
    r"^finish": ["coating type", "surface finish"],
    r"zinc coating": ["coating mass", "coating weight", "galvanising thickness"],
    r"fire rating": ["frr", "fire resistance"],
    r"^make$": ["brand", "manufacturer"],
    r"concrete grade": ["mix grade", "grade of concrete"],
    r"water-cement": ["w/c ratio", "water cement ratio"],
    r"^0\.2% proof stress": ["yield strength", "proof stress", "0.2% proof"],
    r"^tensile strength /": ["ts/ys", "uts/ys ratio", "tensile to yield ratio"],
}

ACCEPT, MARGIN, UNIT_BONUS = 0.5, 0.1, 0.15


def _tokens(s):
    return [w for w in re.sub(r"[^a-z0-9%+ ]", " ", (s or "").lower()).split() if w not in ("of", "the", "at", "in")]


def similarity(a, b):
    ta, tb = _tokens(a), _tokens(b)
    if not ta or not tb:
        return 0.0
    seq = difflib.SequenceMatcher(None, " ".join(ta), " ".join(tb)).ratio()
    jac = len(set(ta) & set(tb)) / len(set(ta) | set(tb))
    return 0.5 * seq + 0.5 * jac


def aliases_for(spec_name):
    names = [spec_name]
    low = spec_name.lower()
    for concept, extra in ALIASES.items():
        if re.search(concept, low):
            names += extra
    return names


def match_param(name, unit, requirements):
    """requirements: the item's requirement dicts. Returns (requirement or None, score, how)."""
    scored = []
    for r in requirements:
        s = max(similarity(name, a) for a in aliases_for(r["parameter"]))
        ru = r["rule"].get("unit", "")
        if unit and ru and family(unit) and family(unit) == family(ru):
            s += UNIT_BONUS
        elif unit and ru and family(unit) and family(ru) and {family(unit), family(ru)} == {"active_power", "apparent_power"}:
            s += UNIT_BONUS
        scored.append((s, r["parameter"], r))
    if not scored:
        return None, 0.0, "item has no requirements"
    scored.sort(key=lambda x: -x[0])
    best = scored[0]
    second = scored[1][0] if len(scored) > 1 else 0.0
    if best[0] >= ACCEPT and best[0] - second >= MARGIN:
        return best[2], best[0], f"matched '{name}' to '{best[1]}' (score {best[0]:.2f}, next {second:.2f})"
    return None, best[0], f"'{name}' unclear: best '{best[1]}' {best[0]:.2f}, next {second:.2f}"
