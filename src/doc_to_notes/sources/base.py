
"""Source adapter base class, registry, and shared helpers (A1 ranges, grids, fetching)."""
from __future__ import annotations

import csv
import io
import re
import urllib.request
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

from ..model import Document


class SourceError(Exception):
    """Raised when a source cannot be read or its options are invalid."""


class BaseSource(ABC):
    """A source adapter turns some input into a format-neutral Document.

    Subclasses set name and optionally description and implement read.
    Options are passed as keyword arguments (see each adapter's docstring).
    """

    name: str = ""
    description: str = ""

    def __init__(self, **options: Any) -> None:
        self.options = options

    @abstractmethod
    def read(self) -> Document:
        ...


_SOURCES: dict[str, type[BaseSource]] = {}


def register_source(name: str, cls: type[BaseSource] | None = None, *, replace: bool = False):
    """Register a source adapter. Usable directly or as a class decorator."""
    def deco(c: type[BaseSource]) -> type[BaseSource]:
        key = name.lower()
        if key in _SOURCES and not replace:
            raise ValueError(f"source adapter {name!r} is already registered")
        c.name = c.name or key
        _SOURCES[key] = c
        return c

    return deco(cls) if cls is not None else deco


def get_source(name: str, **options: Any) -> BaseSource:
    _load_builtin_sources()
    try:
        cls = _SOURCES[name.lower()]
    except KeyError:
        raise SourceError(f"unknown source adapter {name!r}; available: {', '.join(list_sources())}") from None
    return cls(**options)


def list_sources() -> list[str]:
    _load_builtin_sources()
    return sorted(_SOURCES)


def source_descriptions() -> dict[str, str]:
    _load_builtin_sources()
    return {k: _SOURCES[k].description for k in sorted(_SOURCES)}


def _load_builtin_sources() -> None:
    from . import csv_source, docx_source, google_sheets, text_source, xlsx_source  # noqa: F401


# ---------------------------------------------------------------- A1 ranges

_A1 = re.compile(r"^\$?([A-Za-z]*)\$?(\d*)$")


def col_to_index(letters: str) -> int:
    n = 0
    for ch in letters.upper():
        n = n * 26 + (ord(ch) - 64)
    return n


def index_to_col(n: int) -> str:
    s = ""
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


@dataclass
class Range:
    min_col: int | None
    min_row: int | None
    max_col: int | None
    max_row: int | None
    sheet: str | None = None


def parse_a1(ref: str | None) -> Range | None:
    """Parse A1 notation such as E1:E13, A1:C4, E1, E:E, 1:3, A:C,
    optionally prefixed with a sheet name ('My Tab'!E1:E13)."""
    if ref is None or str(ref).strip() == "":
        return None
    ref = str(ref).strip()
    sheet = None
    if "!" in ref:
        sheet, ref = ref.rsplit("!", 1)
        sheet = sheet.strip()
        if len(sheet) >= 2 and sheet[0] == sheet[-1] == "'":
            sheet = sheet[1:-1].replace("''", "'")
    parts = ref.split(":")
    if len(parts) > 2:
        raise SourceError(f"invalid A1 range {ref!r}")
    a = _A1.match(parts[0].strip())
    b = _A1.match(parts[-1].strip()) if len(parts) == 2 else a
    if not a or not b or not (a.group(1) or a.group(2)) or not (b.group(1) or b.group(2)):
        raise SourceError(f"invalid A1 range {ref!r}")
    c1 = col_to_index(a.group(1)) if a.group(1) else None
    c2 = col_to_index(b.group(1)) if b.group(1) else None
    r1 = int(a.group(2)) if a.group(2) else None
    r2 = int(b.group(2)) if b.group(2) else None
    if len(parts) == 1 and (c1 is None or r1 is None):
        raise SourceError(f"single cell reference {ref!r} needs a column and a row")
    if c1 is not None and c2 is not None and c1 > c2:
        c1, c2 = c2, c1
    if r1 is not None and r2 is not None and r1 > r2:
        r1, r2 = r2, r1
    return Range(c1, r1, c2, r2, sheet)


def slice_grid(grid: list[list[Any]], rng: Range | None) -> list[list[Any]]:
    if rng is None:
        return grid
    r1 = (rng.min_row or 1) - 1
    r2 = rng.max_row if rng.max_row is not None else len(grid)
    out = []
    for row in grid[r1:r2]:
        c1 = (rng.min_col or 1) - 1
        c2 = rng.max_col if rng.max_col is not None else max(len(row), c1)
        chunk = list(row[c1:c2])
        chunk += [None] * (c2 - c1 - len(chunk))
        out.append(chunk)
    return out


def cell_to_text(v: Any) -> str:
    import datetime as dt

    if v is None:
        return ""
    if isinstance(v, dt.datetime):
        return v.date().isoformat() if v.time() == dt.time(0) else v.isoformat(sep=" ")
    if isinstance(v, dt.date):
        return v.isoformat()
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v).strip()


def grid_from_csv_text(text: str, delimiter: str | None = None) -> list[list[str]]:
    if text.startswith("\ufeff"):
        text = text[1:]
    if delimiter is None:
        try:
            delimiter = csv.Sniffer().sniff(text[:4096], delimiters=",;\t|").delimiter
        except csv.Error:
            delimiter = ","
    return [list(r) for r in csv.reader(io.StringIO(text), delimiter=delimiter)]


def grid_to_document(
    grid: list[list[Any]],
    *,
    mode: str = "cells",
    layout: str = "text",
    separator: str = " | ",
    skip_empty: bool = True,
    title: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> Document:
    """Convert a 2-D grid of cells into a Document.

    mode:
      cells (default) - each non-empty cell becomes its own paragraph block,
        cells left to right, rows top to bottom. Line breaks inside a cell are kept.
      rows - each row becomes one line, cells joined with separator.
      markdown - the cells are joined like cells and parsed as Markdown.
    layout:
      text (default) - plain content.
      sections - the first column holds section labels; the remaining columns
        hold that section's content. Each label becomes a heading followed by its content.
    """
    from ..model import Block, Inline, blocks_from_markdown, heading, paragraph

    if mode not in ("cells", "rows", "markdown"):
        raise SourceError(f"unknown mode {mode!r} (cells, rows, markdown)")
    if layout not in ("text", "sections"):
        raise SourceError(f"unknown layout {layout!r} (text, sections)")
    rows = [[cell_to_text(c) for c in r] for r in grid]
    blocks: list[Block] = []

    def content_blocks(texts: Iterable[str]) -> list[Block]:
        texts = [t for t in texts if t.strip() or not skip_empty]
        if mode == "markdown":
            return blocks_from_markdown("\n\n".join(texts))
        return [paragraph(t) for t in texts]

    if layout == "sections":
        current: str | None = None
        pending: list[str] = []

        def flush() -> None:
            nonlocal pending
            if current is not None and (pending or not skip_empty):
                blocks.append(heading(current, level=2, section=current))
            for b in content_blocks(pending):
                b.meta["section"] = current
                blocks.append(b)
            pending = []

        for row in rows:
            label = row[0].strip() if row else ""
            rest = row[1:]
            if mode == "rows":
                body = separator.join(c.replace("\n", " ") for c in rest if c.strip())
            else:
                body = "\n".join(c for c in rest if c.strip())
            if label and label != current:
                flush()
                current = label
            if body.strip():
                pending.append(body)
        flush()
    elif mode == "rows":
        for row in rows:
            line = separator.join(c.replace("\n", " ") for c in row if c.strip())
            if line.strip() or not skip_empty:
                blocks.append(paragraph(line))
    elif mode == "markdown":
        cells = [c for row in rows for c in row if c.strip()]
        blocks = blocks_from_markdown("\n\n".join(cells))
    else:
        blocks = [Block("paragraph", [Inline(c)]) for row in rows for c in row if c.strip() or not skip_empty]

    return Document(blocks=blocks, title=title, metadata=metadata or {})


# ---------------------------------------------------------------- fetching

def is_url(s: Any) -> bool:
    return bool(re.match(r"^https?://", str(s), re.I))


def fetch_url(url: str, headers: dict[str, str] | None = None, timeout: float = 30) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "doc-to-notes/1.0", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - http(s) only
            return resp.read()
    except Exception as exc:  # pragma: no cover - network dependent
        raise SourceError(f"could not fetch {url}: {exc}") from exc


def read_bytes(path_or_url: str, headers: dict[str, str] | None = None) -> bytes:
    if is_url(path_or_url):
        return fetch_url(path_or_url, headers)
    p = Path(str(path_or_url)).expanduser()
    if not p.is_file():
        raise SourceError(f"file not found: {path_or_url}")
    return p.read_bytes()


def decode(data: bytes) -> str:
    for enc in ("utf-8-sig", "cp1252"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")
