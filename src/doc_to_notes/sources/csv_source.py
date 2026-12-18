"""CSV source: a local .csv file or an http(s) URL, optionally limited to an A1 range."""
from __future__ import annotations

from typing import Any

from ..model import Document
from .base import (
    BaseSource, SourceError, decode, grid_from_csv_text, grid_to_document,
    parse_a1, read_bytes, register_source, slice_grid,
)


@register_source("csv")
class CsvSource(BaseSource):
    """Options:
    path (or url): local file path or http(s) URL of a CSV file.
    range: optional A1 range such as E1:E13 or A1:C20 (default: whole file).
    mode: cells | rows | markdown (default cells).
    layout: text | sections (default text). sections uses the first column as labels.
    delimiter: optional explicit delimiter (default: auto-detect , ; tab |).
    headers: optional dict of HTTP headers for URL fetches.
    """

    description = "Local or remote CSV file, optional A1 range"

    def __init__(self, path: str | None = None, url: str | None = None, range: str | None = None,
                 mode: str = "cells", layout: str = "text", delimiter: str | None = None,
                 headers: dict[str, str] | None = None, separator: str = " | ", **extra: Any) -> None:
        super().__init__(**extra)
        self.path = path or url
        self.range = range
        self.mode = mode
        self.layout = layout
        self.delimiter = delimiter
        self.headers = headers
        self.separator = separator

    def read(self) -> Document:
        if not self.path:
            raise SourceError("csv source needs 'path' (file path or URL)")
        grid = grid_from_csv_text(decode(read_bytes(self.path, self.headers)), self.delimiter)
        rng = parse_a1(self.range)
        grid = slice_grid(grid, rng)
        return grid_to_document(grid, mode=self.mode, layout=self.layout, separator=self.separator,
                                metadata={"source": "csv", "path": str(self.path), "range": self.range})
