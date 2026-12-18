"""Plain text and Markdown source (.txt, .md)."""
from __future__ import annotations

import re
from typing import Any

from ..model import Block, Document, Inline, blocks_from_markdown
from .base import BaseSource, SourceError, decode, read_bytes, register_source


@register_source("text")
class TextSource(BaseSource):
    """Options:
    path: local file or URL.
    format: auto (default; Markdown for .md/.markdown, plain otherwise) | markdown | plain.
    Plain text: paragraphs are separated by blank lines; single newlines are kept.
    """

    description = "Plain text or Markdown file (.txt, .md)"

    def __init__(self, path: str | None = None, format: str = "auto", **extra: Any) -> None:
        super().__init__(**extra)
        self.path = path
        self.format = format

    def read(self) -> Document:
        if not self.path:
            raise SourceError("text source needs 'path'")
        text = decode(read_bytes(self.path)).replace("\r\n", "\n")
        fmt = self.format
        if fmt == "auto":
            fmt = "markdown" if re.search(r"\.(md|markdown|mdown)$", str(self.path), re.I) else "plain"
        if fmt == "markdown":
            blocks = blocks_from_markdown(text)
        else:
            blocks = [Block("paragraph", [Inline(p.strip("\n"))]) for p in re.split(r"\n\s*\n", text) if p.strip()]
        return Document(blocks=blocks, metadata={"source": "text", "path": str(self.path), "format": fmt})


register_source("markdown", TextSource, replace=False)
