"""
Grades and "or better".

A grade is turned into something comparable, per family:
    rebar        Fe500D   -> (strength 500, ductile True)   satisfies if strength >= and ductility not lost
    structural   E350     -> 350
    cement       OPC 53   -> 53
    concrete     M40      -> 40
    emission     CPCB IV+ -> rank in [CPCB I, CPCB II, CPCB IV, CPCB IV+]

So Fe500D satisfies "Fe500 or better" but Fe500 does not satisfy "Fe500D or better",
and Fe550 (not ductile) does not satisfy "Fe500D" either. Anything that can't be
parsed returns None, which means "not checkable": never a guess.
"""

import re

EMISSION = ["CPCB I", "CPCB II", "CPCB IV", "CPCB IV+"]


def parse_grade(text):
    t = (text or "").upper().replace(" ", "")
    m = re.search(r"FE(\d{3})(D?)", t)
    if m:
        return ("rebar", (int(m.group(1)), m.group(2) == "D"))
    m = re.search(r"\bE(\d{3})", (text or "").upper())
    if m:
        return ("structural", int(m.group(1)))
    m = re.search(r"\bM(\d{2})\b", (text or "").upper())
    if m:
        return ("concrete", int(m.group(1)))
    m = re.search(r"(OPC\s*(\d{2})|(\d{2})\s*GRADE\s*OPC)", (text or "").upper())
    if m:
        return ("cement", int(m.group(2) or m.group(3)))
    m = re.search(r"CPCB\s*(IV\+|IV|II|I)\b", (text or "").upper())
    if m:
        return ("emission", EMISSION.index("CPCB " + m.group(1)))
    return None


def satisfies(offered, required):
    """True / False, or None if the two can't be compared."""
    o, r = parse_grade(offered), parse_grade(required)
    if not o or not r or o[0] != r[0]:
        return None
    if o[0] == "rebar":
        (os_, od), (rs, rd) = o[1], r[1]
        return os_ >= rs and (od or not rd)
    return o[1] >= r[1]
