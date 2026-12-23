"""Local developer inbox for relaying messages from PitCraft's embedded agent
to the developer's coding agent session.

Messages are appended as newline-delimited JSON records to ``saves/dev_inbox.jsonl``
(gitignored, local-only) with live mine context and clicked map coordinates.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

INBOX_PATH = Path(__file__).resolve().parent.parent / "saves" / "dev_inbox.jsonl"

VALID_CATEGORIES = ("feature_request", "bug_report", "question", "note")


def append_message(
    message: str,
    *,
    category: str = "note",
    sender: str = "embedded_agent",
    clicks: list[list[float]] | None = None,
    mine_summary: str = "",
    inbox_path: Path | None = None,
) -> dict:
    """Append a structured message for the developer agent and return the stored record."""
    text = (message or "").strip()
    if not text:
        raise ValueError("Message cannot be empty.")
    cat = str(category or "note").strip().lower()
    if cat not in VALID_CATEGORIES:
        cat = "note"

    path = INBOX_PATH if inbox_path is None else inbox_path
    path.parent.mkdir(parents=True, exist_ok=True)
    existing = list_messages(inbox_path=path)
    next_id = max((int(it.get("id", 0)) for it in existing), default=0) + 1
    record = {
        "id": next_id,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "category": cat,
        "sender": sender,
        "message": text,
        "clicks": [list(p) for p in (clicks or [])],
        "mine_summary": mine_summary,
        "read": False,
    }
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")
    return record


def list_messages(*, unread_only: bool = False, inbox_path: Path | None = None) -> list[dict]:
    """Return stored inbox messages in chronological order."""
    path = INBOX_PATH if inbox_path is None else inbox_path
    if not path.is_file():
        return []
    out: list[dict] = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line:
            continue
        try:
            item = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(item, dict):
            continue
        if unread_only and item.get("read"):
            continue
        out.append(item)
    return out


def mark_all_read(*, up_to_id: int | None = None, inbox_path: Path | None = None) -> int:
    """Mark stored inbox messages as read (optionally up to ``up_to_id``). Returns count updated."""
    path = INBOX_PATH if inbox_path is None else inbox_path
    items = list_messages(inbox_path=path)
    if not items:
        return 0
    changed = 0
    for item in items:
        if not item.get("read") and (up_to_id is None or int(item.get("id", 0)) <= up_to_id):
            item["read"] = True
            changed += 1
    if changed:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            "".join(json.dumps(it, ensure_ascii=False) + "\n" for it in items),
            encoding="utf-8",
        )
    return changed
