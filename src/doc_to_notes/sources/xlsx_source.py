"""Excel .xlsx source (openpyxl), with sheet name and optional A1 range."""
from __future__ import annotations

import io
from typing import Any

from ..model import Document
from .base import (
    BaseSource, SourceError, grid_to_document, parse_a1, read_bytes, register_source, slice_grid,
)


def workbook_grid(data: bytes, sheet: str | None) -> tuple[list[list[Any]], str, list[str]]:
    try:
        import openpyxl
    except ImportError as exc:  # pragma: no cover
        raise SourceError("the xlsx source needs openpyxl: pip install 'doc-to-notes[xlsx]'") from exc
    wb = openpyxl.load_workbook(io.BytesIO(data), data_only=True, read_only=True)
    names = list(wb.sheetnames)
    if sheet is None:
        ws = wb[names[0]]
    else:
        match = next((n for n in names if n == sheet), None) or next(
            (n for n in names if n.strip().lower() == str(sheet).strip().lower()), None)
        if match is None:
            raise SourceError(f"sheet {sheet!r} not found; available: {', '.join(names)}")
        ws = wb[match]
    grid = [list(r) for r in ws.iter_rows(values_only=True)]
    return grid, ws.title, names


@register_source("xlsx")
class XlsxSource(BaseSource):
    """Options:
    path: local .xlsx file (or URL).
    sheet: sheet name (default: first sheet). A sheet prefix in range (e.g. 'Plan'!B1:B9) also works.
    range: optional A1 range such as E1:E13 (default: whole sheet).
    mode: cells | rows | markdown.  layout: text | sections.
    """

    description = "Excel .xlsx workbook, sheet name + optional A1 range"

    def __init__(self, path: str | None = None, sheet: str | None = None, range: str | None = None,
                 mode: str = "cells", layout: str = "text", separator: str = " | ", **extra: Any) -> None:
        super().__init__(**extra)
        self.path = path
        self.sheet = sheet
        self.range = range
        self.mode = mode
        self.layout = layout
        self.separator = separator

    def read(self) -> Document:
        if not self.path:
            raise SourceError("xlsx source needs 'path'")
        rng = parse_a1(self.range)
        sheet = self.sheet or (rng.sheet if rng else None)
        grid, used, _ = workbook_grid(read_bytes(self.path), sheet)
        grid = slice_grid(grid, rng)
        return grid_to_document(grid, mode=self.mode, layout=self.layout, separator=self.separator,
                                metadata={"source": "xlsx", "path": str(self.path), "sheet": used,
                                          "range": self.range})
