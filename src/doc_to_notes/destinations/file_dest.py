
"""File destination: write .html or .md (or Notion JSON) to disk."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from ..model import Document
from ..render import Style, render_html, render_markdown, render_notion_blocks
from .base import BaseDestination, DeliveryResult, DestinationError, register_destination


def safe_filename(title: str) -> str:
    s = re.sub(r"[^\w.\- ]+", "_", title).strip() or "note"
    return s


@register_destination("file")
class FileDestination(BaseDestination):
    """Options:
    path: output file path. If it is a directory or ends with '/', the title is used as the file name.
    format: html | markdown | notion (default: from the extension, else html).
    output_dir: directory used when path is omitted.
    """

    description = "Write .html, .md, or Notion-blocks .json to disk"

    def __init__(self, path: str | None = None, format: str | None = None, output_dir: str | None = None,
                 **extra: Any) -> None:
        super().__init__(**extra)
        self.path = path
        self.format = format
        self.output_dir = output_dir

    def _resolve(self, title: str) -> tuple[Path, str]:
        fmt = (self.format or "").lower() or None
        if self.path:
            p = Path(self.path).expanduser()
            if str(self.path).endswith(("/", "\\")) or p.is_dir():
                p = p / safe_filename(title)
        else:
            p = Path(self.output_dir or ".").expanduser() / safe_filename(title)
        ext = p.suffix.lower()
        if fmt is None:
            fmt = {".md": "markdown", ".markdown": "markdown", ".json": "notion"}.get(ext, "html")
        if fmt == "md":
            fmt = "markdown"
        if fmt not in ("html", "markdown", "notion"):
            raise DestinationError(f"unsupported file format {fmt!r}")
        if not ext:
            p = p.with_suffix({"html": ".html", "markdown": ".md", "notion": ".json"}[fmt])
        return p, fmt

    def render(self, doc: Document, title: str, style: Style | None = None) -> tuple[Path, str, str]:
        p, fmt = self._resolve(title)
        doc = Document(blocks=doc.blocks, title=title, metadata=doc.metadata)
        if fmt == "html":
            content = render_html(doc, style)
        elif fmt == "markdown":
            content = render_markdown(doc, style)
        else:
            content = json.dumps(render_notion_blocks(doc, style), indent=2, ensure_ascii=False) + "\n"
        return p, fmt, content

    def deliver(self, doc: Document, title: str, *, dry_run: bool = False, style: Any = None) -> DeliveryResult:
        p, fmt, content = self.render(doc, title, style)
        if dry_run:
            return DeliveryResult("file", "dry-run", str(p), {"format": fmt, "preview": content})
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
        return DeliveryResult("file", "written", str(p), {"format": fmt, "bytes": len(content.encode())})
