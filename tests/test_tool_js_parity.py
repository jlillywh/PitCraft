"""Parity tests ensuring every JS /api/tool call exists in mine.tools.TOOLS and unknown tools fail clearly."""
import json
import re
from pathlib import Path

from django.test import Client

from mine import tools

APP_JS = Path(__file__).resolve().parent.parent / "web" / "static" / "web" / "js" / "app.js"


def test_every_js_call_tool_exists_in_python_registry():
    src = APP_JS.read_text(encoding="utf-8")
    # Match callTool('name', ...) and post('/api/tool', { name: 'name', ... })
    names = set(re.findall(r"callTool\(\s*['\"]([a-zA-Z0-9_]+)['\"]", src))
    names.update(re.findall(r"post\(\s*['\"]/api/tool['\"]\s*,\s*\{\s*name:\s*['\"]([a-zA-Z0-9_]+)['\"]", src))
    assert len(names) >= 15, f"Expected at least 15 JS tool calls, found {sorted(names)}"
    missing = sorted(n for n in names if n not in tools.TOOLS)
    assert not missing, f"JS calls unknown backend tool(s) not in mine.tools.TOOLS: {missing}"


def test_unknown_api_tool_returns_clear_restart_message():
    client = Client()
    resp = client.post(
        "/api/tool",
        data=json.dumps({"name": "nonexistent_future_tool", "args": {}}),
        content_type="application/json",
    )
    assert resp.status_code == 400
    body = resp.json()
    assert body["ok"] is False
    msg = body["error"].lower()
    assert "nonexistent_future_tool" in msg
    assert "older code" in msg or "restart" in msg
