"""
Units, converted by code.

Each unit belongs to a family with a factor to a base unit. Conversions only
happen inside a family. kW <-> kVA is NOT a unit conversion: it needs the power
factor, so it only happens when the document states one; otherwise the value is
"not checkable" and goes to a human.
"""

import re

UNITS = {
    # family, factor to base
    "w": ("active_power", 1e-3), "kw": ("active_power", 1.0), "kwe": ("active_power", 1.0), "mw": ("active_power", 1e3),
    "mwe": ("active_power", 1e3),
    "va": ("apparent_power", 1e-3), "kva": ("apparent_power", 1.0), "mva": ("apparent_power", 1e3),
    "v": ("voltage", 1e-3), "kv": ("voltage", 1.0),
    "mpa": ("stress", 1.0), "n/mm2": ("stress", 1.0), "n/mm²": ("stress", 1.0),
    "mm": ("length", 1.0), "cm": ("length", 10.0), "m": ("length", 1000.0),
    "s": ("time", 1 / 60), "sec": ("time", 1 / 60), "min": ("time", 1.0), "mins": ("time", 1.0),
    "minutes": ("time", 1.0), "h": ("time", 60.0), "hr": ("time", 60.0), "hrs": ("time", 60.0), "hours": ("time", 60.0),
    "g/m2": ("coating", 1.0), "g/m²": ("coating", 1.0), "gsm": ("coating", 1.0),
    "%": ("percent", 1.0), "db(a)": ("sound", 1.0), "dba": ("sound", 1.0), "hz": ("frequency", 1.0),
    "": ("none", 1.0),
}


def norm(u):
    return re.sub(r"\s+", "", (u or "").strip().lower())


def family(u):
    return UNITS.get(norm(u), (None, None))[0]


def convert(value, from_unit, to_unit, power_factor=None):
    """Return (converted value, note) or (None, reason)."""
    f, t = UNITS.get(norm(from_unit)), UNITS.get(norm(to_unit))
    if f is None or t is None:
        return None, f"unknown unit '{from_unit or to_unit}'"
    if f[0] == t[0]:
        v = value * f[1] / t[1]
        return v, ("" if norm(from_unit) == norm(to_unit) else f"{value:g} {from_unit} = {v:g} {to_unit}")
    if {f[0], t[0]} == {"active_power", "apparent_power"}:
        if not power_factor:
            return None, (f"{from_unit} cannot be compared with {to_unit} without a power factor, "
                          "and the document does not state one")
        base = value * f[1]
        base = base / power_factor if f[0] == "active_power" else base * power_factor
        v = base / t[1]
        return v, f"{value:g} {from_unit} at power factor {power_factor:g} = {v:g} {to_unit}"
    return None, f"'{from_unit}' and '{to_unit}' measure different things"


_NUM = re.compile(r"[-+]?\d[\d,]*(?:\.\d+)?")


def split_value_unit(text):
    """'1,600 kWe' -> (1600.0, 'kWe');  '2 h' -> (2.0, 'h');  'Copper' -> (None, '')."""
    s = (text or "").strip()
    m = _NUM.match(s)
    if not m:
        return None, ""
    try:
        v = float(m.group(0).replace(",", ""))
    except ValueError:
        return None, ""
    return v, s[m.end():].strip()
