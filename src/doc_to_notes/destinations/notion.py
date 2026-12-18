
"""Notion destination using the Notion REST API (urllib, no extra dependencies)."""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from typing import Any

from ..model import Document
from ..render import Style, render_notion_blocks
from .base import BaseDestination, DeliveryResult, DestinationError, register_destination

API = "https://api.notion.com/v1"
MAX_CHILDREN = 100


@register_destination("notion")
class NotionDestination(BaseDestination):
    """Options:
    parent_page_id: create the page under this page.
    database_id: or create the page in this database.
    title_property: title property name for databases (default "Name"; "title" type property is auto-detected if omitted and lookup succeeds).
    api_key_env: env var holding the integration token (default NOTION_API_KEY).
    notion_version: API version header (default 2022-06-28).
    update_existing: if true, find a child page / database row with the same title and replace its content.
    """

    description = "Notion page via REST API (NOTION_API_KEY), parent page or database"
    format = "notion"

    def __init__(self, parent_page_id: str | None = None, database_id: str | None = None,
                 title_property: str | None = None, api_key_env: str = "NOTION_API_KEY",
                 notion_version: str = "2022-06-28", update_existing: bool = False,
                 timeout: float = 30, **extra: Any) -> None:
        super().__init__(**extra)
        self.parent_page_id = parent_page_id
        self.database_id = database_id
        self.title_property = title_property
        self.api_key_env = api_key_env
        self.notion_version = notion_version
        self.update_existing = update_existing
        self.timeout = timeout

    # -- HTTP -------------------------------------------------------------
    def _request(self, method: str, path: str, payload: dict | None = None) -> dict:
        key = os.environ.get(self.api_key_env)
        if not key:
            raise DestinationError(f"environment variable {self.api_key_env} is not set")
        data = json.dumps(payload).encode() if payload is not None else None
        req = urllib.request.Request(API + path, data=data, method=method, headers={
            "Authorization": f"Bearer {key}",
            "Notion-Version": self.notion_version,
            "Content-Type": "application/json",
        })
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return json.loads(resp.read().decode() or "{}")
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode(errors="replace")[:500]
            raise DestinationError(f"Notion API {method} {path} failed: HTTP {exc.code}: {detail}") from exc
        except urllib.error.URLError as exc:
            raise DestinationError(f"Notion API {method} {path} failed: {exc.reason}") from exc

    def _title_prop(self) -> str:
        if self.title_property:
            return self.title_property
        try:
            db = self._request("GET", f"/databases/{self.database_id}")
            for name, prop in (db.get("properties") or {}).items():
                if prop.get("type") == "title":
                    return name
        except DestinationError:
            pass
        return "Name"

    def build_payload(self, doc: Document, title: str, style: Style | None = None) -> dict[str, Any]:
        blocks = render_notion_blocks(doc, style)
        if self.database_id:
            parent = {"database_id": self.database_id}
            props = {(self.title_property or "Name"): {"title": [{"type": "text", "text": {"content": title}}]}}
        elif self.parent_page_id:
            parent = {"page_id": self.parent_page_id}
            props = {"title": [{"type": "text", "text": {"content": title}}]}
        else:
            raise DestinationError("notion destination needs 'parent_page_id' or 'database_id'")
        return {"parent": parent, "properties": props, "children": blocks[:MAX_CHILDREN]}

    def _find_existing(self, title: str) -> str | None:
        if self.database_id:
            res = self._request("POST", f"/databases/{self.database_id}/query", {
                "filter": {"property": self._title_prop(), "title": {"equals": title}}, "page_size": 1})
            results = res.get("results") or []
            return results[0]["id"] if results else None
        cursor = None
        while True:
            q = f"/blocks/{self.parent_page_id}/children?page_size=100" + (f"&start_cursor={cursor}" if cursor else "")
            res = self._request("GET", q)
            for b in res.get("results") or []:
                if b.get("type") == "child_page" and b.get("child_page", {}).get("title") == title:
                    return b["id"]
            if not res.get("has_more"):
                return None
            cursor = res.get("next_cursor")

    def _replace_children(self, page_id: str, blocks: list[dict]) -> None:
        existing = self._request("GET", f"/blocks/{page_id}/children?page_size=100")
        ids = [b["id"] for b in existing.get("results") or []]
        while existing.get("has_more"):
            existing = self._request("GET", f"/blocks/{page_id}/children?page_size=100")
            new = [b["id"] for b in existing.get("results") or [] if b["id"] not in ids]
            if not new:
                break
            ids += new
        for bid in ids:
            self._request("DELETE", f"/blocks/{bid}")
        for k in range(0, len(blocks), MAX_CHILDREN):
            self._request("PATCH", f"/blocks/{page_id}/children", {"children": blocks[k:k + MAX_CHILDREN]})

    def deliver(self, doc: Document, title: str, *, dry_run: bool = False, style: Any = None) -> DeliveryResult:
        payload = self.build_payload(doc, title, style)
        all_blocks = render_notion_blocks(doc, style)
        target = f"database:{self.database_id}" if self.database_id else f"page:{self.parent_page_id}"
        if dry_run:
            return DeliveryResult("notion", "dry-run", target, {
                "format": "notion", "payload": payload, "remaining_blocks": all_blocks[MAX_CHILDREN:]})
        action = "created"
        page_id = self._find_existing(title) if self.update_existing else None
        if page_id:
            self._replace_children(page_id, all_blocks)
            action = "updated"
            url = None
        else:
            res = self._request("POST", "/pages", payload)
            page_id = res.get("id")
            url = res.get("url")
            for k in range(MAX_CHILDREN, len(all_blocks), MAX_CHILDREN):
                self._request("PATCH", f"/blocks/{page_id}/children", {"children": all_blocks[k:k + MAX_CHILDREN]})
        return DeliveryResult("notion", action, target, {"page_id": page_id, "url": url, "blocks": len(all_blocks)})
