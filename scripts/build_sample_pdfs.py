"""Render docs/samples/*.md to PDF with PyMuPDF.

Every page gets a "SAMPLE, not a company SMS" header and a footer with the
doc id and page number. Run:  python scripts/build_sample_pdfs.py
"""

from pathlib import Path

import fitz  # PyMuPDF
import markdown
import yaml

ROOT = Path(__file__).resolve().parents[1]
SAMPLES = ROOT / "docs" / "samples"
PAGE = fitz.paper_rect("a4")
BODY = PAGE + (56, 64, -56, -64)

CSS = """
body { font-family: sans-serif; font-size: 10pt; line-height: 1.35; }
h1 { font-size: 15pt; color: #b00020; }
h2 { font-size: 12pt; margin-top: 12pt; }
table { border-collapse: collapse; width: 100%; }
th, td { border: 0.5pt solid #888; padding: 3pt; font-size: 9pt; text-align: left; }
code { font-family: monospace; }
"""


def split_front_matter(text: str) -> tuple[dict, str]:
    if text.startswith("---"):
        _, front, body = text.split("---", 2)
        return yaml.safe_load(front), body
    return {}, text


def render(md_path: Path) -> Path:
    meta, body = split_front_matter(md_path.read_text(encoding="utf-8"))
    html = markdown.markdown(body, extensions=["tables"])
    out = md_path.with_suffix(".pdf")

    story = fitz.Story(html=html, user_css=CSS)
    writer = fitz.DocumentWriter(str(out))
    more = True
    while more:
        device = writer.begin_page(PAGE)
        more, _ = story.place(BODY)
        story.draw(device)
        writer.end_page()
    writer.close()

    doc = fitz.open(out)
    doc.set_metadata({"title": f"{meta.get('doc_id', '')} {meta.get('title', '')} (SAMPLE)",
                      "subject": "SAMPLE, not a company SMS",
                      "keywords": ",".join(meta.get("tags", []))})
    for i, page in enumerate(doc, 1):
        page.insert_text((56, 36), "SAMPLE, not a company SMS", fontsize=9, color=(0.7, 0, 0.1))
        page.insert_text((56, PAGE.height - 30),
                         f"{meta.get('doc_id', '')}  rev {meta.get('revision', '')}  page {i} of {doc.page_count}",
                         fontsize=8, color=(0.3, 0.3, 0.3))
    doc.saveIncr()
    doc.close()
    return out


if __name__ == "__main__":
    for md in sorted(SAMPLES.glob("*.md")):
        print("wrote", render(md).relative_to(ROOT))
