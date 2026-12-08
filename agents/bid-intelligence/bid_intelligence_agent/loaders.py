"""Read the tender pack in data/: tender facts, BOQ, benchmark, registry, past tenders and bid PDFs."""

import csv
import glob
import json
import os
import re
from dataclasses import dataclass, field

from award_common import PdfDoc


@dataclass
class TenderPack:
    tender: dict
    boq: dict                    # item_id -> {item, unit, qty, spec_clause}
    market: dict                 # item_id -> row of market_prices.csv
    registry: dict               # supplier_id -> row
    registry_lines: list         # raw lines of the registry file (used as "pages" for citations)
    past_tenders: list
    bids: dict                   # bidder_id -> PdfDoc
    docs: dict = field(default_factory=dict)   # doc name -> PdfDoc or list of lines (for verify_citation)
    data_dir: str = ""


def _rows(path):
    with open(path, encoding="utf-8") as f:
        return list(csv.DictReader(f))


def load_pack(data_dir):
    with open(os.path.join(data_dir, "tender.json"), encoding="utf-8") as f:
        tender = json.load(f)
    boq = {r["item_id"]: {"item": r["item"], "unit": r["unit"], "qty": float(r["qty"]),
                          "spec_clause": r.get("spec_clause", "")}
           for r in _rows(os.path.join(data_dir, "boq.csv"))}
    market = {r["item_id"]: r for r in _rows(os.path.join(data_dir, "market_prices.csv"))}

    reg_path = os.path.join(data_dir, "supplier_registry.csv")
    registry, reg_lines = {}, []
    if os.path.exists(reg_path):
        with open(reg_path, encoding="utf-8") as f:
            reg_lines = f.read().splitlines()
        registry = {r["supplier_id"]: r for r in _rows(reg_path)}

    past_path = os.path.join(data_dir, "past_tenders.csv")
    past = _rows(past_path) if os.path.exists(past_path) else []

    bids = {}
    for path in sorted(glob.glob(os.path.join(data_dir, "bids", "*.pdf"))):
        m = re.match(r"Bid_([A-Za-z0-9]+)\.pdf$", os.path.basename(path))
        if m:
            bids[m.group(1)] = PdfDoc(path)

    docs = {d.name: d for d in bids.values()}
    docs["supplier_registry.csv"] = reg_lines
    return TenderPack(tender, boq, market, registry, reg_lines, past, bids, docs, data_dir)
