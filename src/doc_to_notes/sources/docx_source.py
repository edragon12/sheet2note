"""Microsoft Word .docx source (python-docx): paragraphs, headings, lists and tables."""
from __future__ import annotations

import io
import re
from typing import Any

from ..model import Block, Document, Inline
from .base import BaseSource, SourceError, read_bytes, register_source


def _run_link(run_el: Any, rels: Any) -> str | None:
    parent = run_el.getparent()
    if parent is not None and parent.tag.endswith("}hyperlink"):
        rid = parent.get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id")
        if rid and rid in rels:
            return rels[rid].target_ref
    return None


def _paragraph_inlines(p: Any) -> list[Inline]:
    rels = p.part.rels
    out: list[Inline] = []
    for run in p.runs:
        text = run.text
        if not text:
            continue
        link = _run_link(run._element, rels)
        bold = bool(run.bold)
        italic = bool(run.italic)
        if out and out[-1].link == link and out[-1].bold == bold and out[-1].italic == italic:
            out[-1].text += text
        else:
            out.append(Inline(text, link=link, bold=bold, italic=italic))
    if not out and p.text:
        out.append(Inline(p.text))
    return out


@register_source("docx")
class DocxSource(BaseSource):
    """Options:
    path: local .docx file.
    tables: rows (default; each table row becomes a line of cells joined by ' | ') | table (keep as a table block).
    include_tables: bool (default True).
    """

    description = "Microsoft Word .docx (paragraphs, headings, lists, tables)"

    def __init__(self, path: str | None = None, tables: str = "rows", include_tables: bool = True,
                 **extra: Any) -> None:
        super().__init__(**extra)
        self.path = path
        self.tables = tables
        self.include_tables = include_tables

    def read(self) -> Document:
        try:
            import docx
            from docx.table import Table
            from docx.text.paragraph import Paragraph
        except ImportError as exc:  # pragma: no cover
            raise SourceError("the docx source needs python-docx: pip install 'doc-to-notes[docx]'") from exc
        if not self.path:
            raise SourceError("docx source needs 'path'")
        document = docx.Document(io.BytesIO(read_bytes(self.path)))
        blocks: list[Block] = []
        body = document.element.body
        for child in body.iterchildren():
            tag = child.tag.rsplit("}", 1)[-1]
            if tag == "p":
                p = Paragraph(child, document)
                text = p.text.strip()
                if not text:
                    continue
                style = (p.style.name if p.style is not None else "") or ""
                inlines = _paragraph_inlines(p)
                m = re.match(r"heading\s*(\d+)", style, re.I)
                if m:
                    blocks.append(Block("heading", inlines, level=int(m.group(1))))
                elif style.lower() == "title":
                    blocks.append(Block("heading", inlines, level=1))
                elif "list number" in style.lower():
                    blocks.append(Block("numbered", inlines))
                elif "list" in style.lower() or p._element.xpath(".//w:numPr"):
                    blocks.append(Block("bullet", inlines))
                else:
                    blocks.append(Block("paragraph", inlines))
            elif tag == "tbl" and self.include_tables:
                t = Table(child, document)
                rows: list[list[list[Inline]]] = []
                for row in t.rows:
                    cells: list[list[Inline]] = []
                    seen = set()
                    for cell in row.cells:
                        if id(cell._tc) in seen:  # merged cells repeat
                            continue
                        seen.add(id(cell._tc))
                        inlines: list[Inline] = []
                        for i, p in enumerate(cell.paragraphs):
                            if i:
                                inlines.append(Inline("\n"))
                            inlines.extend(_paragraph_inlines(p))
                        cells.append(inlines)
                    rows.append(cells)
                if self.tables == "table":
                    blocks.append(Block("table", rows=rows))
                else:
                    for r in rows:
                        txt = " | ".join("".join(i.text for i in c).strip() for c in r)
                        if txt.strip(" |"):
                            blocks.append(Block("paragraph", [Inline(txt)]))
        title = document.core_properties.title or None
        return Document(blocks=blocks, title=title, metadata={"source": "docx", "path": str(self.path)})
