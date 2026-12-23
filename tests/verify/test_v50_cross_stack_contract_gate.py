"""Stage V50 — Permanent Cross-Stack UI <-> Backend Tool & Schema Contract Gate.

Guards permanently against silent frontend/backend drift:
1. Every `callTool('name', { ... })` and direct `/api/tool` call in `web/static/web/js/app.js`
   must reference a valid tool in `mine.tools.TOOLS` and pass only kwargs accepted by that
   tool's exact Python signature.
2. Every Anthropic tool specification in `mine.tools.TOOL_SPECS` must match `mine.tools.TOOLS`
   with zero unknown properties or unlisted required keys.
3. Every one-tap `fix_action` tool name in `mine/mentor.py` must exist in `mine.tools.TOOLS`.
"""
from __future__ import annotations

import inspect
import re
from pathlib import Path

from mine import tools


def test_v50_all_frontend_calltool_sites_match_backend_signatures():
    """Every callTool() and /api/tool call in app.js must match a real backend tool & accepted kwargs."""
    js = Path("web/static/web/js/app.js").read_text(encoding="utf-8")
    pat = re.compile(r"callTool\(\s*['\"]([^'\"]+)['\"]\s*(?:,\s*\{([^}]*)\})?", re.S)
    key_pat = re.compile(r"(?:^|,)\s*([A-Za-z_][A-Za-z0-9_]*)\s*:")
    checked = 0
    errors: list[str] = []

    for m in pat.finditer(js):
        name, body = m.group(1), m.group(2)
        line = js[:m.start()].count("\n") + 1
        checked += 1
        if name not in tools.TOOLS:
            errors.append(f"app.js:{line} unknown tool '{name}'")
            continue
        if body:
            sig = inspect.signature(tools.TOOLS[name])
            params = set(sig.parameters.keys()) - {"world"}
            has_var_kw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values())
            if not has_var_kw:
                depth = 0
                in_str = None
                cur: list[str] = []
                for ch in body:
                    if in_str:
                        if ch == in_str:
                            in_str = None
                        continue
                    if ch in ("'", '"', "`"):
                        in_str = ch
                        continue
                    if ch in "{[(":
                        depth += 1
                    elif ch in "}])":
                        depth = max(0, depth - 1)
                    elif depth == 0:
                        cur.append(ch)
                top = "".join(cur)
                for km in key_pat.finditer(top):
                    k = km.group(1)
                    if k not in params:
                        errors.append(f"app.js:{line} callTool('{name}') passes unknown kwarg '{k}' (valid: {sorted(params)})")

    direct_names = re.findall(r"/api/tool['\"],\s*\{\s*name:\s*['\"]([^'\"]+)['\"]", js)
    for n in direct_names:
        if n not in tools.TOOLS:
            errors.append(f"app.js direct /api/tool unknown tool '{n}'")

    assert checked >= 80, f"Expected >= 80 callTool() sites, found {checked}"
    assert errors == [], "\n".join(errors)


def test_v50_all_tool_specs_and_mentor_fix_actions_match_backend_tools():
    """All 80+ TOOL_SPECS schemas and all Mentor one-tap fix_action tools must match TOOLS exactly."""
    errors: list[str] = []
    for sc in tools.TOOL_SPECS:
        name = sc["name"]
        if name not in tools.TOOLS:
            errors.append(f"TOOL_SPECS entry '{name}' missing from tools.TOOLS")
            continue
        sig = inspect.signature(tools.TOOLS[name])
        params = set(sig.parameters.keys()) - {"world"}
        props = set((sc.get("input_schema", {}).get("properties") or {}).keys())
        extra = props - params
        if extra:
            errors.append(f"TOOL_SPECS '{name}' declares extra props not in signature: {sorted(extra)}")
        req = set(sc.get("input_schema", {}).get("required") or [])
        if req - props:
            errors.append(f"TOOL_SPECS '{name}' requires unlisted props: {sorted(req - props)}")

    mentor_py = Path("mine/mentor.py").read_text(encoding="utf-8")
    mentor_tools = re.findall(r'"tool":\s*"([^"]+)"', mentor_py)
    assert len(mentor_tools) >= 10
    for mt in mentor_tools:
        if mt not in tools.TOOLS:
            errors.append(f"mine/mentor.py references unknown fix_action tool '{mt}'")

    assert len(tools.TOOL_SPECS) >= 80
    assert errors == [], "\n".join(errors)
