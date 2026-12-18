
"""Apple Notes destination (macOS) via osascript.

Creates a note with the given title in a folder, or updates the existing note with
that exact title. The HTML body is passed through a temp file, so no escaping of
note content into AppleScript source is needed; the title and folder are passed as
osascript arguments.
"""
from __future__ import annotations

import os
import platform
import shutil
import subprocess
import tempfile
from typing import Any

from ..model import Document
from ..render import Style, render_html
from .base import BaseDestination, DeliveryResult, DestinationError, register_destination

APPLESCRIPT = '''on run argv
    set noteTitle to item 1 of argv
    set folderName to item 2 of argv
    set bodyPath to item 3 of argv
    set mode to item 4 of argv
    set noteBody to read (POSIX file bodyPath) as «class utf8»
    tell application "Notes"
        set targetFolder to missing value
        if folderName is not "" then
            if not (exists folder folderName) then
                if mode is "check" then return "missing-folder"
                make new folder with properties {name:folderName}
            end if
            set targetFolder to folder folderName
            set matches to (every note of targetFolder whose name is noteTitle)
        else
            set matches to (every note whose name is noteTitle)
        end if
        if mode is "check" then
            if (count of matches) is 0 then return "would-create"
            return "would-update"
        end if
        if (count of matches) is 0 then
            if targetFolder is missing value then
                make new note with properties {name:noteTitle, body:noteBody}
            else
                make new note at targetFolder with properties {name:noteTitle, body:noteBody}
            end if
            return "created"
        else
            set body of item 1 of matches to noteBody
            return "updated"
        end if
    end tell
end run
'''


@register_destination("apple_notes")
class AppleNotesDestination(BaseDestination):
    """Options:
    folder: Apple Notes folder name (default: default folder). Created if missing.
    account: reserved; folder lookup is by name.
    timeout: seconds for osascript (default 60).
    osascript: path to osascript binary (default "osascript").
    """

    description = "macOS Apple Notes via osascript (create or update a note by title)"
    format = "html"

    def __init__(self, folder: str | None = None, timeout: float = 60, osascript: str = "osascript",
                 **extra: Any) -> None:
        super().__init__(**extra)
        self.folder = folder or ""
        self.timeout = timeout
        self.osascript = osascript

    def _run(self, title: str, body_path: str, mode: str) -> str:
        proc = subprocess.run(
            [self.osascript, "-l", "AppleScript", "-", title, self.folder, body_path, mode],
            input=APPLESCRIPT, capture_output=True, text=True, timeout=self.timeout,
        )
        if proc.returncode != 0:
            raise DestinationError(f"osascript failed ({proc.returncode}): {proc.stderr.strip()}")
        return proc.stdout.strip()

    def deliver(self, doc: Document, title: str, *, dry_run: bool = False, style: Any = None) -> DeliveryResult:
        style = style or Style()
        # Apple Notes shows the note name as the title, so never repeat it in the body by default.
        body = render_html(Document(blocks=doc.blocks, title=title), Style(
            font_family=style.font_family, font_size=style.font_size,
            title_in_body=style.title_in_body, page_title=False))
        target = f"{self.folder + '/' if self.folder else ''}{title}"
        if dry_run:
            return DeliveryResult("apple_notes", "dry-run", target, {"format": "html", "preview": body})
        if platform.system() != "Darwin" or not shutil.which(self.osascript):
            raise DestinationError("apple_notes requires macOS with osascript; use --dry-run or the file destination")
        fd, path = tempfile.mkstemp(prefix="doc-to-notes-", suffix=".html")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(body)
            action = self._run(title, path, "write")
        finally:
            try:
                os.unlink(path)
            except OSError:
                pass
        return DeliveryResult("apple_notes", action, target, {"format": "html"})
