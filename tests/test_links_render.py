
import json

from doc_to_notes.enrich import LinkConfig, SectionConfig, apply_sections, enrich
from doc_to_notes.links import find_matches, load_library, unique_terms
from doc_to_notes.model import Document, blocks_from_markdown, heading, paragraph
from doc_to_notes.render import Style, render_html, render_markdown, render_notion_blocks
from doc_to_notes.sources import get_source


def test_load_json_library(library):
    terms = load_library(library)
    assert [t.name for t in terms] == ["Back Squat", "Push-up", "Run", "Plank"]
    push = terms[1]
    assert [l.url for l in push.links] == ["https://example.com/push-up", "https://example.com/push-up-scaling"]
    assert push.sections["Scaling"] == ["Knee push-up"]
    assert terms[3].links[0].url == "https://example.com/plank"


def test_load_csv_library(examples):
    terms = load_library(examples / "links.example.csv")
    dl = next(t for t in terms if t.name == "Deadlift")
    assert dl.aliases == ["deadlifts", "DL"]
    assert dl.sections["Standards"] == ["Bar over mid-foot", "Hips and shoulders rise together"]
    assert dl.sections["Scaling"] == ["Kettlebell deadlift", "Rack pull"]


def test_matching_plurals_and_count_mode(library):
    terms = load_library(library)
    m = unique_terms(find_matches(["Push-ups 3x10\nBack squats\n400m run x 3\nWe run a tight ship"], terms))
    assert [t.name for t in m] == ["Push-up", "Back Squat", "Run"]
    m = unique_terms(find_matches(["run 800m then 21 back squats"], terms))
    assert [t.name for t in m] == ["Run", "Back Squat"]


def test_matching_word_boundaries(library):
    terms = load_library(library)
    plank = [t for t in terms if t.name == "Plank"]
    assert not find_matches(["planking"], plank)
    assert not find_matches(["squatter"], [terms[0]])


def _doc():
    return Document(blocks=[heading("Warm-up"), paragraph("Air squats x 15"),
                            heading("Main"), paragraph("Back Squat 5x5\nPush-ups\nBack squat again"),
                            heading("Cool Down"), paragraph("Plank hold")])


def test_reference_guide_dedupe_and_section_filters(library):
    terms = load_library(library)
    res = enrich(_doc(), terms, LinkConfig(exclude_sections=["Warm-up", "Cool Down"]))
    assert [t.name for t in res.matched] == ["Back Squat", "Push-up"]
    text = res.document.text
    guide = text[text.index("Reference Guide"):]
    assert guide.count("Brace first") == 1  # repeated note deduplicated across terms
    assert "*** Standards ***" in guide and "*** Scaling ***" in guide and "*** Links ***" in guide

    res = enrich(_doc(), terms, LinkConfig(include_sections=["Cool Down"]))
    assert [t.name for t in res.matched] == ["Plank"]

    res = enrich(_doc(), terms, LinkConfig(reference_guide=False))
    assert "Reference Guide" not in res.document.text
    assert [t.name for t in res.matched] == ["Back Squat", "Push-up", "Plank"]


def test_inline_links_first_occurrence_only(library):
    terms = load_library(library)
    res = enrich(_doc(), terms, LinkConfig(inline=True, reference_guide=False))
    linked = [i.text for b in res.document.blocks for i in b.inlines if i.link]
    assert linked == ["squats", "Push-ups", "Plank"]  # Back Squat already linked via "squats" in the warm-up
    res = enrich(_doc(), terms, LinkConfig(inline=True, inline_all_occurrences=True, reference_guide=False))
    linked = [i.text for b in res.document.blocks for i in b.inlines if i.link]
    assert linked == ["squats", "Back Squat", "Push-ups", "Back squat", "Plank"]


def test_inline_does_not_nest_existing_links(library):
    terms = load_library(library)
    doc = Document(blocks=blocks_from_markdown("See [Back Squat](https://example.com/other) notes"))
    res = enrich(doc, terms, LinkConfig(inline=True, reference_guide=False))
    links = [i.link for b in res.document.blocks for i in b.inlines if i.link]
    assert links == ["https://example.com/other"]


def test_sections_reorder():
    doc = Document(blocks=[heading("Cool Down"), paragraph("stretch"), heading("Intro"), paragraph("hi"),
                           heading("Warmup"), paragraph("row"), heading("Main"), paragraph("work")])
    cfg = SectionConfig(order=["Warm-up", "Main", "Cool Down"], aliases={"Warm-up": ["warm.?up"]})
    out = apply_sections(doc, cfg)
    assert [b.text for b in out.blocks if b.kind == "heading"] == ["Warm-up", "Main", "Cool Down", "Intro"]
    out = apply_sections(doc, SectionConfig(order=["Main", "Warm-up"], keep_unlisted="original",
                                            aliases={"Warm-up": ["warm.?up"]}))
    assert [b.text for b in out.blocks if b.kind == "heading"] == ["Cool Down", "Intro", "Warm-up", "Main"]
    out = apply_sections(doc, SectionConfig(order=["Main"], drop_unmatched=True))
    assert [b.text for b in out.blocks] == ["Main", "work"]


def _enriched(library):
    return enrich(_doc(), load_library(library), LinkConfig(inline=True)).document


def test_render_html(library):
    doc = _enriched(library)
    doc.title = "Session"
    out = render_html(doc, Style(font_family="Verdana", font_size=18))
    assert 'face="Verdana"' in out and "font-size: 18px" in out
    assert '<a href="https://example.com/back-squat">squats</a>' in out
    assert '<a href="https://example.com/push-up">Push-ups</a>' in out
    assert "Back squat video</a> \u2014 https://example.com/back-squat" in out
    assert "*** Standards ***" in out
    assert "<title>Session</title>" in out


def test_render_html_escapes():
    doc = Document(blocks=[paragraph("<script>alert(1)</script> & co")])
    out = render_html(doc)
    assert "<script>" not in out and "&lt;script&gt;" in out and "&amp; co" in out


def test_render_markdown(library):
    out = render_markdown(_enriched(library))
    assert "## Reference Guide" in out
    assert "### Back Squat" in out
    assert "[squats](https://example.com/back-squat)" in out
    assert "[Push-ups](https://example.com/push-up)" in out
    assert "**\\*\\*\\* Standards \\*\\*\\***" in out
    assert "- Hips below parallel" in out


def test_render_markdown_lists_and_tables(examples):
    doc = get_source("text", path=str(examples / "session_notes.md")).read()
    out = render_markdown(doc)
    assert "# Saturday Skills Session" in out
    assert "1. Warm-up: 5 min row" in out
    assert "| Station | Focus |" in out


def test_render_notion_blocks(library):
    blocks = render_notion_blocks(_enriched(library))
    types = [b["type"] for b in blocks]
    assert "heading_2" in types and "heading_3" in types and "bulleted_list_item" in types
    main = next(b for b in blocks if b["type"] == "paragraph" and
                "".join(r["text"]["content"] for r in b["paragraph"]["rich_text"]).startswith("Back Squat 5x5"))
    linked = [r for r in main["paragraph"]["rich_text"] if r["text"].get("link")]
    assert linked[0]["text"]["link"]["url"] == "https://example.com/push-up"
    guide_links = [r for b in blocks if b["type"] == "bulleted_list_item"
                   for r in b["bulleted_list_item"]["rich_text"] if r["text"].get("link")]
    assert {r["text"]["link"]["url"] for r in guide_links} >= {"https://example.com/back-squat", "https://example.com/push-up"}
    json.dumps(blocks)


def test_notion_table_block(examples):
    doc = get_source("docx", path=str(examples / "session_plan.docx"), tables="table").read()
    blocks = render_notion_blocks(doc)
    table = next(b for b in blocks if b["type"] == "table")
    assert table["table"]["table_width"] == 2
    assert len(table["table"]["children"]) == 3
