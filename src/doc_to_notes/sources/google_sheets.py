"""Google Sheets source.

Reads a sheet either from a CSV export URL (public or link-shared sheets, or with an
OAuth bearer token) or from a locally exported JSON file. Supports a tab name/gid and
an A1 range.
"""
from __future__ import annotations

import json
import re
import urllib.parse
from pathlib import Path
from typing import Any

from ..model import Document
from .base import (
    BaseSource, SourceError, decode, grid_from_csv_text, grid_to_document, is_url,
    parse_a1, read_bytes, register_source, slice_grid,
)

_ID_RE = re.compile(r"/spreadsheets/d/(?:e/)?([A-Za-z0-9_-]+)")


def spreadsheet_id(value: str) -> str:
    m = _ID_RE.search(value)
    return m.group(1) if m else value


def export_csv_url(sheet_id_or_url: str, *, sheet: str | None = None, gid: str | int | None = None,
                   range: str | None = None) -> str:
    """Build the CSV export URL for a Google Sheet."""
    sid = spreadsheet_id(sheet_id_or_url)
    if "/d/e/" in sheet_id_or_url:  # published-to-web link
        base = f"https://docs.google.com/spreadsheets/d/e/{sid}/pub?output=csv"
    else:
        base = f"https://docs.google.com/spreadsheets/d/{sid}/export?format=csv"
    params: dict[str, str] = {}
    if gid is None and sheet_id_or_url.startswith("http"):
        m = re.search(r"[#&?]gid=(\d+)", sheet_id_or_url)
        if m and sheet is None:
            gid = m.group(1)
    if gid is not None:
        params["gid"] = str(gid)
    elif sheet:
        params["sheet"] = sheet
    if range:
        params["range"] = range
    if not params:
        return base
    return base + "&" + urllib.parse.urlencode(params)


def _grid_from_json(obj: Any, sheet: str | None) -> tuple[list[list[Any]], str | None]:
    """Accept several exported JSON shapes:
    - {"values": [[...], ...]}                      (Sheets API values.get)
    - [[...], ...]                                  (plain rows)
    - {"sheets": {"Tab": [[...]]}} or {"sheets": [{"name"/"title": .., "values": ..}]}
    - full spreadsheets.get with includeGridData (rowData/values/formattedValue)
    """
    if isinstance(obj, list):
        return [list(r) if isinstance(r, list) else [r] for r in obj], None
    if not isinstance(obj, dict):
        raise SourceError("unsupported JSON export shape")
    if "values" in obj and isinstance(obj["values"], list):
        return [list(r) for r in obj["values"]], obj.get("sheet")
    sheets = obj.get("sheets")
    if sheets is None:
        raise SourceError("JSON export has neither 'values' nor 'sheets'")
    entries: list[tuple[str, Any]] = []
    if isinstance(sheets, dict):
        entries = list(sheets.items())
    else:
        for s in sheets:
            props = s.get("properties", {}) if isinstance(s, dict) else {}
            name = s.get("name") or s.get("title") or props.get("title") or ""
            if "values" in s:
                vals = s["values"]
            else:
                vals = []
                for data in s.get("data", []):
                    for row in data.get("rowData", []):
                        vals.append([
                            (c.get("formattedValue") if "formattedValue" in c
                             else c.get("effectiveValue", {}) and next(iter(c.get("effectiveValue", {}).values()), None))
                            for c in row.get("values", [])
                        ])
            entries.append((str(name), vals))
    if not entries:
        raise SourceError("JSON export contains no sheets")
    if sheet is None:
        name, vals = entries[0]
    else:
        found = next((e for e in entries if e[0] == sheet), None) or next(
            (e for e in entries if e[0].strip().lower() == str(sheet).strip().lower()), None)
        if found is None:
            raise SourceError(f"sheet {sheet!r} not found in JSON export; available: {', '.join(e[0] for e in entries)}")
        name, vals = found
    return [list(r) if isinstance(r, list) else [r] for r in vals], name


@register_source("google_sheets")
class GoogleSheetsSource(BaseSource):
    """Options:
    spreadsheet_id: the sheet id or full URL (for CSV export).
    url: an explicit CSV export URL (overrides spreadsheet_id).
    json_path (or path to a .json file): locally exported JSON (see _grid_from_json).
    sheet: tab name.  gid: tab gid (alternative to sheet).
    range: optional A1 range such as E1:E13.
    token_env: name of an env var holding an OAuth access token (sent as Bearer).
    api_key_env: name of an env var holding an API key (added as ?key=...).
    mode / layout: as for other grid sources.
    """

    description = "Google Sheets via CSV export URL (public/token) or exported JSON file"

    def __init__(self, spreadsheet_id: str | None = None, url: str | None = None, path: str | None = None,
                 json_path: str | None = None, sheet: str | None = None, gid: str | int | None = None,
                 range: str | None = None, token_env: str | None = None, api_key_env: str | None = None,
                 mode: str = "cells", layout: str = "text", separator: str = " | ", **extra: Any) -> None:
        super().__init__(**extra)
        self.spreadsheet_id = spreadsheet_id
        self.url = url
        self.json_path = json_path or (path if path and str(path).lower().endswith(".json") else None)
        self.path = path
        self.sheet = sheet
        self.gid = gid
        self.range = range
        self.token_env = token_env
        self.api_key_env = api_key_env
        self.mode = mode
        self.layout = layout
        self.separator = separator

    def read(self) -> Document:
        import os

        rng = parse_a1(self.range)
        sheet = self.sheet or (rng.sheet if rng else None)
        used_sheet = sheet
        if self.json_path:
            obj = json.loads(Path(self.json_path).expanduser().read_text(encoding="utf-8"))
            grid, used_sheet = _grid_from_json(obj, sheet)
            grid = slice_grid(grid, rng)
            origin = str(self.json_path)
        else:
            url = self.url
            if not url and self.path and is_url(self.path):
                url = self.path
            if not url:
                if not self.spreadsheet_id:
                    raise SourceError("google_sheets source needs 'spreadsheet_id', 'url', or 'json_path'")
                # fetch the whole tab and slice locally so ranges behave exactly like other sources
                url = export_csv_url(self.spreadsheet_id, sheet=sheet, gid=self.gid)
            headers = {}
            if self.token_env:
                token = os.environ.get(self.token_env)
                if not token:
                    raise SourceError(f"environment variable {self.token_env} is not set")
                headers["Authorization"] = f"Bearer {token}"
            if self.api_key_env:
                key = os.environ.get(self.api_key_env)
                if not key:
                    raise SourceError(f"environment variable {self.api_key_env} is not set")
                url += ("&" if "?" in url else "?") + urllib.parse.urlencode({"key": key})
            data = read_bytes(url, headers)
            text = decode(data)
            if text.lstrip().lower().startswith(("<!doctype html", "<html")):
                raise SourceError("Google Sheets returned an HTML page instead of CSV; the sheet may not be "
                                  "shared by link, or a token is required (see token_env)")
            grid = slice_grid(grid_from_csv_text(text), rng)
            origin = url.split("?")[0] if "key=" not in url else "google_sheets"
        return grid_to_document(grid, mode=self.mode, layout=self.layout, separator=self.separator,
                                metadata={"source": "google_sheets", "origin": origin, "sheet": used_sheet,
                                          "range": self.range})
