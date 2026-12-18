"""Configurable link library: load terms from JSON/CSV and match them in document text."""
from __future__ import annotations

import csv
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable


@dataclass
class Link:
    url: str
    title: str | None = None

    @property
    def label(self) -> str:
        return self.title or self.url


@dataclass
class Term:
    name: str
    aliases: list[str] = field(default_factory=list)
    links: list[Link] = field(default_factory=list)
    sections: dict[str, list[str]] = field(default_factory=dict)
    match_mode: str = "word"  # word | count (only match when preceded by a number)

    @property
    def phrases(self) -> list[str]:
        return [self.name, *self.aliases]


@dataclass
class Match:
    term: Term
    start: int
    end: int
    block_index: int


def _as_list(v: Any) -> list[str]:
    if v is None:
        return []
    if isinstance(v, str):
        return [s.strip() for s in re.split(r"[;|\n]", v) if s.strip()]
    return [str(x).strip() for x in v if str(x).strip()]


def _links(v: Any) -> list[Link]:
    out: list[Link] = []
    if not v:
        return out
    if isinstance(v, str):
        v = [v]
    if isinstance(v, dict):
        v = [v]
    for item in v:
        if isinstance(item, str):
            if item.strip():
                out.append(Link(item.strip()))
        elif isinstance(item, dict) and item.get("url"):
            out.append(Link(str(item["url"]).strip(), (item.get("title") or item.get("label") or None)))
    return out


def _term_from_obj(obj: dict[str, Any]) -> Term:
    sections: dict[str, list[str]] = {}
    for key, val in (obj.get("sections") or {}).items():
        items = _as_list(val) if isinstance(val, str) else [str(x) for x in (val or [])]
        if items:
            sections[str(key)] = items
    # convenience keys become sections
    for key in ("notes", "standards", "tips", "cues", "scaling", "progressions"):
        if obj.get(key):
            val = obj[key]
            sections.setdefault(key.capitalize(), _as_list(val) if isinstance(val, str) else [str(x) for x in val])
    links = _links(obj.get("links")) + _links(obj.get("url"))
    aliases = _as_list(obj.get("aliases"))
    if obj.get("abbreviations"):
        aliases += _as_list(obj["abbreviations"])
    # de-duplicate links by URL, keep order
    seen: set[str] = set()
    uniq = []
    for l in links:
        if l.url not in seen:
            seen.add(l.url)
            uniq.append(l)
    return Term(name=str(obj["name"]).strip(), aliases=aliases, links=uniq, sections=sections,
                match_mode=str(obj.get("match", "word")).lower())


def load_library(path: str | Path) -> list[Term]:
    """Load a link library from JSON or CSV.

    JSON: a list of term objects, or {"terms": [...]} (also accepts {"entries": [...]}).
      Term object: {"name": ..., "aliases": [...], "links": [{"title":..., "url":...}] or ["url"],
                    "url": "..." (single link), "sections": {"Standards": [...], "Tips": [...]},
                    "notes"/"tips"/"standards"/"scaling": [...] (become sections),
                    "match": "word" | "count"}
    CSV columns: name, aliases (separated by ; or |), url, link_title, section, notes (separated by |).
      Multiple rows with the same name are merged.
    """
    p = Path(path)
    if p.suffix.lower() == ".csv":
        return _load_csv(p)
    data = json.loads(p.read_text(encoding="utf-8"))
    if isinstance(data, dict):
        items = data.get("terms") or data.get("entries") or data.get("movements") or []
        if isinstance(items, dict):
            items = [dict(v, name=v.get("name", k)) for k, v in items.items()]
    else:
        items = data
    return [_term_from_obj(o) for o in items if isinstance(o, dict) and o.get("name")]


def _load_csv(p: Path) -> list[Term]:
    merged: dict[str, dict[str, Any]] = {}
    with p.open(newline="", encoding="utf-8-sig") as fh:
        for row in csv.DictReader(fh):
            row = {(k or "").strip().lower(): (v or "").strip() for k, v in row.items()}
            name = row.get("name") or row.get("term")
            if not name:
                continue
            obj = merged.setdefault(name.lower(), {"name": name, "aliases": [], "links": [], "sections": {}})
            obj["aliases"] += _as_list(row.get("aliases"))
            if row.get("url"):
                obj["links"].append({"url": row["url"], "title": row.get("link_title") or row.get("title") or None})
            if row.get("notes"):
                sec = row.get("section") or "Notes"
                obj["sections"].setdefault(sec, []).extend(_as_list(row["notes"]))
            if row.get("match"):
                obj["match"] = row["match"]
    return [_term_from_obj(o) for o in merged.values()]


# ------------------------------------------------------------------ matching

def _norm(s: str) -> str:
    s = s.lower().replace("&", " and ")
    s = re.sub(r"[\u2019']", "", s)
    s = re.sub(r"[^a-z0-9\n]+", " ", s)
    return s


def _plural_variants(phrase: str) -> set[str]:
    out = {phrase}
    toks = phrase.split()
    if not toks:
        return out
    last = toks[-1]
    head = " ".join(toks[:-1])
    def add(w: str) -> None:
        out.add((head + " " + w).strip())
    if last.endswith("ies") and len(last) > 4:
        add(last[:-3] + "y")
    elif last.endswith("es") and len(last) > 3 and last[:-2].endswith(("s", "x", "z", "ch", "sh")):
        add(last[:-2])
    if last.endswith("s") and not last.endswith("ss") and len(last) > 2:
        add(last[:-1])
    else:
        add(last + "s")
        if last.endswith(("s", "x", "z", "ch", "sh")):
            add(last + "es")
        if last.endswith("y") and len(last) > 2:
            add(last[:-1] + "ies")
    return out


def _phrase_regex(phrase: str, mode: str) -> re.Pattern[str] | None:
    n = re.sub(r"\s+", " ", _norm(phrase)).strip()
    if not n:
        return None
    body = r"\s+".join(re.escape(t) for t in n.split())
    if mode == "count":
        return re.compile(r"(?:(?<=\d )|(?:^|\n)[ ]*(?:\d+[ ]+)|\b\d+\s*(?:m|km|k|mi|yd)\s+)" + body + r"\b" r"|" + body + r"(?=\s+\d)")
    return re.compile(r"(?<![a-z0-9])" + body + r"(?![a-z0-9])")


def find_matches(texts: list[str], terms: list[Term], *, plurals: bool = True) -> list[Match]:
    """Find term occurrences across a list of texts (one per block).

    Longest phrase wins on overlap; each term is reported once per occurrence.
    """
    patterns: list[tuple[re.Pattern[str], Term, int]] = []
    for term in terms:
        phrases: set[str] = set()
        for p in term.phrases:
            n = re.sub(r"\s+", " ", _norm(p)).strip()
            if n:
                phrases |= _plural_variants(n) if plurals else {n}
        for p in phrases:
            rx = _phrase_regex(p, term.match_mode)
            if rx:
                patterns.append((rx, term, len(p)))
    patterns.sort(key=lambda x: -x[2])
    matches: list[Match] = []
    for bi, text in enumerate(texts):
        hay = _norm(text)
        occupied = [False] * (len(hay) + 1)
        cands = []
        for rx, term, ln in patterns:
            for m in rx.finditer(hay):
                cands.append((m.start(), -ln, m.end(), term))
        cands.sort(key=lambda c: (c[0], c[1]))
        for a, _, b, term in cands:
            if any(occupied[a:b]):
                continue
            for i in range(a, b):
                occupied[i] = True
            matches.append(Match(term, a, b, bi))
    matches.sort(key=lambda m: (m.block_index, m.start))
    return matches


def unique_terms(matches: Iterable[Match]) -> list[Term]:
    seen: set[str] = set()
    out: list[Term] = []
    for m in matches:
        key = m.term.name.lower()
        if key not in seen:
            seen.add(key)
            out.append(m.term)
    return out


def inline_link_patterns(term: Term, plurals: bool = True) -> list[re.Pattern[str]]:
    """Case-insensitive regexes that find a term's phrases in original (un-normalized) text."""
    pats = []
    phrases: set[str] = set()
    for p in term.phrases:
        n = re.sub(r"\s+", " ", _norm(p)).strip()
        if n:
            phrases |= _plural_variants(n) if plurals else {n}
    for p in sorted(phrases, key=len, reverse=True):
        # allow punctuation/whitespace variations between words (e.g. push-up vs push up)
        body = r"[\s\-_]*".join(re.escape(t) for t in p.split())
        pats.append(re.compile(r"(?<!\w)" + body + r"(?!\w)", re.I))
    return pats
