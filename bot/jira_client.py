"""Jira REST API v3 client (poll by accountId, read ticket/comments/attachments, label & comment)."""

from __future__ import annotations

import base64
import os
from dataclasses import dataclass, field
from typing import Any

import httpx

from bot.ocr import MAX_IMAGE_BYTES


@dataclass
class JiraAttachment:
    filename: str
    content_url: str
    size: int
    mime_type: str = ""


@dataclass
class JiraTicket:
    key: str
    summary: str
    description: str
    application: str
    comments: list[str] = field(default_factory=list)
    attachments: list[JiraAttachment] = field(default_factory=list)
    labels: list[str] = field(default_factory=list)


def _flatten_adf(node: Any) -> str:
    """Recursively extract plain text from Jira Atlassian Document Format (ADF) or string."""
    if node is None:
        return ""
    if isinstance(node, str):
        return node
    if isinstance(node, list):
        return "\n".join(filter(None, (_flatten_adf(item) for item in node)))
    if isinstance(node, dict):
        parts: list[str] = []
        if node.get("type") == "text" and "text" in node:
            parts.append(str(node["text"]))
        for child in node.get("content", []):
            txt = _flatten_adf(child)
            if txt:
                parts.append(txt)
        return " ".join(parts) if node.get("type") == "paragraph" else "\n".join(parts)
    return str(node)


def _to_adf_comment(text: str) -> dict[str, Any]:
    paragraphs = [line for line in text.split("\n") if line.strip() != ""]
    if not paragraphs:
        paragraphs = [text]
    return {
        "body": {
            "type": "doc",
            "version": 1,
            "content": [
                {
                    "type": "paragraph",
                    "content": [{"type": "text", "text": line}],
                }
                for line in paragraphs
            ],
        }
    }


class JiraClient:
    """Jira Cloud REST API v3 client."""

    def __init__(
        self,
        base_url: str | None = None,
        email: str | None = None,
        token: str | None = None,
        http_client: httpx.Client | None = None,
    ) -> None:
        self.base_url = (base_url or os.getenv("JIRA_BASE_URL", "")).rstrip("/")
        self.email = email or os.getenv("JIRA_EMAIL", "")
        self.token = token or os.getenv("JIRA_TOKEN", "")
        creds = base64.b64encode(f"{self.email}:{self.token}".encode()).decode("ascii")
        self.headers = {
            "Authorization": f"Basic {creds}",
            "Accept": "application/json",
            "Content-Type": "application/json",
        }
        self.http = http_client or httpx.Client(timeout=30.0)

    def myself(self) -> dict[str, Any]:
        resp = self.http.get(f"{self.base_url}/rest/api/3/myself", headers=self.headers)
        resp.raise_for_status()
        return resp.json()

    def build_poll_jql(self, bot_account_id: str) -> str:
        return (
            f'assignee = "{bot_account_id}" '
            'AND statusCategory = "To Do" '
            "AND labels not in (bot-processing, bot-done, bot-failed) "
            "ORDER BY created ASC"
        )

    def poll_next_ticket(self, bot_account_id: str) -> JiraTicket | None:
        jql = self.build_poll_jql(bot_account_id)
        resp = self.http.get(
            f"{self.base_url}/rest/api/3/search/jql",
            headers=self.headers,
            params={
                "jql": jql,
                "maxResults": 1,
                "fields": "summary,description,comment,attachment,components,labels",
            },
        )
        resp.raise_for_status()
        issues = resp.json().get("issues", [])
        if not issues:
            return None

        issue = issues[0]
        fields = issue.get("fields", {})
        components = fields.get("components") or []
        labels = list(fields.get("labels") or [])
        app_name = ""
        if components:
            app_name = str(components[0].get("name", ""))
        elif labels:
            for lbl in labels:
                if lbl.startswith("app:"):
                    app_name = lbl.split(":", 1)[1]
                    break

        comments_raw = (fields.get("comment") or {}).get("comments", [])
        comments = [_flatten_adf(c.get("body")) for c in comments_raw]

        attachments: list[JiraAttachment] = []
        for att in fields.get("attachment") or []:
            attachments.append(
                JiraAttachment(
                    filename=str(att.get("filename", "")),
                    content_url=str(att.get("content", "")),
                    size=int(att.get("size", 0)),
                    mime_type=str(att.get("mimeType", "")),
                )
            )

        return JiraTicket(
            key=str(issue["key"]),
            summary=str(fields.get("summary", "")),
            description=_flatten_adf(fields.get("description")),
            application=app_name,
            comments=comments,
            attachments=attachments,
            labels=labels,
        )

    def download_attachment(self, url: str) -> bytes:
        resp = self.http.get(url, headers={"Authorization": self.headers["Authorization"]}, timeout=30.0)
        resp.raise_for_status()
        if len(resp.content) > MAX_IMAGE_BYTES:
            raise ValueError("Attachment exceeds 20 MB limit")
        return resp.content

    def post_comment(self, jira_key: str, text: str) -> None:
        resp = self.http.post(
            f"{self.base_url}/rest/api/3/issue/{jira_key}/comment",
            headers=self.headers,
            json=_to_adf_comment(text),
        )
        resp.raise_for_status()

    def replace_label(self, jira_key: str, remove_label: str | None, add_label: str) -> None:
        update_ops: list[dict[str, str]] = [{"add": add_label}]
        if remove_label:
            update_ops.append({"remove": remove_label})
        resp = self.http.put(
            f"{self.base_url}/rest/api/3/issue/{jira_key}",
            headers=self.headers,
            json={"update": {"labels": update_ops}},
        )
        resp.raise_for_status()
