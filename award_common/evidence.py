"""
Evidence and the citation check.

Every finding an agent reports carries Evidence(doc, page, quote). Before the
finding is accepted, verify_citation() checks that the quote is really on that
page of that document (after normalising spaces and case). If it is not, the
finding is DROPPED and logged; it is never "fixed up".

This is the agent's main defence against made-up sources.
"""

import re
from dataclasses import dataclass, asdict


def _norm(s):
    return re.sub(r"\s+", " ", (s or "")).strip().lower()


@dataclass
class Evidence:
    doc: str
    page: int
    quote: str
    verified: bool = False

    def to_dict(self):
        return asdict(self)

    def cite(self):
        return f"{self.doc}, p.{self.page}: \"{self.quote}\""


def verify_citation(evidence, docs):
    """docs: {doc name: PdfDoc or list of page strings}. Sets evidence.verified and returns it."""
    doc = docs.get(evidence.doc)
    if doc is None or not evidence.quote:
        evidence.verified = False
        return False
    pages = doc.pages if hasattr(doc, "pages") else doc
    text = pages[evidence.page - 1] if 1 <= evidence.page <= len(pages) else ""
    evidence.verified = _norm(evidence.quote) in _norm(text)
    return evidence.verified


class CitationLog:
    """Counts accepted and rejected citations, for the report and the evaluation."""

    def __init__(self):
        self.accepted, self.rejected = 0, []

    def check(self, evidence, docs, what=""):
        ok = verify_citation(evidence, docs)
        if ok:
            self.accepted += 1
        else:
            self.rejected.append({"what": what, **evidence.to_dict()})
        return ok

    def summary(self):
        return {"citations_accepted": self.accepted, "citations_rejected": len(self.rejected),
                "rejected": self.rejected}
