"""Section handling and link enrichment: inline links and an appended reference guide."""
from __future__ import annotations

import copy
import re
from dataclasses import dataclass, field
from typing import Any

from .links import Term, find_matches, inline_link_patterns, unique_terms
from .model import Block, Document, Inline, bullet, divider, heading


@dataclass
class SectionConfig:
    order: list[str] = field(default_factory=list)
    aliases: dict[str, list[str]] = field(default_factory=dict)  # canonical -> patterns (regex ok)
    default_section: str | None = None  # where unlabelled leading content goes
    drop_unmatched: bool = False
    heading_level: int = 2
    labels_from_headings: bool = True
    keep_unlisted: str = "end"  # end | original: where sections not named in order go


@dataclass
class LinkConfig:
    inline: bool = False
    inline_all_occurrences: bool = False
    reference_guide: bool = True
    guide_title: str = "Reference Guide"
    divider_style: str = "*** {name} ***"
    links_label: str = "Links"
    include_sections: list[str] | None = None  # only match terms inside these sections
    exclude_sections: list[str] = field(default_factory=list)
    dedupe: bool = True
    plurals: bool = True
    show_urls: bool = True  # HTML/Markdown: print the URL after the link title


def _canon(label: str, cfg: SectionConfig) -> str | None:
    lab = label.strip().lower()
    for name in cfg.order:
        if lab == name.lower():
            return name
    for name, pats in cfg.aliases.items():
        for p in pats:
            try:
                if re.search(p, label, re.I):
                    return name
            except re.error:
                if p.lower() == lab:
                    return name
    for name in cfg.order:
        if name.lower() in lab:
            return name
    return None


def apply_sections(doc: Document, cfg: SectionConfig) -> Document:
    """Group blocks into labelled sections and optionally reorder them.

    Section labels come from headings (e.g. produced by a 'sections' layout or Word/Markdown headings).
    """
    if not cfg.order and not cfg.aliases:
        return doc
    groups: dict[str | None, list[Block]] = {}
    seq: list[str | None] = []
    current: str | None = None
    leading: list[Block] = []
    for b in doc.blocks:
        if b.kind == "heading" and cfg.labels_from_headings:
            canon = _canon(b.text, cfg) or b.text.strip()
            current = canon
            if current not in groups:
                groups[current] = []
                seq.append(current)
            continue  # heading is re-created
        if current is None:
            leading.append(b)
        else:
            groups[current].append(b)
    out: list[Block] = []
    if leading:
        if cfg.default_section:
            groups.setdefault(cfg.default_section, [])
            groups[cfg.default_section] = leading + groups[cfg.default_section]
            if cfg.default_section not in seq:
                seq.append(cfg.default_section)
        else:
            out.extend(leading)
    if cfg.drop_unmatched:
        final = [n for n in cfg.order if n in groups]
    elif cfg.keep_unlisted == "original":
        final = list(seq)  # keep the source order as-is
    else:
        final = [n for n in cfg.order if n in groups] + [n for n in seq if n not in cfg.order]
    for name in final:
        blocks = groups.get(name) or []
        if not blocks:
            continue
        out.append(heading(name, level=cfg.heading_level, section=name))
        for b in blocks:
            b = copy.copy(b)
            b.meta = dict(b.meta, section=name)
            out.append(b)
    return Document(blocks=out, title=doc.title, metadata=dict(doc.metadata))


def _section_of(blocks: list[Block]) -> list[str | None]:
    cur: str | None = None
    res = []
    for b in blocks:
        if b.kind == "heading":
            cur = b.meta.get("section", b.text)
        res.append(b.meta.get("section", cur) if b.kind != "heading" else cur)
    return res


def _allowed(section: str | None, cfg: LinkConfig) -> bool:
    s = (section or "").strip().lower()
    if any(s == x.strip().lower() for x in cfg.exclude_sections):
        return False
    if cfg.include_sections is not None:
        return any(s == x.strip().lower() for x in cfg.include_sections)
    return True


def _apply_inline(block: Block, terms: list[Term], cfg: LinkConfig, linked: set[str]) -> None:
    if block.kind in ("heading", "code", "divider"):
        return
    targets = [block.inlines] if block.kind != "table" else [c for r in block.rows for c in r]
    for inlines in targets:
        for term in terms:
            if cfg.dedupe and not cfg.inline_all_occurrences and term.name.lower() in linked:
                continue
            url = term.links[0].url if term.links else None
            if not url:
                continue
            pats = inline_link_patterns(term, cfg.plurals)
            if term.match_mode == "count":
                # e.g. "run 800m": the number follows the word
                pats.append(re.compile(r"(?<!\w)" + re.escape(term.name) + r"s?(?=\s+\d)", re.I))
            hits = 0
            for rx in pats:
                pos = 0
                while pos < len(inlines):
                    inl = inlines[pos]
                    pos += 1
                    if inl.link or not inl.text:
                        continue
                    m = rx.search(inl.text)
                    if not m:
                        continue
                    before, mid, after = inl.text[:m.start()], inl.text[m.start():m.end()], inl.text[m.end():]
                    new = []
                    if before:
                        new.append(Inline(before, bold=inl.bold, italic=inl.italic))
                    new.append(Inline(mid, link=url, bold=inl.bold, italic=inl.italic))
                    if after:
                        new.append(Inline(after, bold=inl.bold, italic=inl.italic))
                    inlines[pos - 1:pos] = new
                    pos = pos - 1 + len(new) - (1 if after else 0)  # re-scan the remainder
                    hits += 1
                    linked.add(term.name.lower())
                    if not cfg.inline_all_occurrences:
                        break
                if hits and not cfg.inline_all_occurrences:
                    break


def build_guide(terms: list[Term], cfg: LinkConfig) -> list[Block]:
    if not terms:
        return []
    blocks: list[Block] = [heading(cfg.guide_title, level=2, guide=True)]
    seen_notes: set[str] = set()
    for term in terms:
        blocks.append(heading(term.name, level=3, guide=True))
        for sec, items in term.sections.items():
            fresh = []
            for it in items:
                key = re.sub(r"\W+", " ", it.lower()).strip()
                if cfg.dedupe and key in seen_notes:
                    continue
                seen_notes.add(key)
                fresh.append(it)
            if not fresh:
                continue
            blocks.append(divider(cfg.divider_style.format(name=sec)))
            blocks.extend(bullet(it, guide=True) for it in fresh)
        links: list = []
        urls: set[str] = set()
        for l in term.links:
            if l.url in urls:
                continue
            urls.add(l.url)
            links.append(l)
        if links:
            if term.sections:
                blocks.append(divider(cfg.divider_style.format(name=cfg.links_label)))
            for l in links:
                blocks.append(Block("bullet", [Inline(l.label, link=l.url)], meta={"guide": True, "url": l.url,
                                                                                 "show_url": cfg.show_urls}))
    return blocks


@dataclass
class EnrichResult:
    document: Document
    matched: list[Term]
    guide_terms: list[Term]


def enrich(doc: Document, terms: list[Term], cfg: LinkConfig) -> EnrichResult:
    doc = Document(blocks=copy.deepcopy(doc.blocks), title=doc.title, metadata=dict(doc.metadata))
    sections = _section_of(doc.blocks)
    idxs = [i for i, b in enumerate(doc.blocks) if b.kind != "heading" and _allowed(sections[i], cfg)]
    matches = find_matches([doc.blocks[i].text for i in idxs], terms, plurals=cfg.plurals)
    matched = unique_terms(matches)
    if cfg.inline:
        linked: set[str] = set()
        # link in order of appearance
        for i in idxs:
            _apply_inline(doc.blocks[i], matched, cfg, linked)
    if cfg.reference_guide:
        doc.blocks.extend(build_guide(matched, cfg))
    return EnrichResult(doc, matched, matched if cfg.reference_guide else [])
