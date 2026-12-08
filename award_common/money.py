"""
Indian money: read it from documents, show it to people.

parse_inr handles what bids actually contain:
    "54,520.00"   "1,23,45,678.50"   "Rs 4,185,000"   "INR 1387.5"   "Rs 4.5 lakh"   "2.1 crore"
and returns None when the text is not a number (never a guess).
"""

import re

LAKH = 100_000
CRORE = 10_000_000

_NUM = re.compile(r"[-+]?\d[\d,]*(?:\.\d+)?")


def parse_inr(text):
    if text is None:
        return None
    s = str(text).strip().lower().replace("₹", " ").replace("rs.", " ").replace("rs", " ").replace("inr", " ")
    s = s.replace("/-", " ").strip()
    m = _NUM.search(s)
    if not m:
        return None
    raw = m.group(0)
    groups = raw.split(".")[0].lstrip("+-").split(",")
    if len(groups) > 1:
        # a comma group must be 2 or 3 digits (Indian 1,23,45,678 or Western 1,234,567)
        if any(not g.isdigit() for g in groups) or any(len(g) not in (2, 3) for g in groups[1:]):
            return None
    try:
        value = float(raw.replace(",", ""))
    except ValueError:
        return None
    rest = s[m.end():]
    if re.match(r"\s*(lakh|lakhs|lac|lacs)\b", rest):
        value *= LAKH
    elif re.match(r"\s*(crore|crores|cr)\b", rest):
        value *= CRORE
    return value


def fmt_indian(amount, decimals=2):
    """4862960.5 -> '48,62,960.50'"""
    neg = amount < 0
    a = abs(round(amount, decimals))
    whole = int(a)
    frac = f"{a - whole:.{decimals}f}"[1:] if decimals else ""
    s = str(whole)
    if len(s) > 3:
        head, tail = s[:-3], s[-3:]
        parts = []
        while len(head) > 2:
            parts.insert(0, head[-2:])
            head = head[:-2]
        if head:
            parts.insert(0, head)
        s = ",".join(parts + [tail])
    return ("-" if neg else "") + s + frac


def fmt_inr(amount):
    """1_23_45_678 -> 'Rs 1.23 crore';  4_50_000 -> 'Rs 4.50 lakh'."""
    sign = "-" if amount < 0 else ""
    a = abs(amount)
    if a >= CRORE:
        return f"{sign}Rs {a / CRORE:.2f} crore"
    if a >= LAKH:
        return f"{sign}Rs {a / LAKH:.2f} lakh"
    return f"{sign}Rs {a:,.0f}"


def pct(part, whole):
    """Percentage, safe against division by zero."""
    return 0.0 if whole == 0 else 100.0 * part / whole
