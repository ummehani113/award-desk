"""
Generate a SYNTHETIC spec + submittal pack, with planted deviations and an answer key.

Everything is made up for the hackathon demo. Suppliers, makes and models are fictional.
Requirement values are written into OUR synthetic spec; where a clause names an Indian
Standard (IS 1786 for rebar, IS 2062 for structural steel ...), the values follow that
standard as we understand it and must be checked against the standard itself before real use.

Scenarios
    main     the demo. Bid lines are the negotiation agent's bids_line_items.csv.
             A quotes Fe500 (spec needs Fe500D) and one heat's elongation is below 16%;
             B states its generator in kWe with no power factor (can't be checked), quotes a
             90-minute fire seal (needs 120) and sends no tray datasheet; D's UPS datasheet says
             400 kVA while its bid line says 500 kVA; D's transformer impedance is outside tolerance.
             C complies everywhere (and states the fire rating as "2 h", which must convert).
    swapped  new seed, traps moved to other bidders, other parameter names, other units.
    clean    every submittal complies (in varied names and units). Nothing should be flagged.

Outputs (--out): boq.csv, market_prices.csv, bid_lines.json, spec/spec.pdf, submittals/*.pdf,
                 product_catalogue.csv
Answer key (--truth-out): answer_key.json  (the agent never reads it)
"""

import argparse
import csv
import json
import os
import random

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

ITEMS = [
    ("I01", "TMT steel bars Fe500D, 16 mm and 25 mm", "tonne", 1800, 58_000),
    ("I02", "OPC 53 grade cement", "bag", 40000, 380),
    ("I03", "Ready-mix concrete M35", "m3", 12000, 6_800),
    ("I04", "Structural steel roof beams", "tonne", 600, 78_000),
    ("I05", "11 kV/433 V dry-type transformer, 2.5 MVA", "unit", 6, 3_800_000),
    ("I06", "Diesel generator set, 2,000 kVA", "unit", 6, 19_000_000),
    ("I07", "Modular UPS, 500 kVA", "unit", 12, 4_500_000),
    ("I08", "LT XLPE copper power cable", "km", 25, 2_800_000),
    ("I09", "Galvanised cable trays", "m", 8000, 1_400),
    ("I10", "Fire-rated cable sealing", "set", 400, 12_000),
]
ITEM = {i[0]: i for i in ITEMS}

# Spec: clause, title, rows of (key, parameter, requirement, unit, M/D)
SPEC = {
    "I01": ("3.2", "Reinforcement steel", "TMT bars shall conform to IS 1786. Mill test certificates shall be "
            "submitted for every heat.", [
        ("grade", "Grade", "Fe500D or better", "", "M"),
        ("proof_stress", "0.2% proof stress", "not less than 500", "N/mm2", "M"),
        ("ts_ys_ratio", "Tensile strength / 0.2% proof stress", "not less than 1.10", "", "M"),
        ("elongation", "Elongation", "not less than 16", "%", "M")]),
    "I02": ("3.3", "Cement", "Ordinary Portland cement conforming to IS 269.", [
        ("grade", "Grade", "OPC 53 or better", "", "M"),
        ("compressive_28d", "28-day compressive strength", "not less than 53", "MPa", "M")]),
    "I03": ("3.4", "Ready-mix concrete", "Design mix concrete from an approved RMC plant.", [
        ("grade", "Concrete grade", "M35 or better", "", "M"),
        ("wc_ratio", "Water-cement ratio", "not more than 0.45", "", "M"),
        ("slump", "Slump", "100 +/- 25", "mm", "D")]),
    "I04": ("3.5", "Structural steel", "Hot-rolled sections conforming to IS 2062.", [
        ("grade", "Steel grade", "E250 or better", "", "M")]),
    "I05": ("4.1", "Dry-type transformer", "Indoor transformer for the data hall substation.", [
        ("rating", "Rating", "not less than 2.5", "MVA", "M"),
        ("hv", "Primary voltage", "11", "kV", "M"),
        ("lv", "Secondary voltage", "433", "V", "M"),
        ("type", "Type", "Dry type, cast resin", "", "M"),
        ("vector", "Vector group", "Dyn11", "", "M"),
        ("impedance", "Impedance", "6.25 +/- 10%", "%", "M")]),
    "I06": ("4.2", "Diesel generator set", "Standby power for the data hall; prime rating at 0.8 power factor.", [
        ("rating", "Prime rating", "not less than 2000", "kVA", "M"),
        ("voltage", "Output voltage", "415", "V", "M"),
        ("frequency", "Frequency", "50", "Hz", "M"),
        ("emission", "Emission norms", "CPCB IV+ or better", "", "M"),
        ("noise", "Noise level at 1 m", "not more than 75", "dB(A)", "M")]),
    "I07": ("4.3", "Modular UPS", "Online double-conversion modular UPS.", [
        ("rating", "Rating", "not less than 500", "kVA", "M"),
        ("efficiency", "Efficiency (double conversion)", "not less than 96", "%", "M"),
        ("backup", "Battery backup at full load", "not less than 10", "min", "M"),
        ("hot_swap", "Hot-swappable modules", "Yes", "", "D")]),
    "I08": ("4.4", "LT power cable", "1.1 kV grade cable conforming to IS 7098 (Part 1).", [
        ("conductor", "Conductor", "Copper", "", "M"),
        ("insulation", "Insulation", "XLPE", "", "M"),
        ("voltage_grade", "Voltage grade", "1.1", "kV", "M"),
        ("armour", "Armoured", "Yes", "", "M"),
        ("sheath", "Outer sheath", "FRLS", "", "M")]),
    "I09": ("4.5", "Cable trays", "Perforated cable trays with accessories.", [
        ("finish", "Finish", "Hot-dip galvanised", "", "M"),
        ("zinc", "Zinc coating", "not less than 610", "g/m2", "M"),
        ("thickness", "Sheet thickness", "not less than 2", "mm", "M")]),
    "I10": ("4.6", "Fire-rated cable sealing", "Sealing of cable openings in fire-rated walls and floors.", [
        ("fire_rating", "Fire rating", "not less than 120", "min", "M"),
        ("make", "Make", "Reputed make", "", "D")]),
}

# Names the GENERATOR uses on datasheets (the held-out names in eval/ are never used here)
NAMES = {
    ("I01", "grade"): ["Grade", "Steel grade", "Grade of steel"],
    ("I02", "grade"): ["Grade", "Cement grade", "Type / grade"],
    ("I02", "compressive_28d"): ["28-day compressive strength", "Compressive strength (28 days)", "Strength at 28 days"],
    ("I03", "grade"): ["Concrete grade", "Grade of concrete", "Mix grade"],
    ("I03", "wc_ratio"): ["Water-cement ratio", "w/c ratio", "Max. water cement ratio"],
    ("I03", "slump"): ["Slump", "Slump at site", "Workability (slump)"],
    ("I04", "grade"): ["Steel grade", "Grade", "Material grade"],
    ("I05", "rating"): ["Rating", "Rated power", "Capacity"],
    ("I05", "hv"): ["Primary voltage", "HV voltage", "Rated HV"],
    ("I05", "lv"): ["Secondary voltage", "LV voltage", "Rated LV"],
    ("I05", "type"): ["Type", "Construction", "Transformer type"],
    ("I05", "vector"): ["Vector group", "Vector grp", "Connection symbol"],
    ("I05", "impedance"): ["Impedance", "Impedance voltage", "% Z"],
    ("I06", "rating"): ["Prime rating", "Rated output", "Prime power"],
    ("I06", "voltage"): ["Output voltage", "Voltage", "Rated voltage"],
    ("I06", "frequency"): ["Frequency", "Rated frequency", "Hz"],
    ("I06", "emission"): ["Emission norms", "Emission", "CPCB compliance"],
    ("I06", "noise"): ["Noise level at 1 m", "Noise level", "Sound level at 1 m"],
    ("I07", "rating"): ["Rating", "Rated capacity", "Capacity"],
    ("I07", "efficiency"): ["Efficiency (double conversion)", "Efficiency", "Online efficiency"],
    ("I07", "backup"): ["Battery backup at full load", "Backup time", "Battery backup"],
    ("I07", "hot_swap"): ["Hot-swappable modules", "Hot swap", "Module hot-swap"],
    ("I08", "conductor"): ["Conductor", "Conductor type", "Conductor"],
    ("I08", "insulation"): ["Insulation", "Insulation material", "Insulation type"],
    ("I08", "voltage_grade"): ["Voltage grade", "Rated voltage", "Voltage rating"],
    ("I08", "armour"): ["Armoured", "Armouring", "Armour"],
    ("I08", "sheath"): ["Outer sheath", "Sheath", "Outer sheath material"],
    ("I09", "finish"): ["Finish", "Surface finish", "Coating type"],
    ("I09", "zinc"): ["Zinc coating", "Coating mass", "Zinc coating weight"],
    ("I09", "thickness"): ["Sheet thickness", "Thickness", "Material thickness"],
    ("I10", "fire_rating"): ["Fire rating", "FRR", "Fire rating (integrity)"],
    ("I10", "make"): ["Make", "Manufacturer", "Brand"],
}

# Compliant default values: (value text, unit) per naming style 0/1/2 (units vary on purpose)
GOOD = {
    ("I01", "grade"): [("Fe500D", "")] * 3,
    ("I02", "grade"): [("OPC 53", ""), ("53 grade OPC", ""), ("OPC 53", "")],
    ("I02", "compressive_28d"): [("56", "MPa"), ("57", "N/mm2"), ("55.5", "MPa")],
    ("I03", "grade"): [("M35", ""), ("M40", ""), ("M35", "")],
    ("I03", "wc_ratio"): [("0.42", ""), ("0.40", ""), ("0.43", "")],
    ("I03", "slump"): [("100", "mm"), ("110", "mm"), ("90", "mm")],
    ("I04", "grade"): [("E250", ""), ("E350", ""), ("E250 BR", "")],
    ("I05", "rating"): [("2.5", "MVA"), ("2500", "kVA"), ("2,500", "kVA")],
    ("I05", "hv"): [("11", "kV"), ("11000", "V"), ("11", "kV")],
    ("I05", "lv"): [("433", "V"), ("0.433", "kV"), ("433", "V")],
    ("I05", "type"): [("Dry type, cast resin", ""), ("Cast resin dry type", ""), ("Dry type cast resin", "")],
    ("I05", "vector"): [("Dyn11", "")] * 3,
    ("I05", "impedance"): [("6.25", "%"), ("6.0", "%"), ("6.5", "%")],
    ("I06", "rating"): [("2000", "kVA"), ("2.0", "MVA"), ("2,000", "kVA")],
    ("I06", "voltage"): [("415", "V")] * 3,
    ("I06", "frequency"): [("50", "Hz")] * 3,
    ("I06", "emission"): [("CPCB IV+", "")] * 3,
    ("I06", "noise"): [("75", "dB(A)"), ("72", "dB(A)"), ("74", "dB(A)")],
    ("I07", "rating"): [("500", "kVA"), ("500", "kVA"), ("0.5", "MVA")],
    ("I07", "efficiency"): [("96.4", "%"), ("96.1", "%"), ("97.0", "%")],
    ("I07", "backup"): [("10", "min"), ("15", "min"), ("0.25", "h")],
    ("I07", "hot_swap"): [("Yes", "")] * 3,
    ("I08", "conductor"): [("Copper", ""), ("Annealed copper", ""), ("Cu", "")],
    ("I08", "insulation"): [("XLPE", "")] * 3,
    ("I08", "voltage_grade"): [("1.1", "kV"), ("1100", "V"), ("1.1", "kV")],
    ("I08", "armour"): [("Yes", ""), ("Galvanised steel wire armoured", ""), ("Yes", "")],
    ("I08", "sheath"): [("FRLS PVC", ""), ("FRLS", ""), ("PVC ST2, FRLS", "")],
    ("I09", "finish"): [("Hot-dip galvanised", ""), ("Hot dip galvanized", ""), ("HDG", "")],
    ("I09", "zinc"): [("610", "g/m2"), ("650", "g/m2"), ("610", "g/m2")],
    ("I09", "thickness"): [("2.0", "mm"), ("2.5", "mm"), ("2", "mm")],
    ("I10", "fire_rating"): [("120", "min"), ("2", "h"), ("120", "min")],
    ("I10", "make"): [("SealTech (fictional)", ""), ("FireStop Co (fictional)", ""), ("SealTech (fictional)", "")],
}
MTC_GOOD = [(535, 610, 18.5), (528, 598, 17.2), (541, 615, 19.0)]          # proof, UTS, elongation per heat

MAKES = ["Alpha Works", "Bharat Equip", "Coastal Power", "Deccan Steel", "Everest Elec", "Falcon Systems"]

MAIN_BID_LINES = {  # bidder -> item -> (description as quoted, unit rate, page)  = bids_line_items.csv
    "A": {"I01": ("TMT steel bars Fe500, 16 mm and 25 mm", 54520.0, 4), "I02": ("OPC 53 grade cement", 353.4, 4),
          "I03": ("Ready-mix concrete M35", 6324.0, 5), "I04": ("Structural steel roof beams", 73320.0, 5),
          "I05": ("11 kV/433 V dry-type transformer, 2.5 MVA", 3534000.0, 6),
          "I06": ("Diesel generator set, 2,000 kVA", 17670000.0, 6), "I07": ("Modular UPS, 500 kVA", 4185000.0, 7),
          "I08": ("LT XLPE copper power cable", 2632000.0, 7), "I09": ("Galvanised cabel trays", 1387.5, 8)},
    "B": {"I01": ("TMT steel bars Fe500D, 16 mm and 25 mm", 55100.0, 3), "I02": ("OPC 53 grade cement", 361.0, 3),
          "I03": ("Ready-mix concrete M35", 6392.0, 3), "I04": ("Structural steel roof beams", 74100.0, 4),
          "I05": ("11 kV/433 V dry-type transformer, 2.5 MVA", 3572000.0, 5),
          "I06": ("Diesel generator set, 2,000 kVA", 17290000.0, 5), "I07": ("Modular UPS, 500 kVA", 4230000.0, 6),
          "I08": ("LT XLPE copper power cable", 2660000.0, 6), "I09": ("Galvanised cable trays", 1330.0, 7),
          "I10": ("Fire-rated cable sealing", 11400.0, 7)},
    "C": {"I01": ("TMT steel bars Fe500D, 16 mm and 25 mm", 55680.0, 5), "I02": ("OPC 53 grade cement", 364.8, 5),
          "I03": ("Ready-mix concrete M35", 6460.0, 6), "I04": ("Structural steel roof beams", 74880.0, 6),
          "I05": ("11 kV/433 V dry-type transformer, 2.5 MVA", 3610000.0, 7),
          "I06": ("Diesel generator set, 2,000 kVA", 18050000.0, 7), "I07": ("Modular UPS, 500 kVA", 4230000.0, 8),
          "I08": ("LT XLPE copper power cable", 2688000.0, 8), "I09": ("Galvanised cable trays", 1344.0, 9),
          "I10": ("Fire-rated cable sealing", 11400.0, 9)},
    "D": {"I01": ("TMT steel bars Fe500D, 16 mm and 25 mm", 55883.0, 3), "I02": ("OPC 53 grade cement", 362.22, 3),
          "I03": ("Ready-mix concrete M35", 6481.76, 4), "I04": ("Structural steel roof beams", 75153.0, 4),
          "I05": ("11 kV/433 V dry-type transformer, 2.5 MVA", 3622160.0, 5),
          "I06": ("Diesel generator set, 2,000 kVA", 18110800.0, 5), "I07": ("Modular UPS, 500 kVA", 4289400.0, 6),
          "I08": ("LT XLPE copper power cable", 2697800.0, 6), "I09": ("Galvanised cabel trays", 1387.5, 7)},
}

CATALOGUE = [
    # product, item, make, model, lead weeks, {param: (value, unit)}
    ("P01", "I01", "Deccan Steel (fictional)", "DS-TMT 500D", 3, {"grade": ("Fe500D", ""), "proof_stress": ("530", "N/mm2"),
                                                                    "ts_ys_ratio": ("1.14", ""), "elongation": ("18", "%")}),
    ("P02", "I01", "Everest Rolling (fictional)", "ER-550D", 4, {"grade": ("Fe550D", ""), "proof_stress": ("575", "N/mm2"),
                                                                   "ts_ys_ratio": ("1.12", ""), "elongation": ("16.5", "%")}),
    ("P03", "I01", "Budget Bars (fictional)", "BB-500", 2, {"grade": ("Fe500", ""), "proof_stress": ("520", "N/mm2"),
                                                             "ts_ys_ratio": ("1.09", ""), "elongation": ("13", "%")}),
    ("P04", "I07", "Falcon Systems (fictional)", "FS-M400", 8, {"rating": ("400", "kVA"), "efficiency": ("96.5", "%"),
                                                                 "backup": ("12", "min"), "hot_swap": ("Yes", "")}),
    ("P05", "I07", "Falcon Systems (fictional)", "FS-M500", 10, {"rating": ("500", "kVA"), "efficiency": ("96.6", "%"),
                                                                  "backup": ("10", "min"), "hot_swap": ("Yes", "")}),
    ("P06", "I07", "Coastal Power (fictional)", "CP-600X", 14, {"rating": ("600", "kVA"), "efficiency": ("95.5", "%"),
                                                                 "backup": ("15", "min"), "hot_swap": ("Yes", "")}),
    ("P07", "I06", "Bharat Equip (fictional)", "BE-2000P", 20, {"rating": ("2000", "kVA"), "voltage": ("415", "V"),
                                                                 "frequency": ("50", "Hz"), "emission": ("CPCB IV+", ""),
                                                                 "noise": ("74", "dB(A)")}),
    ("P08", "I06", "Alpha Works (fictional)", "AW-2250", 16, {"rating": ("2250", "kVA"), "voltage": ("415", "V"),
                                                               "frequency": ("50", "Hz"), "emission": ("CPCB II", ""),
                                                               "noise": ("78", "dB(A)")}),
    ("P09", "I10", "SealTech (fictional)", "ST-120", 4, {"fire_rating": ("120", "min")}),
    ("P10", "I10", "FireStop Co (fictional)", "FS-240", 5, {"fire_rating": ("4", "h")}),
    ("P11", "I05", "Everest Elec (fictional)", "EE-2500CR", 16, {"rating": ("2.5", "MVA"), "hv": ("11", "kV"),
                                                                  "lv": ("433", "V"), "type": ("Dry type, cast resin", ""),
                                                                  "vector": ("Dyn11", ""), "impedance": ("6.25", "%")}),
    ("P12", "I09", "Alpha Works (fictional)", "AW-CT610", 5, {"finish": ("Hot-dip galvanised", ""), "zinc": ("610", "g/m2"),
                                                               "thickness": ("2", "mm")}),
    ("P13", "I08", "Coastal Power (fictional)", "CP-XLPE-Cu", 10, {"conductor": ("Copper", ""), "insulation": ("XLPE", ""),
                                                                    "voltage_grade": ("1.1", "kV"), "armour": ("Yes", ""),
                                                                    "sheath": ("FRLS", "")}),
]


def fmt_indian(x):
    a = round(abs(x), 2)
    whole, frac = int(a), f"{a - int(a):.2f}"[1:]
    s = str(whole)
    if len(s) > 3:
        head, tail, parts = s[:-3], s[-3:], []
        while len(head) > 2:
            parts.insert(0, head[-2:])
            head = head[:-2]
        if head:
            parts.insert(0, head)
        s = ",".join(parts + [tail])
    return s + frac


def _table(rows):
    t = Table(rows, repeatRows=1)
    t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.5, colors.grey), ("FONTSIZE", (0, 0), (-1, -1), 8)]))
    return t


def build_spec(path):
    st = getSampleStyleSheet()
    story = [Paragraph("Technical specification", st["Title"]),
             Paragraph("Tender DDPL-MAH-DH1-2026-07, Structural and power materials for Data Hall 1 (synthetic)",
                       st["Normal"]),
             Paragraph("M = mandatory, D = desirable. A desirable item that is not met does not disqualify a bid.",
                       st["Normal"])]
    for k, (item_id, (clause, title, prose, rows)) in enumerate(SPEC.items()):
        if k % 3 == 0:
            story.append(PageBreak())
        story += [Spacer(1, 10), Paragraph(f"Clause {clause} {title} (BOQ item {item_id})", st["Heading3"]),
                  Paragraph(prose, st["Normal"]), Spacer(1, 4),
                  _table([["Parameter", "Requirement", "Unit", "M/D"]] + [[p, r, u, md] for _, p, r, u, md in rows])]
    SimpleDocTemplate(path, pagesize=A4, title="Technical specification").build(story)


def build_datasheet(path, bidder, item_id, make, model, params, style):
    st = getSampleStyleSheet()
    story = [Paragraph(f"Technical datasheet: {ITEM[item_id][1]}", st["Heading2"]),
             Paragraph(f"Submitted by Demo Supplier {bidder} (fictional). Manufacturer: {make}. Model: {model}.",
                       st["Normal"]), Spacer(1, 8)]
    if style == 1:
        rows = [["Parameter", "Specification"]] + [[n, f"{v} {u}".strip()] for n, v, u in params]
    else:
        rows = [["Parameter", "Value", "Unit"]] + [[n, v, u] for n, v, u in params]
    story.append(_table(rows))
    SimpleDocTemplate(path, pagesize=A4, title=f"Datasheet {bidder} {item_id}").build(story)


def build_mtc(path, bidder, heats):
    st = getSampleStyleSheet()
    rows = [["Heat no.", "0.2% proof stress (N/mm2)", "Tensile strength (N/mm2)", "Elongation (%)"]]
    rows += [[f"H{bidder}{k:03d}", str(p), str(t), str(e)] for k, (p, t, e) in enumerate(heats, start=101)]
    story = [Paragraph("Mill test certificate", st["Heading2"]),
             Paragraph(f"Product: TMT bars, as supplied by Demo Supplier {bidder} (fictional).", st["Normal"]),
             Spacer(1, 8), _table(rows)]
    SimpleDocTemplate(path, pagesize=A4, title=f"MTC {bidder}").build(story)


def submittal_params(item_id, style, overrides):
    out = []
    for key, *_ in SPEC[item_id][3]:
        if (item_id, key) not in NAMES:   # rebar strength values come from the mill test certificate
            continue
        if overrides.get(key) == "OMIT":
            continue
        name = NAMES[(item_id, key)][style]
        v, u = overrides.get(key) or GOOD[(item_id, key)][style]
        out.append((name, v, u))
    return out + overrides.get("_extra", [])


def plan(scenario, rng):
    """Per bidder: style, bid lines, item -> overrides; plus the answer key facts."""
    facts = []
    if scenario == "main":
        lines = {b: {i: {"description_as_quoted": d, "unit_rate_inr": r, "qty": ITEM[i][3],
                         "source_page": f"Bid {b}, p.{p}"} for i, (d, r, p) in v.items()}
                 for b, v in MAIN_BID_LINES.items()}
        styles = {"A": 0, "B": 1, "C": 2, "D": 0}
        ov = {b: {} for b in "ABCD"}
        ov["A"]["I01"] = {"grade": ("Fe500", "")}
        ov["A"]["_mtc"] = [(535, 590, 17.0), (522, 580, 14.5), (530, 585, 16.8)]
        ov["B"]["I06"] = {"rating": ("1,600", "kWe")}
        ov["B"]["I10"] = {"fire_rating": ("90", "min")}
        ov["B"]["_missing"] = ["I09"]
        ov["D"]["I07"] = {"rating": ("400", "kVA")}
        ov["D"]["I05"] = {"impedance": ("7.2", "%")}
        ov["C"]["I10"] = {"fire_rating": ("2", "h")}
        facts = [("A", "I01", "grade", "deviates"), ("A", "I01", "elongation", "deviates"),
                 ("B", "I06", "rating", "not_checkable"), ("B", "I10", "fire_rating", "deviates"),
                 ("B", "I09", "*", "missing_submittal"), ("D", "I07", "rating", "deviates"),
                 ("D", "I07", "rating", "conflicting"), ("D", "I05", "impedance", "deviates")]
        return lines, styles, ov, facts

    lines = {}
    for b in "ABCD":
        lines[b] = {i: {"description_as_quoted": n, "unit_rate_inr": round(m * rng.uniform(0.92, 0.985), 2),
                        "qty": q, "source_page": f"Bid {b}, p.{3 + k // 2}"}
                    for k, (i, n, u, q, m) in enumerate(ITEMS)}
    styles = {b: rng.choice([0, 1, 2]) for b in "ABCD"}
    ov = {b: {} for b in "ABCD"}
    if scenario == "clean":
        return lines, styles, ov, facts
    lines["C"]["I01"]["description_as_quoted"] = "TMT steel bars Fe500, 16 mm and 25 mm"
    ov["C"]["I01"] = {"grade": ("Fe500", "")}
    ov["C"]["_mtc"] = [(530, 562, 17.5), (540, 575, 18.0), (526, 560, 17.1)]          # ratio 1.06
    ov["B"]["I07"] = {"rating": ("400", "kVA")}
    ov["A"]["I06"] = {"rating": ("1,600", "kW"), "_extra": [("Power factor", "0.8", "")]}  # converts: complies
    ov["D"]["I09"] = {"zinc": ("450", "g/m2")}
    ov["A"]["I05"] = {"type": ("Oil filled, ONAN", "")}
    ov["D"]["I08"] = {"conductor": ("Aluminium", "")}
    ov["B"]["_missing"] = ["I05"]
    facts = [("C", "I01", "grade", "deviates"), ("C", "I01", "ts_ys_ratio", "deviates"),
             ("B", "I07", "rating", "deviates"), ("B", "I07", "rating", "conflicting"),
             ("D", "I09", "zinc", "deviates"), ("A", "I05", "type", "deviates"),
             ("D", "I08", "conductor", "deviates"), ("B", "I05", "*", "missing_submittal")]
    return lines, styles, ov, facts


def generate(out, truth_out, scenario="main", seed=42):
    rng = random.Random(seed)
    for sub in ("spec", "submittals"):
        os.makedirs(os.path.join(out, sub), exist_ok=True)
    os.makedirs(truth_out, exist_ok=True)
    lines, styles, ov, facts = plan(scenario, rng)

    with open(os.path.join(out, "boq.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["item_id", "item", "unit", "qty", "spec_clause"])
        for i, n, u, q, _ in ITEMS:
            w.writerow([i, n, u, q, SPEC[i][0]])
    with open(os.path.join(out, "market_prices.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["item_id", "item", "unit", "qty", "market_rate_inr", "source", "confidence"])
        for i, n, u, q, m in ITEMS:
            w.writerow([i, n, u, q, m, "SYNTHETIC benchmark for a COMPLIANT product. Production: public price "
                                       "index / buyer's recent POs", "medium"])
    with open(os.path.join(out, "bid_lines.json"), "w", encoding="utf-8") as f:
        json.dump({"note": "Same format as the bid intelligence agent's line_items (agent 1 output).",
                   "bidders": {b: [{"item_id": i, **v} for i, v in d.items()] for b, d in lines.items()}}, f, indent=1)
    with open(os.path.join(out, "product_catalogue.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["product_id", "item_id", "make", "model", "lead_time_weeks", "param", "value", "unit", "source"])
        for pid, item, make, model, lead, params in CATALOGUE:
            for k, (v, u) in params.items():
                w.writerow([pid, item, make, model, lead, k, v, u,
                            "SYNTHETIC catalogue (fictional makes). Production: OEM datasheets"])

    build_spec(os.path.join(out, "spec", "spec.pdf"))
    for b in "ABCD":
        style = styles[b]
        for item_id in lines[b]:
            if item_id in ov[b].get("_missing", []):
                continue
            make = f"{rng.choice(MAKES)} (fictional)"
            params = submittal_params(item_id, style, ov[b].get(item_id, {}))
            build_datasheet(os.path.join(out, "submittals", f"{b}_{item_id}.pdf"), b, item_id, make,
                            f"{b}{item_id}-{rng.randint(100, 999)}", params, style)
        if "I01" in lines[b]:
            build_mtc(os.path.join(out, "submittals", f"{b}_I01_MTC.pdf"), b, ov[b].get("_mtc", MTC_GOOD))
    with open(os.path.join(truth_out, "answer_key.json"), "w", encoding="utf-8") as f:
        json.dump({"scenario": scenario, "seed": seed,
                   "findings": [{"bidder": b, "item_id": i, "param": p, "status": s} for b, i, p, s in facts],
                   "note": "Hidden answer key. The agent never reads this file. Every other requirement complies."},
                  f, indent=2)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--scenario", default="main", choices=["main", "swapped", "clean"])
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--out", default=HERE)
    ap.add_argument("--truth-out", default=os.path.join(ROOT, "eval"))
    a = ap.parse_args()
    generate(a.out, a.truth_out, a.scenario, a.seed)
    print(f"Wrote {a.scenario} spec pack to {a.out}; answer key to {a.truth_out}")
