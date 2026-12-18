# doc-to-notes

Copy content from a spreadsheet (CSV, Excel, Google Sheets), a Word document, or a
text/Markdown file, enrich it with links from a configurable link library, and deliver
it to **Apple Notes**, **Notion**, or an **HTML/Markdown file** (for Obsidian, previewing, or piping elsewhere).

- Pluggable **source adapters**: `csv`, `xlsx`, `google_sheets`, `docx`, `text` (plus `markdown` alias)
- Pluggable **destination adapters**: `apple_notes`, `notion`, `file`
- Link enrichment: keyword/alias matching, inline links, and an appended **Reference Guide** with
  per-term sub-sections (standards, tips, scaling, ...) and one or more links per term
- Renders to HTML (styled font/size, e.g. for Apple Notes), Markdown, and Notion blocks with clickable rich-text links
- `--dry-run` everywhere

## Screenshots

### CLI (`list-adapters` and `sync --dry-run`)

<img src="docs/screenshot-cli.png" alt="CLI (list-adapters and sync --dry-run)" width="760">

### Rendered note with inline links and Reference Guide

<img src="docs/screenshot-rendered-note.png" alt="Rendered note with inline links and Reference Guide" width="440">

## Install

```bash
pip install .                 # core (CSV, Google Sheets CSV export/JSON, text/Markdown, all destinations)
pip install ".[all]"          # adds openpyxl (xlsx) and python-docx (docx)
pip install ".[dev]"          # plus pytest
```

Requires Python 3.10+. Apple Notes delivery requires macOS.

## Quickstart

```bash
cd examples

# Preview only (nothing is written)
doc-to-notes sync -c config.example.json --dry-run

# Write the HTML file configured in the config
doc-to-notes sync -c config.example.json

# Without a config: pick adapters on the command line
doc-to-notes sync --source xlsx -i training_plan.xlsx --range B2:B6 --links links.example.json --dry-run --preview markdown
doc-to-notes sync --source docx -i session_plan.docx --links links.example.json -o out/session.md
doc-to-notes sync --source text -i session_notes.md --destination notion --dry-run --preview notion

doc-to-notes list-adapters
```

## CLI

| Command | Description |
|---|---|
| `doc-to-notes sync [options]` | Read the source, apply sections and link enrichment, deliver |
| `doc-to-notes list-adapters` | List registered source and destination adapters |
| `doc-to-notes --version` | Print version |

`sync` options:

| Option | Meaning |
|---|---|
| `-c, --config FILE` | JSON config (see below). Optional if `--source`/`--input` are given |
| `--source NAME` | Override `source.type` |
| `-i, --input PATH` | Override `source.path` |
| `--range A1` | Override `source.range` (e.g. `E1:E13`) |
| `--links FILE` | Override `links.library` (JSON or CSV) |
| `--destination NAME` | Override `destination.type` |
| `-o, --output PATH` | Write to this file (implies the `file` destination) |
| `--title TEXT` | Override the note title |
| `--dry-run` | Do not write anywhere; print a preview |
| `--preview html\|markdown\|notion\|none` | Which rendering to print on dry-run |
| `--json` | Print a JSON summary (title, hash, matched terms, delivery result) |

## Config schema

Relative paths are resolved against the config file's folder first, then the working directory.

```json
{
  "title": "Training Session {date}",
  "source": {"type": "csv", "path": "training_plan.csv", "range": "A2:B6", "layout": "sections"},
  "sections": {
    "order": ["Briefing", "Warm-up", "Main Session", "Cool Down"],
    "aliases": {"Warm-up": ["warm.?up"], "Cool Down": ["cool.?down"]},
    "keep_unlisted": "original",
    "drop_unmatched": false,
    "default_section": null,
    "heading_level": 2
  },
  "links": {
    "library": "links.example.json",
    "inline": true,
    "inline_all_occurrences": false,
    "reference_guide": true,
    "guide_title": "Reference Guide",
    "divider_style": "*** {name} ***",
    "links_label": "Links",
    "include_sections": null,
    "exclude_sections": ["Briefing", "Warm-up", "Cool Down"],
    "dedupe": true,
    "plurals": true,
    "show_urls": true
  },
  "style": {"font_family": "Verdana", "font_size": 18, "title_in_body": false, "page_title": true},
  "destination": {"type": "file", "path": "build/training_session.html"}
}
```

**Title templates**: `{date}` (M.D.YYYY), `{iso_date}`, `{today}`, `{year}`, `{month}`, `{day}`,
`{source_name}`, `{source_title}`, and strftime formats such as `{date:%d %b %Y}`. `{date}` uses the
first date found in the content (ISO, `5-Jan-2027`, or `1/5/2027`), otherwise today.

### Source options

Grid sources (`csv`, `xlsx`, `google_sheets`) share:

- `range`: A1 notation — `E1:E13`, `A1:C9`, `E1`, whole column `E:E`, whole rows `2:5`; may include a sheet prefix (`'My Tab'!E1:E13`). Omit for the whole sheet.
- `mode`: `cells` (default: each non-empty cell is a paragraph, line breaks inside cells kept), `rows` (one line per row, joined by `separator`), `markdown` (cells parsed as Markdown).
- `layout`: `text` (default) or `sections` — the first column of the range holds section labels and the remaining columns hold the content; each label becomes a heading.

| Type | Options |
|---|---|
| `csv` | `path` or `url` (local file or http(s) URL), `delimiter`, `headers` |
| `xlsx` | `path`, `sheet` (name, default first sheet) |
| `google_sheets` | `spreadsheet_id` (id or URL) or `url` (explicit CSV export URL) or `json_path` (local exported JSON); `sheet` (tab name) or `gid`; `token_env` (env var with an OAuth bearer token); `api_key_env` |
| `docx` | `path`, `tables` (`rows` default, or `table` to keep a table block), `include_tables` |
| `text` | `path`, `format` (`auto`, `markdown`, `plain`) |

Local JSON exports accepted by `google_sheets`: `{"values": [[...]]}`, a plain `[[...]]` row array,
`{"sheets": {"Tab": [[...]]}}`, `{"sheets": [{"name": "Tab", "values": [...]}]}`, or a full
`spreadsheets.get` response with grid data.

For Google Sheets, the sheet must be shared by link (or published), or you pass a token through
`token_env`. If Google returns an HTML sign-in page, the adapter reports a clear error.

### Sections

Headings (from `layout: sections`, Word headings, or Markdown headings) define sections.
`order` lists canonical section names in the order you want them; `aliases` maps heading text
(regex, case-insensitive) to canonical names. Sections not listed in `order` go to the end
(`keep_unlisted: "end"`, default) or stay where they are (`"original"`). `drop_unmatched: true`
keeps only the listed sections. Section names are also what `links.include_sections` /
`links.exclude_sections` refer to.

### Link library

JSON (`examples/links.example.json`):

```json
{
  "terms": [
    {
      "name": "Push-up",
      "aliases": ["push up", "pushups"],
      "links": [{"title": "Push-up demo", "url": "https://example.com/videos/push-up"}, "https://example.com/other"],
      "sections": {"Standards": ["Body stays in one line"], "Tips": ["Brace your core"]},
      "scaling": ["Knee push-up"],
      "match": "word"
    }
  ]
}
```

- `links` may be strings or `{title, url}` objects; `"url"` sets a single link.
- `sections` holds named sub-sections; the convenience keys `notes`, `standards`, `tips`, `cues`, `scaling`, `progressions` become sections too.
- `match`: `word` (default, whole-word match) or `count` — only match next to a number, for common words like "run" or "row" (`400m run`, `run 800m`, `5 min row`).
- Plurals/singulars are matched automatically (`plurals: false` disables). Longer phrases win on overlap.
- A top-level list, `{"terms": [...]}`, or `{"entries": [...]}` is accepted.

CSV (`examples/links.example.csv`): columns `name, aliases, url, link_title, section, notes`.
Separate aliases with `;` or `|` and notes with `|`. Rows with the same `name` are merged.

Enrichment behaviour:

- **Reference guide** (default on): appended after the content. Terms appear once, in order of first
  appearance. Each term gets its sub-sections under divider lines such as `*** Standards ***`, then its links.
  With `dedupe` (default), repeated note lines across terms and duplicate link URLs are removed.
- **Inline links** (`inline: true`): matched terms in the body become links to the term's first URL.
  By default only the first occurrence of each term is linked (`inline_all_occurrences` links every one).
  Existing links are never nested.
- **Scope**: `include_sections` / `exclude_sections` restrict which sections are scanned for terms
  (e.g. skip warm-up and cool-down).

### Style

`font_family` and `font_size` (px) style the HTML output. `title_in_body` repeats the title as a body
heading (off by default, because Apple Notes already shows the note name). `page_title` wraps HTML files
in a full document.

### Destination options

| Type | Options |
|---|---|
| `file` | `path` (file, or directory ending in `/`), `format` (`html`, `markdown`, `notion`; default from extension), `output_dir` |
| `apple_notes` | `folder` (created if missing), `timeout`, `osascript` |
| `notion` | `parent_page_id` **or** `database_id`, `title_property` (databases), `api_key_env` (default `NOTION_API_KEY`), `notion_version`, `update_existing` |

**Apple Notes**: finds a note with exactly the given title in the folder; creates it if missing,
otherwise replaces its body. The HTML body is written to a temp file and read by AppleScript, and the
title/folder are passed as arguments, so quotes and special characters in the content are safe.
Note: replacing the body overwrites manual edits made inside that note.

**Notion**: creates a page through the REST API with headings, paragraphs, lists, tables, and real
clickable rich-text links; pages over 100 blocks are appended in chunks. `update_existing: true`
finds a page with the same title under the parent and replaces its content. Dry-run prints the payload
without needing an API key. Create an internal integration, share the parent page/database with it,
and export its token as `NOTION_API_KEY`.

## Adding a custom adapter

### Custom source

```python
# my_adapters.py
from doc_to_notes.sources import BaseSource, register_source
from doc_to_notes.model import Document, blocks_from_markdown

@register_source("html_page")
class HtmlPageSource(BaseSource):
    description = "Example: read an HTML file and keep its text"

    def __init__(self, path: str, **extra):
        super().__init__(**extra)
        self.path = path

    def read(self) -> Document:
        import re
        from pathlib import Path
        text = re.sub(r"<[^>]+>", "", Path(self.path).read_text())
        return Document(blocks=blocks_from_markdown(text))
```

### Custom destination

```python
from doc_to_notes.destinations import BaseDestination, DeliveryResult, register_destination
from doc_to_notes.render import render_markdown

@register_destination("stdout")
class StdoutDestination(BaseDestination):
    description = "Print Markdown to stdout"
    format = "markdown"

    def deliver(self, doc, title, *, dry_run=False, style=None):
        print(render_markdown(doc, style))
        return DeliveryResult("stdout", "dry-run" if dry_run else "written", title)
```

Load your adapters before running, e.g. `python -c "import my_adapters, doc_to_notes.cli as c; c.main()"`,
or import them from your own script and call `doc_to_notes.pipeline.run(config)`. Then use
`{"source": {"type": "html_page", ...}}` or `--destination stdout`.

## Library usage

```python
from doc_to_notes.pipeline import load_config, run

result = run(load_config("examples/config.example.json"), dry_run=True)
print(result.title, result.matched)
print(result.outputs["markdown"])
```

## Tests

```bash
pip install ".[dev]"
pytest
```

## License

MIT
