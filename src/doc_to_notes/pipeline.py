
"""Config loading and the end-to-end sync pipeline."""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .destinations import get_destination
from .destinations.base import DeliveryResult
from .enrich import LinkConfig, SectionConfig, apply_sections, enrich
from .links import load_library
from .model import Document
from .render import Style, render_html, render_markdown, render_notion_blocks
from .sources import get_source


class ConfigError(Exception):
    pass


def load_config(path: str | Path) -> dict[str, Any]:
    p = Path(path).expanduser()
    try:
        cfg = json.loads(p.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ConfigError(f"config file not found: {path}") from None
    except json.JSONDecodeError as exc:
        raise ConfigError(f"config file {path} is not valid JSON: {exc}") from None
    if not isinstance(cfg, dict):
        raise ConfigError("config must be a JSON object")
    cfg["_base_dir"] = str(p.resolve().parent)
    return cfg


def _resolve(base: str | None, value: Any) -> Any:
    if not isinstance(value, str) or not base or re.match(r"^[a-z]+://", value) or Path(value).is_absolute():
        return value
    cand = Path(base) / value
    return str(cand) if cand.exists() else value


def _filter(cls: type, data: dict[str, Any]) -> dict[str, Any]:
    import dataclasses

    names = {f.name for f in dataclasses.fields(cls)}
    unknown = set(data) - names
    if unknown:
        raise ConfigError(f"unknown {cls.__name__} option(s): {', '.join(sorted(unknown))}")
    return dict(data)


@dataclass
class PipelineResult:
    title: str
    document: Document
    matched: list[str]
    content_hash: str
    delivery: DeliveryResult | None = None
    outputs: dict[str, Any] = field(default_factory=dict)


_DATE_PATTERNS = [
    (re.compile(r"\b(\d{4}-\d{2}-\d{2})\b"), "%Y-%m-%d"),
    (re.compile(r"\b(\d{1,2}-[A-Za-z]{3}-\d{4})\b"), "%d-%b-%Y"),
    (re.compile(r"\b(\d{1,2}/\d{1,2}/\d{4})\b"), None),
]


def find_date(text: str) -> dt.date | None:
    for rx, fmt in _DATE_PATTERNS:
        m = rx.search(text)
        if not m:
            continue
        s = m.group(1)
        try:
            if fmt:
                return dt.datetime.strptime(s.title() if "%b" in fmt else s, fmt).date()
            a, b, y = (int(x) for x in s.split("/"))
            return dt.date(y, a, b)
        except ValueError:
            continue
    return None


def format_title(template: str, doc: Document, source_path: str | None = None, today: dt.date | None = None) -> str:
    today = today or dt.date.today()
    found = find_date(doc.text[:2000])
    date = found or today
    values = {
        "date": f"{date.month}.{date.day}.{date.year}",
        "iso_date": date.isoformat(),
        "today": f"{today.month}.{today.day}.{today.year}",
        "year": str(date.year), "month": str(date.month), "day": str(date.day),
        "source_title": doc.title or "",
        "source_name": Path(source_path).stem if source_path else "",
    }

    def rep(m: re.Match[str]) -> str:
        key, _, fmt = m.group(1).partition(":")
        if fmt and key in ("date", "iso_date", "today"):
            d = today if key == "today" else date
            return d.strftime(fmt)
        return values.get(key, m.group(0))

    return re.sub(r"\{([^{}]+)\}", rep, template)


def run(cfg: dict[str, Any], *, dry_run: bool = False, overrides: dict[str, Any] | None = None) -> PipelineResult:
    overrides = overrides or {}
    base = cfg.get("_base_dir")
    src_cfg = dict(cfg.get("source") or {})
    if overrides.get("source"):
        src_cfg["type"] = overrides["source"]
    if overrides.get("input"):
        src_cfg["path"] = overrides["input"]
    if overrides.get("range"):
        src_cfg["range"] = overrides["range"]
    stype = src_cfg.pop("type", None)
    if not stype:
        raise ConfigError("source.type is required")
    for k in ("path", "json_path"):
        if k in src_cfg:
            src_cfg[k] = _resolve(base, src_cfg[k])
    doc = get_source(stype, **src_cfg).read()

    sec = cfg.get("sections") or {}
    if sec:
        doc = apply_sections(doc, SectionConfig(**_filter(SectionConfig, sec)))

    links_cfg = dict(cfg.get("links") or {})
    library = overrides.get("links") or links_cfg.pop("library", None)
    matched: list[str] = []
    if library:
        terms = load_library(_resolve(base, library))
        res = enrich(doc, terms, LinkConfig(**_filter(LinkConfig, links_cfg)))
        doc, matched = res.document, [t.name for t in res.matched]
    elif links_cfg:
        LinkConfig(**_filter(LinkConfig, links_cfg))  # validate keys

    title_t = overrides.get("title") or cfg.get("title") or doc.title or "Untitled"
    title = format_title(title_t, doc, src_cfg.get("path"))
    doc.title = title

    style_cfg = dict(cfg.get("style") or {})
    style = Style(**_filter(Style, style_cfg))

    content_hash = hashlib.sha256(doc.text.encode()).hexdigest()[:16]
    result = PipelineResult(title=title, document=doc, matched=matched, content_hash=content_hash)

    dest_cfg = dict(cfg.get("destination") or {})
    if overrides.get("destination"):
        dest_cfg["type"] = overrides["destination"]
    if overrides.get("output"):
        dest_cfg["path"] = overrides["output"]
        dest_cfg.setdefault("type", "file")
    dtype = dest_cfg.pop("type", None)
    if dtype:
        if "path" in dest_cfg and base and not Path(dest_cfg["path"]).is_absolute():
            dest_cfg["path"] = str(Path(base) / dest_cfg["path"])
        dest = get_destination(dtype, **dest_cfg)
        result.delivery = dest.deliver(doc, title, dry_run=dry_run, style=style)
    result.outputs = {
        "html": render_html(doc, style),
        "markdown": render_markdown(doc, style),
        "notion": render_notion_blocks(doc, style),
    }
    return result
