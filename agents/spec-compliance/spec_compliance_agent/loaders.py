"""Read the spec pack in data/: BOQ, benchmark, bid lines (agent 1 format), spec, submittals, catalogue."""

import csv
import glob
import json
import os
import re
from dataclasses import dataclass, field

from award_common import PdfDoc


@dataclass
class SpecPack:
    boq: dict
    market: dict
    bid_lines: dict          # bidder -> item_id -> line (agent 1 format)
    spec: PdfDoc
    datasheets: dict         # (bidder, item_id) -> PdfDoc
    mtcs: dict               # bidder -> PdfDoc
    catalogue: dict          # product_id -> {item_id, make, model, lead_time_weeks, params: {name: (value, unit)}}
    docs: dict = field(default_factory=dict)
    data_dir: str = ""


def _rows(path):
    with open(path, encoding="utf-8") as f:
        return list(csv.DictReader(f))


def load_pack(data_dir):
    boq = {r["item_id"]: {"item": r["item"], "unit": r["unit"], "qty": float(r["qty"]), "spec_clause": r["spec_clause"]}
           for r in _rows(os.path.join(data_dir, "boq.csv"))}
    market = {r["item_id"]: float(r["market_rate_inr"]) for r in _rows(os.path.join(data_dir, "market_prices.csv"))}
    with open(os.path.join(data_dir, "bid_lines.json"), encoding="utf-8") as f:
        raw = json.load(f)
    bid_lines = {b: {l["item_id"]: l for l in lines} for b, lines in raw["bidders"].items()}
    spec = PdfDoc(os.path.join(data_dir, "spec", "spec.pdf"))
    datasheets, mtcs = {}, {}
    for path in sorted(glob.glob(os.path.join(data_dir, "submittals", "*.pdf"))):
        name = os.path.basename(path)
        m = re.match(r"([A-Za-z0-9]+)_(I\d+)(_MTC)?\.pdf$", name)
        if not m:
            continue
        if m.group(3):
            mtcs[m.group(1)] = PdfDoc(path)
        else:
            datasheets[(m.group(1), m.group(2))] = PdfDoc(path)
    catalogue = {}
    cat_path = os.path.join(data_dir, "product_catalogue.csv")
    if os.path.exists(cat_path):
        for r in _rows(cat_path):
            p = catalogue.setdefault(r["product_id"], {"item_id": r["item_id"], "make": r["make"], "model": r["model"],
                                                       "lead_time_weeks": float(r["lead_time_weeks"]), "params": {}})
            p["params"][r["param"]] = (r["value"], r["unit"])
    docs = {spec.name: spec, **{d.name: d for d in datasheets.values()}, **{d.name: d for d in mtcs.values()}}
    return SpecPack(boq, market, bid_lines, spec, datasheets, mtcs, catalogue, docs, data_dir)
