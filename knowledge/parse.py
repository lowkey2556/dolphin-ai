"""Parse SMS PDFs with PyMuPDF into numbered-paragraph chunks.

Document id, title and tags come from the PDF metadata (set when the PDF is
built). A section heading is a large-font line "N Heading". A chunk starts at
each numbered paragraph "N.M ..." that belongs to the current heading; text
under a heading before its first paragraph (intros, tables) is its own chunk.
"""

import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

import pymupdf

HEADING = re.compile(r"^(\d{1,2})\s+(\S.*)$")
PARAGRAPH = re.compile(r"^(\d{1,2})\.(\d{1,2})\s+(\S.*)$")
SKIP = ("SAMPLE, not a company SMS",)
HEADING_MIN_SIZE = 11.5


@dataclass
class Chunk:
    section: str          # "4.2", or "4" for text before the first paragraph
    heading: str          # "4 How to test"
    page: int
    lines: list[str] = field(default_factory=list)

    @property
    def text(self) -> str:
        # NFKC turns PDF ligatures (e.g. "ﬁ") back into plain letters for search.
        return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", " ".join(self.lines))).strip()


@dataclass
class ParsedDoc:
    doc_id: str
    title: str
    tags: list[str]
    revision: str | None
    chunks: list[Chunk]


def _lines(doc: pymupdf.Document):
    for page_no, page in enumerate(doc, 1):
        for block in page.get_text("dict")["blocks"]:
            for line in block.get("lines", []):
                spans = line["spans"]
                # NFKC also fixes ligatures in headings.
                text = unicodedata.normalize("NFKC", "".join(s["text"] for s in spans)).strip()
                if text:
                    yield page_no, text, max(s["size"] for s in spans)


def parse_pdf(path: Path) -> ParsedDoc:
    doc = pymupdf.open(path)
    meta = doc.metadata or {}
    # Title metadata is "SMS-ESE-03 Title (SAMPLE)".
    raw_title = (meta.get("title") or path.stem).strip()
    doc_id, _, title = raw_title.partition(" ")
    title = title.removesuffix("(SAMPLE)").strip()
    tags = [t for t in (meta.get("keywords") or "").split(",") if t]
    footer = re.compile(rf"^{re.escape(doc_id)}\s+rev\s+(.*?)\s+page \d+ of \d+$")

    chunks: list[Chunk] = []
    heading: str | None = None
    major: str | None = None
    current: Chunk | None = None
    revision = None
    for page_no, text, size in _lines(doc):
        if text in SKIP:
            continue
        m = footer.match(text)
        if m:
            revision = m.group(1)
            continue
        h = HEADING.match(text)
        if h and size >= HEADING_MIN_SIZE:
            major, heading = h.group(1), text
            current = Chunk(section=major, heading=heading, page=page_no)
            chunks.append(current)
            continue
        if heading is None:
            continue   # title block and preamble before section 1
        p = PARAGRAPH.match(text)
        if p and p.group(1) == major:
            current = Chunk(section=f"{p.group(1)}.{p.group(2)}", heading=heading, page=page_no,
                            lines=[p.group(3)])
            chunks.append(current)
            continue
        current.lines.append(text)
    doc.close()
    return ParsedDoc(doc_id=doc_id, title=title, tags=tags, revision=revision,
                     chunks=[c for c in chunks if c.text])
