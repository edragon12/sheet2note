
import json
import subprocess
import sys
from pathlib import Path

import pytest

from doc_to_notes import cli
from doc_to_notes.destinations import get_destination, list_destinations
from doc_to_notes.destinations import apple_notes as an
from doc_to_notes.destinations import notion as nt
from doc_to_notes.model import Document, paragraph
from doc_to_notes.pipeline import format_title, load_config, run

ROOT = Path(__file__).resolve().parents[1]


def test_registry_lists_destinations():
    assert {"apple_notes", "notion", "file"} <= set(list_destinations())


def test_file_destination_html_md_and_dry_run(tmp_path):
    doc = Document(blocks=[paragraph("hello")])
    out = tmp_path / "n.html"
    res = get_destination("file", path=str(out)).deliver(doc, "T")
    assert res.action == "written" and out.exists() and "hello" in out.read_text()
    md = tmp_path / "n.md"
    get_destination("file", path=str(md)).deliver(doc, "T")
    assert md.read_text().strip() == "hello"
    dry = tmp_path / "dry.md"
    res = get_destination("file", path=str(dry)).deliver(doc, "T", dry_run=True)
    assert res.action == "dry-run" and not dry.exists()
    res = get_destination("file", output_dir=str(tmp_path), format="markdown").deliver(doc, "My Note")
    assert Path(res.target).name == "My Note.md"


# ------------------------------------------------------------- Apple Notes (mocked osascript)

def test_apple_notes_dry_run_does_not_call_osascript(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("osascript should not run on dry-run")
    monkeypatch.setattr(an.subprocess, "run", boom)
    res = get_destination("apple_notes", folder="Training").deliver(Document(blocks=[paragraph("x")]), "Title", dry_run=True)
    assert res.action == "dry-run" and res.target == "Training/Title"


@pytest.mark.parametrize("reply", ["created", "updated"])
def test_apple_notes_delivery_passes_body_via_temp_file(monkeypatch, reply):
    calls = {}

    def fake_run(cmd, input=None, capture_output=None, text=None, timeout=None):
        calls["cmd"] = cmd
        calls["script"] = input
        calls["body"] = Path(cmd[6]).read_text(encoding="utf-8")
        return subprocess.CompletedProcess(cmd, 0, stdout=reply + "\n", stderr="")

    monkeypatch.setattr(an.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(an.shutil, "which", lambda x: "/usr/bin/osascript")
    monkeypatch.setattr(an.subprocess, "run", fake_run)
    doc = Document(blocks=[paragraph('Quote " and \\ backslash')])
    res = get_destination("apple_notes", folder="Training").deliver(doc, "Session 1.5.2027")
    assert res.action == reply
    cmd = calls["cmd"]
    assert cmd[:4] == ["osascript", "-l", "AppleScript", "-"]
    assert cmd[4] == "Session 1.5.2027" and cmd[5] == "Training" and cmd[7] == "write"
    assert "Quote &quot; and \\ backslash" in calls["body"]
    assert "Session 1.5.2027" not in calls["body"]  # title is the note name, not repeated in body
    assert not Path(cmd[6]).exists()  # temp file cleaned up
    assert "on run argv" in calls["script"]


def test_apple_notes_requires_macos(monkeypatch):
    monkeypatch.setattr(an.platform, "system", lambda: "Linux")
    with pytest.raises(an.DestinationError, match="macOS"):
        get_destination("apple_notes").deliver(Document(blocks=[paragraph("x")]), "T")


def test_apple_notes_reports_osascript_errors(monkeypatch):
    monkeypatch.setattr(an.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(an.shutil, "which", lambda x: "/usr/bin/osascript")
    monkeypatch.setattr(an.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a[0], 1, "", "boom"))
    with pytest.raises(an.DestinationError, match="boom"):
        get_destination("apple_notes").deliver(Document(blocks=[paragraph("x")]), "T")


# ------------------------------------------------------------- Notion (mocked HTTP)

class FakeNotion:
    def __init__(self):
        self.calls = []

    def __call__(self, req, timeout=None):
        body = json.loads(req.data.decode()) if req.data else None
        self.calls.append((req.get_method(), req.full_url, body, dict(req.header_items())))
        payload = json.dumps({"id": "page123", "url": "https://www.notion.so/page123"}).encode()

        class R:
            def read(self_inner):
                return payload
            def __enter__(self_inner):
                return self_inner
            def __exit__(self_inner, *a):
                return False
        return R()


def test_notion_dry_run_payload(monkeypatch):
    monkeypatch.delenv("NOTION_API_KEY", raising=False)
    doc = Document(blocks=[paragraph("Back Squat")])
    res = get_destination("notion", parent_page_id="PARENT").deliver(doc, "My Page", dry_run=True)
    p = res.detail["payload"]
    assert p["parent"] == {"page_id": "PARENT"}
    assert p["properties"]["title"][0]["text"]["content"] == "My Page"
    assert p["children"][0]["type"] == "paragraph"


def test_notion_create_page_with_links(monkeypatch, library):
    from doc_to_notes.enrich import LinkConfig, enrich
    from doc_to_notes.links import load_library

    monkeypatch.setenv("NOTION_API_KEY", "secret-test")
    fake = FakeNotion()
    monkeypatch.setattr(nt.urllib.request, "urlopen", fake)
    doc = enrich(Document(blocks=[paragraph("Push-ups 3x10")]), load_library(library), LinkConfig()).document
    res = get_destination("notion", database_id="DB", title_property="Title").deliver(doc, "Page")
    assert res.action == "created" and res.detail["page_id"] == "page123"
    method, url, body, headers = fake.calls[0]
    assert method == "POST" and url.endswith("/v1/pages")
    assert headers["Authorization"] == "Bearer secret-test"
    assert body["parent"] == {"database_id": "DB"}
    assert "Title" in body["properties"]
    links = [r for b in body["children"] if b["type"] == "bulleted_list_item"
             for r in b["bulleted_list_item"]["rich_text"] if r["text"].get("link")]
    assert links


def test_notion_requires_api_key(monkeypatch):
    monkeypatch.delenv("NOTION_API_KEY", raising=False)
    with pytest.raises(nt.DestinationError, match="NOTION_API_KEY"):
        get_destination("notion", parent_page_id="P").deliver(Document(blocks=[]), "T")


def test_notion_chunks_more_than_100_blocks(monkeypatch):
    monkeypatch.setenv("NOTION_API_KEY", "k")
    fake = FakeNotion()
    monkeypatch.setattr(nt.urllib.request, "urlopen", fake)
    doc = Document(blocks=[paragraph(f"line {i}") for i in range(230)])
    get_destination("notion", parent_page_id="P").deliver(doc, "T")
    assert [c[0] for c in fake.calls] == ["POST", "PATCH", "PATCH"]
    assert len(fake.calls[0][2]["children"]) == 100


# ------------------------------------------------------------- pipeline / CLI

def test_title_template_uses_date_from_content():
    doc = Document(blocks=[paragraph("2027-01-05"), paragraph("x")])
    assert format_title("Session {date}", doc) == "Session 1.5.2027"
    assert format_title("Session {iso_date}", doc) == "Session 2027-01-05"
    assert format_title("{date:%d %b %Y}", doc) == "05 Jan 2027"


def test_pipeline_example_config(examples, tmp_path):
    cfg = load_config(examples / "config.example.json")
    res = run(cfg, dry_run=True)
    assert res.title == "Training Session 1.5.2027"
    assert res.matched == ["Back Squat", "Push-up", "Run", "Plank"]
    assert res.delivery.action == "dry-run"
    assert not (examples / "build" / "training_session.html").exists()
    out = tmp_path / "o.html"
    res = run(cfg, overrides={"output": str(out)})
    assert out.exists() and res.delivery.action == "written"


def test_cli_help_and_list(capsys):
    with pytest.raises(SystemExit) as e:
        cli.main(["--help"])
    assert e.value.code == 0
    assert "sync" in capsys.readouterr().out
    assert cli.main(["list-adapters"]) == 0
    out = capsys.readouterr().out
    for name in ["csv", "xlsx", "google_sheets", "docx", "text", "apple_notes", "notion", "file"]:
        assert name in out


def test_cli_dry_run_json(examples, capsys):
    rc = cli.main(["sync", "-c", str(examples / "config.example.json"), "--dry-run", "--json"])
    assert rc == 0
    data = json.loads(capsys.readouterr().out)
    assert data["dry_run"] is True
    assert data["delivery"]["action"] == "dry-run"
    assert data["title"] == "Training Session 1.5.2027"


def test_cli_writes_file_and_reports_errors(examples, tmp_path, capsys):
    out = tmp_path / "notes.md"
    rc = cli.main(["sync", "--source", "docx", "-i", str(examples / "session_plan.docx"),
                   "--links", str(examples / "links.example.json"), "-o", str(out), "--title", "Plan"])
    assert rc == 0 and out.exists()
    assert "## Reference Guide" in out.read_text()
    rc = cli.main(["sync", "--source", "csv", "-i", str(tmp_path / "missing.csv")])
    assert rc == 1
    assert "error:" in capsys.readouterr().err


def test_cli_entry_point_installed():
    exe = Path(sys.executable).parent / "doc-to-notes"
    if not exe.exists():
        pytest.skip("console script not installed")
    proc = subprocess.run([str(exe), "--help"], capture_output=True, text=True)
    assert proc.returncode == 0 and "list-adapters" in proc.stdout
