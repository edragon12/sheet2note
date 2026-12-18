
"""Command-line interface: doc-to-notes sync | list-adapters."""
from __future__ import annotations

import argparse
import json
import sys
from typing import Any

from . import __version__


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="doc-to-notes",
                                description="Copy content from spreadsheets, Word docs or text files into "
                                            "Apple Notes, Notion, or files, with configurable link enrichment.")
    p.add_argument("--version", action="version", version=f"doc-to-notes {__version__}")
    sub = p.add_subparsers(dest="command")

    s = sub.add_parser("sync", help="read a source, enrich it with links, and deliver it")
    s.add_argument("-c", "--config", help="JSON config file")
    s.add_argument("--source", help="override source adapter (csv, xlsx, google_sheets, docx, text)")
    s.add_argument("-i", "--input", help="override source path/URL")
    s.add_argument("--range", help="override A1 range, e.g. E1:E13")
    s.add_argument("--links", help="override link library (JSON or CSV)")
    s.add_argument("--destination", "--dest", dest="destination", help="override destination (apple_notes, notion, file)")
    s.add_argument("-o", "--output", help="write to this file (implies the file destination)")
    s.add_argument("--title", help="override note title (supports {date}, {iso_date}, {today}, {source_name})")
    s.add_argument("--dry-run", action="store_true", help="do not write anywhere; print what would be delivered")
    s.add_argument("--preview", choices=["html", "markdown", "notion", "none"], default=None,
                   help="which rendering to print on --dry-run (default: the destination's format)")
    s.add_argument("--json", action="store_true", help="print a JSON summary instead of text")

    sub.add_parser("list-adapters", help="list available source and destination adapters")
    return p


def _cmd_list() -> int:
    from .destinations import destination_descriptions
    from .sources import source_descriptions

    print("Sources:")
    for k, v in source_descriptions().items():
        print(f"  {k:<15} {v}")
    print("Destinations:")
    for k, v in destination_descriptions().items():
        print(f"  {k:<15} {v}")
    return 0


def _cmd_sync(a: argparse.Namespace) -> int:
    from .pipeline import ConfigError, load_config, run

    cfg: dict[str, Any] = load_config(a.config) if a.config else {}
    overrides = {"source": a.source, "input": a.input, "range": a.range, "links": a.links,
                 "destination": a.destination, "output": a.output, "title": a.title}
    try:
        res = run(cfg, dry_run=a.dry_run, overrides=overrides)
    except (ConfigError, Exception) as exc:  # noqa: BLE001 - CLI reports errors cleanly
        if isinstance(exc, KeyboardInterrupt):
            raise
        print(f"error: {exc}", file=sys.stderr)
        return 1

    d = res.delivery
    if a.json:
        out = {"title": res.title, "hash": res.content_hash, "matched": res.matched,
               "blocks": len(res.document.blocks), "dry_run": a.dry_run,
               "delivery": d.to_dict() if d else None}
        print(json.dumps(out, indent=2, ensure_ascii=False))
        return 0

    print(f"title: {res.title}")
    print(f"hash: {res.content_hash}")
    print(f"matched terms: {', '.join(res.matched) or '(none)'}")
    if d:
        print(f"destination: {d.destination} -> {d.target} [{d.action}]")
    else:
        print("destination: (none)")
    if a.dry_run or not d:
        preview = a.preview
        if preview is None:
            fmt = (d.detail.get("format") if d else None) or "markdown"
            preview = {"md": "markdown"}.get(fmt, fmt)
        if preview != "none":
            print(f"\n--- {preview} preview ---")
            if preview == "notion":
                print(json.dumps(res.outputs["notion"], indent=2, ensure_ascii=False))
            else:
                print(res.outputs.get(preview, res.outputs["markdown"]))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    a = parser.parse_args(argv)
    if a.command == "list-adapters":
        return _cmd_list()
    if a.command == "sync":
        return _cmd_sync(a)
    parser.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
