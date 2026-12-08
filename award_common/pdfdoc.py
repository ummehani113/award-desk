"""Read a PDF once: page texts, tables and metadata (pdfplumber). Pages are numbered from 1."""

import os

import pdfplumber


class PdfDoc:
    def __init__(self, path):
        self.path = path
        self.name = os.path.basename(path)
        self.pages, self.tables = [], []
        with pdfplumber.open(path) as pdf:
            self.metadata = dict(pdf.metadata or {})
            for page in pdf.pages:
                self.pages.append(page.extract_text() or "")
                self.tables.append(page.extract_tables() or [])
        self.has_text = any(p.strip() for p in self.pages)

    def page_text(self, page_no):
        return self.pages[page_no - 1] if 1 <= page_no <= len(self.pages) else ""

    def __len__(self):
        return len(self.pages)
