"""The text of the approved procedures, section by section, for writing an agent's steps.

Reads the ingested documents, so a company's own procedures are used once they are
loaded. Without a database (tests, or generating the demo agents on a laptop) it parses
the sample PDFs instead.
"""

import os
import re
from dataclasses import dataclass
from pathlib import Path

SAMPLES = Path(__file__).resolve().parents[1] / "docs" / "samples"


@dataclass(frozen=True)
class Paragraph:
    doc_id: str
    title: str                # of the document
    heading: str              # "5 Preconditions for entry"
    section: str              # "5.2"
    text: str
    tags: tuple[str, ...]

    @property
    def ref(self) -> str:
        return f"{self.doc_id} {self.section}"

    @property
    def group(self) -> str:
        """"SMS-ESE-02 3 Pre-entry preparation". A form's own "Section 1:" is dropped: it is not section 1."""
        return f"{self.doc_id} " + re.sub(r"^(\d+ )Section \d+: ", r"\1", self.heading)


def _from_database() -> list[Paragraph]:
    from records.db import connect
    with connect() as conn:
        rows = conn.execute("SELECT c.doc_id, d.title, c.heading, c.section, c.text, c.tags FROM chunks c"
                            " JOIN documents d USING (doc_id) ORDER BY c.id").fetchall()
    return [Paragraph(**{**r, "tags": tuple(r["tags"])}) for r in rows]


def _from_samples() -> list[Paragraph]:
    from knowledge.parse import parse_pdf
    return [Paragraph(d.doc_id, d.title, c.heading, c.section, c.text, tuple(d.tags))
            for d in map(parse_pdf, sorted(SAMPLES.glob("*.pdf"))) for c in d.chunks]


def load_paragraphs() -> list[Paragraph]:
    """With a database, only what was ingested: an empty library must not turn into the samples."""
    return _from_database() if os.environ.get("DATABASE_URL") else _from_samples()
