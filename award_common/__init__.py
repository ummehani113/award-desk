"""
Shared pieces for every Award Desk agent.

    Figure            one number + unit + source + confidence (same as the negotiation agent)
    Evidence          where a finding came from: document, page, exact quote
    verify_citation   checks the quote is really on that page before a finding is accepted
    parse_inr         reads Indian money formats ("1,23,45,678.50", "Rs 4.5 lakh", "2.1 crore")
    PdfDoc            page texts of a PDF, read once
    make_llm          optional local AI model (Ollama), off by default
"""

from .evidence import Evidence, verify_citation, CitationLog
from .money import parse_inr, fmt_inr, fmt_indian, pct, LAKH, CRORE
from .pdfdoc import PdfDoc
from .schemas import Figure
from .llm import make_llm

__all__ = ["Evidence", "verify_citation", "CitationLog", "parse_inr", "fmt_inr", "fmt_indian",
           "pct", "LAKH", "CRORE", "PdfDoc", "Figure", "make_llm"]
