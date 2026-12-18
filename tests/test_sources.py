
import io
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from doc_to_notes.sources import SourceError, get_source, list_sources, parse_a1
from doc_to_notes.sources.google_sheets import export_csv_url


def texts(doc):
    return [b.text for b in doc.blocks]


def test_registry_lists_builtin_sources():
    assert {"csv", "xlsx", "google_sheets", "docx", "text"} <= set(list_sources())
    with pytest.raises(SourceError):
        get_source("nope")


@pytest.mark.parametrize("ref,expected", [
    ("E1:E13", (5, 1, 5, 13, None)),
    ("A1:C4", (1, 1, 3, 4, None)),
    ("C4:A1", (1, 1, 3, 4, None)),
    ("E1", (5, 1, 5, 1, None)),
    ("E:E", (5, None, 5, None, None)),
    ("2:3", (None, 2, None, 3, None)),
    ("AA2:AB3", (27, 2, 28, 3, None)),
    ("'My Tab'!B1:B2", (2, 1, 2, 2, "My Tab")),
    ("Plan!E1:E13", (5, 1, 5, 13, "Plan")),
])
def test_parse_a1(ref, expected):
    r = parse_a1(ref)
    assert (r.min_col, r.min_row, r.max_col, r.max_row, r.sheet) == expected


@pytest.mark.parametrize("bad", ["E", "1", "E1:", "??", "A1:B2:C3"])
def test_parse_a1_invalid(bad):
    with pytest.raises(SourceError):
        parse_a1(bad)


# ---------------------------------------------------------------- csv

def test_csv_whole_and_range(examples):
    doc = get_source("csv", path=str(examples / "training_plan.csv")).read()
    assert "Section" in texts(doc)
    doc = get_source("csv", path=str(examples / "training_plan.csv"), range="B2:B6").read()
    t = texts(doc)
    assert t[0] == "2027-01-05"
    assert len(t) == 5
    assert "Back Squat 5 x 5 @ moderate\nPush-ups 3 x 12\n400m run x 3\nPlank hold 3 x 45s" in t
    assert "Section" not in t


def test_csv_sections_layout(examples):
    doc = get_source("csv", path=str(examples / "training_plan.csv"), range="A2:B6", layout="sections").read()
    heads = [b.text for b in doc.blocks if b.kind == "heading"]
    assert heads == ["Date", "Briefing", "Warm-up", "Main Session", "Cool Down"]
    main = next(b for b in doc.blocks if b.text.startswith("Back Squat"))
    assert main.meta["section"] == "Main Session"


def test_csv_rows_mode_and_column_range(tmp_path):
    p = tmp_path / "x.csv"
    p.write_text("a,b,c\n1,2,3\n4,5,6\n")
    doc = get_source("csv", path=str(p), mode="rows").read()
    assert texts(doc) == ["a | b | c", "1 | 2 | 3", "4 | 5 | 6"]
    doc = get_source("csv", path=str(p), range="B:C").read()
    assert texts(doc) == ["b", "c", "2", "3", "5", "6"]
    doc = get_source("csv", path=str(p), range="2:3", mode="rows", separator=" / ").read()
    assert texts(doc) == ["1 / 2 / 3", "4 / 5 / 6"]


def test_csv_semicolon_and_missing(tmp_path):
    p = tmp_path / "s.csv"
    p.write_text("a;b\n1;2\n")
    assert texts(get_source("csv", path=str(p)).read()) == ["a", "b", "1", "2"]
    with pytest.raises(SourceError):
        get_source("csv", path=str(tmp_path / "missing.csv")).read()


class _Handler(BaseHTTPRequestHandler):
    body = b""
    seen_auth = []

    def do_GET(self):
        type(self).seen_auth.append(self.headers.get("Authorization"))
        self.send_response(200)
        self.send_header("Content-Type", "text/csv")
        self.end_headers()
        self.wfile.write(type(self).body)

    def log_message(self, *a):
        pass


@pytest.fixture
def http_server():
    srv = HTTPServer(("127.0.0.1", 0), _Handler)
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    yield f"http://127.0.0.1:{srv.server_port}"
    srv.shutdown()


def test_csv_from_url(http_server):
    _Handler.body = b"Section,Content\nMain,Back Squat 5x5\nMain,Plank\n"
    doc = get_source("csv", url=http_server + "/sheet.csv", range="A2:B3", layout="sections").read()
    assert [b.text for b in doc.blocks if b.kind == "heading"] == ["Main"]
    assert "Plank" in texts(doc)


# ---------------------------------------------------------------- xlsx

def test_xlsx_sheet_and_range(examples):
    path = str(examples / "training_plan.xlsx")
    doc = get_source("xlsx", path=path, sheet="Plan", range="B2:B6").read()
    t = texts(doc)
    assert t[0] == "2027-01-05"  # datetime cell rendered as ISO date
    assert len(t) == 5
    doc = get_source("xlsx", path=path, range="'Plan'!A2:B6", layout="sections").read()
    assert [b.text for b in doc.blocks if b.kind == "heading"] == ["Date", "Briefing", "Warm-up", "Main Session", "Cool Down"]
    assert doc.metadata["sheet"] == "Plan"
    lib = get_source("xlsx", path=path, sheet="library").read()  # case-insensitive
    assert "Movement" in texts(lib)
    with pytest.raises(SourceError):
        get_source("xlsx", path=path, sheet="Nope").read()


def test_xlsx_whole_sheet(examples):
    doc = get_source("xlsx", path=str(examples / "training_plan.xlsx")).read()
    assert texts(doc)[0] == "Section"


# ---------------------------------------------------------------- google sheets

def test_google_export_url_building():
    url = export_csv_url("https://docs.google.com/spreadsheets/d/EXAMPLE_SHEET_ID/edit#gid=42")
    assert url == "https://docs.google.com/spreadsheets/d/EXAMPLE_SHEET_ID/export?format=csv&gid=42"
    url = export_csv_url("EXAMPLE_SHEET_ID", sheet="My Tab")
    assert url.endswith("format=csv&sheet=My+Tab")


def test_google_sheets_csv_export_with_token(http_server, monkeypatch):
    _Handler.body = b"Section,Content\nDate,2027-01-05\nMain,Back Squat\nMain,Run 400m\n"
    _Handler.seen_auth.clear()
    monkeypatch.setenv("TEST_GS_TOKEN", "tok123")
    doc = get_source("google_sheets", url=http_server + "/export?format=csv", token_env="TEST_GS_TOKEN",
                     range="A2:B4", layout="sections").read()
    assert _Handler.seen_auth[-1] == "Bearer tok123"
    assert [b.text for b in doc.blocks if b.kind == "heading"] == ["Date", "Main"]
    assert "Run 400m" in texts(doc)


def test_google_sheets_html_response_is_an_error(http_server):
    _Handler.body = b"<!DOCTYPE html><html>sign in</html>"
    with pytest.raises(SourceError, match="HTML"):
        get_source("google_sheets", url=http_server + "/export").read()


def test_google_sheets_local_json_exports(examples, tmp_path):
    doc = get_source("google_sheets", json_path=str(examples / "google_sheets_export.example.json"),
                     sheet="Plan", range="A2:B3", layout="sections").read()
    assert texts(doc) == ["Date", "2027-01-05", "Main Session", "Back Squat 5 x 5\nPush-ups 3 x 12"]

    p = tmp_path / "values.json"
    p.write_text(json.dumps({"values": [["h1", "h2"], ["a", "b"], ["c", "d"]]}))
    assert texts(get_source("google_sheets", path=str(p), range="B2:B3").read()) == ["b", "d"]

    p2 = tmp_path / "full.json"
    p2.write_text(json.dumps({"sheets": [
        {"properties": {"title": "One"}, "data": [{"rowData": [{"values": [{"formattedValue": "x"}]}]}]},
        {"properties": {"title": "Two"}, "data": [{"rowData": [
            {"values": [{"formattedValue": "Label"}, {"formattedValue": "Body"}]}]}]},
    ]}))
    doc = get_source("google_sheets", json_path=str(p2), sheet="Two").read()
    assert texts(doc) == ["Label", "Body"]
    with pytest.raises(SourceError):
        get_source("google_sheets", json_path=str(p2), sheet="Three").read()


# ---------------------------------------------------------------- docx

def test_docx_paragraphs_headings_lists_tables(examples):
    doc = get_source("docx", path=str(examples / "session_plan.docx")).read()
    kinds = [(b.kind, b.text) for b in doc.blocks]
    assert ("heading", "Saturday Skills Session") in kinds
    assert ("heading", "Goals") in kinds
    assert ("numbered", "Back squat 4 x 6") in kinds
    assert ("paragraph", "A | Push-ups") in kinds
    ref = next(b for b in doc.blocks if b.text.startswith("Reference"))
    assert any(i.bold and i.text == "training guide" for i in ref.inlines)

    doc = get_source("docx", path=str(examples / "session_plan.docx"), tables="table").read()
    table = next(b for b in doc.blocks if b.kind == "table")
    assert len(table.rows) == 3 and table.rows[1][1][0].text == "Push-ups"


# ---------------------------------------------------------------- text / markdown

def test_markdown_source(examples):
    doc = get_source("text", path=str(examples / "session_notes.md")).read()
    kinds = [(b.kind, b.text) for b in doc.blocks]
    assert ("heading", "Saturday Skills Session") in kinds
    assert ("bullet", "Practise the back squat setup") in kinds
    assert ("numbered", "Back squat 4 x 6") in kinds
    table = next(b for b in doc.blocks if b.kind == "table")
    assert table.rows[0][0][0].text == "Station" and len(table.rows) == 3
    goal = next(b for b in doc.blocks if b.text == "Review warm-up ideas")
    assert goal.inlines[-1].link == "https://example.com/guides/warmup"


def test_plain_text_source(tmp_path):
    p = tmp_path / "n.txt"
    p.write_text("First para\nsecond line\n\nSecond para\n")
    doc = get_source("text", path=str(p)).read()
    assert texts(doc) == ["First para\nsecond line", "Second para"]
    assert all(b.kind == "paragraph" for b in doc.blocks)
