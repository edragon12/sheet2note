
"""Render a Document to HTML, Markdown, or Notion blocks."""
from __future__ import annotations

import html
import re
from dataclasses import dataclass
from typing import Any

from .model import Block, Document, Inline


@dataclass
class Style:
    font_family: str | None = "Verdana"
    font_size: int | str | None = None  # px; None = default
    title_in_body: bool = False
    page_title: bool = True  # wrap HTML in a full document with <title>


def _font_open(style: Style) -> tuple[str, str]:
    parts = []
    if style.font_size:
        size = style.font_size
        parts.append(f"font-size: {size}px" if str(size).isdigit() else f"font-size: {size}")
    css = f' style="{"; ".join(parts)}"' if parts else ""
    face = f' face="{html.escape(style.font_family, quote=True)}"' if style.font_family else ""
    return (f"<font{face}>" if face else "") + (f"<span{css}>" if css else ""), ("</span>" if css else "") + ("</font>" if face else "")


def _styled(inner: str, style: Style) -> str:
    o, c = _font_open(style)
    return o + inner + c


def _html_inlines(inlines: list[Inline]) -> str:
    out = []
    for i in inlines:
        t = html.escape(i.text).replace("\n", "<br>")
        if i.bold:
            t = f"<b>{t}</b>"
        if i.italic:
            t = f"<i>{t}</i>"
        if i.link:
            t = f'<a href="{html.escape(i.link, quote=True)}">{t}</a>'
        out.append(t)
    return "".join(out)


def render_html(doc: Document, style: Style | None = None) -> str:
    style = style or Style()
    parts: list[str] = []
    if style.title_in_body and doc.title:
        parts.append(f"<div><b>{_styled(html.escape(doc.title), style)}</b></div><div>{_styled('<br>', style)}</div>")
    n = 0
    for idx, b in enumerate(doc.blocks):
        if b.kind == "heading":
            if idx:
                parts.append(f"<div>{_styled('<br>', style)}</div>")
            parts.append(f"<div><b>{_styled(_html_inlines(b.inlines), style)}</b></div>")
        elif b.kind == "divider":
            if b.text:
                parts.append(f"<div><b>{_styled(html.escape(b.text), style)}</b></div>")
            else:
                parts.append("<hr>")
        elif b.kind in ("bullet", "numbered"):
            if b.kind == "numbered":
                n += 1
                mark = f"{n}. "
            else:
                n = 0
                mark = "\u2022 "
            indent = "&nbsp;&nbsp;&nbsp;&nbsp;" * max(0, b.level - 1)
            extra = ""
            url = b.meta.get("url")
            if url and b.meta.get("show_url") and url != b.text:
                extra = " \u2014 " + html.escape(url)
            parts.append(f"<div>{_styled(indent + mark + _html_inlines(b.inlines) + extra, style)}</div>")
        elif b.kind == "table":
            n = 0
            rows = "".join("<tr>" + "".join(f"<td>{_html_inlines(c)}</td>" for c in r) + "</tr>" for r in b.rows)
            parts.append(f'<table border="1" cellpadding="4" style="border-collapse: collapse">{rows}</table>')
        elif b.kind == "code":
            n = 0
            parts.append(f"<pre>{html.escape(b.text)}</pre>")
        else:
            n = 0
            parts.append(f"<div>{_styled(_html_inlines(b.inlines) or '<br>', style)}</div>")
    body = "\n".join(parts)
    if not style.page_title:
        return body
    title = html.escape(doc.title or "")
    return ("<!DOCTYPE html>\n<html><head><meta charset=\"utf-8\">"
            f"<title>{title}</title></head><body>\n{body}\n</body></html>\n")


def _md_inlines(inlines: list[Inline]) -> str:
    out = []
    for i in inlines:
        t = i.text
        core = t.strip()
        if core and (i.bold or i.italic):
            lead = t[: len(t) - len(t.lstrip())]
            trail = t[len(t.rstrip()):]
            mark = "***" if i.bold and i.italic else ("**" if i.bold else "*")
            t = f"{lead}{mark}{core}{mark}{trail}"
        if i.link:
            t = f"[{t}]({i.link})" if t != i.link else f"<{i.link}>"
        out.append(t)
    return "".join(out).replace("\n", "  \n")


def render_markdown(doc: Document, style: Style | None = None) -> str:
    style = style or Style()
    lines: list[str] = []
    if style.title_in_body and doc.title:
        lines += [f"# {doc.title}", ""]
    prev = None
    n = 0
    for b in doc.blocks:
        if b.kind == "heading":
            if lines and lines[-1] != "":
                lines.append("")
            lines += ["#" * max(1, min(6, b.level)) + " " + _md_inlines(b.inlines), ""]
        elif b.kind == "divider":
            if b.text:
                if lines and lines[-1] != "":
                    lines.append("")
                lines.append("**" + b.text.replace("*", "\\*") + "**")
            else:
                lines.append("---")
        elif b.kind in ("bullet", "numbered"):
            if prev not in ("bullet", "numbered") and lines and lines[-1] != "":
                lines.append("")
            if b.kind == "numbered":
                n += 1
                mark = f"{n}."
            else:
                n = 0
                mark = "-"
            extra = ""
            url = b.meta.get("url")
            if url and b.meta.get("show_url") and url != b.text:
                extra = f" \u2014 <{url}>"
            lines.append("  " * max(0, b.level - 1) + f"{mark} " + _md_inlines(b.inlines) + extra)
        elif b.kind == "table":
            if lines and lines[-1] != "":
                lines.append("")
            rows = [[_md_inlines(c).replace("\n", " ") for c in r] for r in b.rows]
            if rows:
                width = max(len(r) for r in rows)
                rows = [r + [""] * (width - len(r)) for r in rows]
                lines.append("| " + " | ".join(rows[0]) + " |")
                lines.append("|" + "---|" * width)
                for r in rows[1:]:
                    lines.append("| " + " | ".join(r) + " |")
            lines.append("")
        elif b.kind == "code":
            fence = chr(96) * 3
            lines += [fence, b.text, fence, ""]
        else:
            n = 0
            if prev in ("bullet", "numbered"):
                lines.append("")
            lines += [_md_inlines(b.inlines), ""]
        prev = b.kind
    text = "\n".join(lines)
    text = re.sub(r"\n{3,}", "\n\n", text).strip() + "\n"
    return text


# ---------------------------------------------------------------- Notion

def _rt(text: str, link: str | None = None, bold: bool = False, italic: bool = False) -> dict[str, Any]:
    obj: dict[str, Any] = {"type": "text", "text": {"content": text}}
    if link:
        obj["text"]["link"] = {"url": link}
    ann = {}
    if bold:
        ann["bold"] = True
    if italic:
        ann["italic"] = True
    if ann:
        obj["annotations"] = ann
    return obj


def _notion_rich(inlines: list[Inline], bold: bool = False) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for i in inlines:
        text = i.text
        if not text:
            continue
        # Notion rich text content is limited to 2000 chars per item
        for k in range(0, len(text), 2000):
            out.append(_rt(text[k:k + 2000], i.link, bold or i.bold, i.italic))
    return out


def _nb(kind: str, rich: list[dict[str, Any]]) -> dict[str, Any]:
    return {"object": "block", "type": kind, kind: {"rich_text": rich}}


def render_notion_blocks(doc: Document, style: Style | None = None) -> list[dict[str, Any]]:
    style = style or Style()
    blocks: list[dict[str, Any]] = []
    if style.title_in_body and doc.title:
        blocks.append(_nb("heading_1", [_rt(doc.title, bold=True)]))
    for b in doc.blocks:
        if b.kind == "heading":
            lvl = 2 if b.level <= 2 else 3
            blocks.append(_nb(f"heading_{lvl}", _notion_rich(b.inlines, bold=True)))
        elif b.kind == "divider":
            if b.text:
                blocks.append(_nb("paragraph", [_rt(b.text, bold=True)]))
            else:
                blocks.append({"object": "block", "type": "divider", "divider": {}})
        elif b.kind in ("bullet", "numbered"):
            rich = _notion_rich(b.inlines)
            url = b.meta.get("url")
            if url and b.meta.get("show_url") and url != b.text:
                rich.append(_rt(" \u2014 "))
                rich.append(_rt(url, url))
            blocks.append(_nb("bulleted_list_item" if b.kind == "bullet" else "numbered_list_item", rich))
        elif b.kind == "table":
            width = max((len(r) for r in b.rows), default=1)
            rows = []
            for r in b.rows:
                cells = [_notion_rich(c) for c in r] + [[] for _ in range(width - len(r))]
                rows.append({"object": "block", "type": "table_row", "table_row": {"cells": cells}})
            blocks.append({"object": "block", "type": "table", "table": {
                "table_width": width, "has_column_header": False, "has_row_header": False, "children": rows}})
        elif b.kind == "code":
            blocks.append({"object": "block", "type": "code",
                           "code": {"rich_text": [_rt(b.text[:2000])], "language": "plain text"}})
        else:
            blocks.append(_nb("paragraph", _notion_rich(b.inlines)))
    return blocks


RENDERERS = {"html": render_html, "markdown": render_markdown, "md": render_markdown, "notion": render_notion_blocks}
