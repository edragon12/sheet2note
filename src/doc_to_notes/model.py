"""Format-neutral document model shared by sources, renderers and destinations."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class Inline:
    """A run of text, optionally linked."""
    text: str
    link: str | None = None
    bold: bool = False
    italic: bool = False


@dataclass
class Block:
    """One structural element.

    kind: heading | paragraph | bullet | numbered | table | divider | code
    """
    kind: str
    inlines: list[Inline] = field(default_factory=list)
    level: int = 1
    rows: list[list[list[Inline]]] = field(default_factory=list)  # tables
    meta: dict[str, Any] = field(default_factory=dict)

    @property
    def text(self) -> str:
        if self.kind == "table":
            return "\n".join(" | ".join("".join(i.text for i in c) for c in row) for row in self.rows)
        return "".join(i.text for i in self.inlines)


def heading(text: str, level: int = 2, **meta: Any) -> Block:
    return Block("heading", [Inline(text)], level=level, meta=meta)


def paragraph(text: str, **meta: Any) -> Block:
    return Block("paragraph", [Inline(text)], meta=meta)


def bullet(text: str, level: int = 1, **meta: Any) -> Block:
    return Block("bullet", [Inline(text)], level=level, meta=meta)


def divider(text: str) -> Block:
    return Block("divider", [Inline(text, bold=True)])


@dataclass
class Document:
    blocks: list[Block] = field(default_factory=list)
    title: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def text(self) -> str:
        return "\n".join(b.text for b in self.blocks)


def _unescape(s: str) -> str:
    return s.replace("\\*", "*").replace("\\_", "_").replace("\\[", "[").replace("\\]", "]")


_MD_INLINE = None


def parse_inline_markdown(text: str) -> list[Inline]:
    """Parse **bold**, *italic* / _italic_, [label](url) and bare URLs."""
    import re

    global _MD_INLINE
    if _MD_INLINE is None:
        _MD_INLINE = re.compile(
            r"\[(?P<label>[^\]]+)\]\((?P<url>[^)\s]+)\)"
            r"|(?P<bare>https?://[^\s<>)]+)"
            r"|\*\*(?P<bold>.+?)\*\*"
            r"|(?<![\w*])\*(?P<i1>[^*\n]+)\*(?!\w)"
            r"|(?<![\w_])_(?P<i2>[^_\n]+)_(?!\w)"
        )
    out: list[Inline] = []
    pos = 0
    for m in _MD_INLINE.finditer(text):
        if m.start() > pos:
            out.append(Inline(_unescape(text[pos:m.start()])))
        if m.group("label") is not None:
            out.append(Inline(_unescape(m.group("label")), link=m.group("url")))
        elif m.group("bare") is not None:
            url = m.group("bare").rstrip(".,;:")
            out.append(Inline(url, link=url))
            if len(url) < len(m.group("bare")):
                out.append(Inline(m.group("bare")[len(url):]))
        elif m.group("bold") is not None:
            for i in parse_inline_markdown(m.group("bold")):
                i.bold = True
                out.append(i)
        else:
            for i in parse_inline_markdown(m.group("i1") or m.group("i2")):
                i.italic = True
                out.append(i)
        pos = m.end()
    if pos < len(text):
        out.append(Inline(_unescape(text[pos:])))
    return out or [Inline("")]


def blocks_from_markdown(text: str) -> list[Block]:
    """Turn Markdown (or plain text) into blocks."""
    import re

    blocks: list[Block] = []
    para: list[str] = []
    code: list[str] | None = None
    table: list[list[str]] | None = None

    def flush_para() -> None:
        nonlocal para
        if para:
            blocks.append(Block("paragraph", parse_inline_markdown("\n".join(para))))
            para = []

    def flush_table() -> None:
        nonlocal table
        if table:
            rows = [[parse_inline_markdown(c.strip()) for c in r] for r in table]
            blocks.append(Block("table", rows=rows))
            table = None

    for raw in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        line = raw.rstrip()
        if code is not None:
            if line.strip().startswith("```"):
                blocks.append(Block("code", [Inline("\n".join(code))]))
                code = None
            else:
                code.append(raw)
            continue
        stripped = line.strip()
        if stripped.startswith("```"):
            flush_para(); flush_table()
            code = []
            continue
        if stripped.startswith("|") and stripped.endswith("|") and len(stripped) > 1:
            flush_para()
            cells = stripped[1:-1].split("|")
            if all(re.fullmatch(r"\s*:?-{2,}:?\s*", c) for c in cells):
                continue
            table = (table or []) + [cells]
            continue
        flush_table()
        if not stripped:
            flush_para()
            continue
        m = re.match(r"^(#{1,6})\s+(.*?)\s*#*$", stripped)
        if m:
            flush_para()
            blocks.append(Block("heading", parse_inline_markdown(m.group(2)), level=len(m.group(1))))
            continue
        if re.fullmatch(r"(-{3,}|\*{3,}|_{3,})", stripped):
            flush_para()
            blocks.append(Block("divider", []))
            continue
        m = re.match(r"^(\s*)[-*+•]\s+(.*)$", line)
        if m:
            flush_para()
            blocks.append(Block("bullet", parse_inline_markdown(m.group(2)), level=1 + len(m.group(1)) // 2))
            continue
        m = re.match(r"^(\s*)\d+[.)]\s+(.*)$", line)
        if m:
            flush_para()
            blocks.append(Block("numbered", parse_inline_markdown(m.group(2)), level=1 + len(m.group(1)) // 2))
            continue
        para.append(stripped)
    if code is not None:
        blocks.append(Block("code", [Inline("\n".join(code))]))
    flush_para(); flush_table()
    return blocks
