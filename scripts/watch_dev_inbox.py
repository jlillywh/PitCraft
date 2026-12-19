#!/usr/bin/env python3
"""Wait for the next unread message in PitCraft's local developer inbox
(``saves/dev_inbox.jsonl``), print it, mark it read, and exit.

Designed to be run as a background task inside an Antigravity coding session
so messages relayed from PitCraft's embedded voice/chat agent wake the
developer agent immediately.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from mine import inbox  # noqa: E402


def main() -> int:
    while True:
        unread = inbox.list_messages(unread_only=True)
        if unread:
            last_id = max(int(m["id"]) for m in unread)
            inbox.mark_all_read(up_to_id=last_id)
            print(json.dumps(unread, indent=2, ensure_ascii=False))
            return 0
        time.sleep(0.5)


if __name__ == "__main__":
    raise SystemExit(main())
