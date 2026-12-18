"""Anthropic tool-use agent for PitCraft.

Turns plain-English user requests (plus current mine state and clicked map
points) into tool calls against ``mine.tools``. Uses the Anthropic Python SDK
Messages API with ``TOOL_SPECS`` and ``TOOLS`` from ``mine.tools``.
"""
from __future__ import annotations

import json
import logging
import os
from pathlib import Path

import anthropic

from . import tools
from .world import World

logger = logging.getLogger(__name__)

PROMPT_PATH = Path(__file__).resolve().parent / "agent_prompt.md"
DEFAULT_MODEL = "claude-sonnet-5-5"
DEFAULT_MAX_TURNS = 8
DEFAULT_MAX_TOKENS = 1024
MAX_HISTORY_MESSAGES = 10


def load_system_prompt(world: World) -> str:
    """Load the base system prompt from mine/agent_prompt.md and append map bounds."""
    base = PROMPT_PATH.read_text(encoding="utf-8").strip()
    with world.lock:
        t = world.sim.terrain
        map_w, map_l = t.nx * t.cell, t.ny * t.cell
    return f"{base}\n\nMap size: {map_w:g} x {map_l:g} m (x: 0..{map_w:g}, y: 0..{map_l:g})."


def _format_clicks(clicks: list[list[float]]) -> str:
    if not clicks:
        return "Clicked points: none"
    parts = [f"P{i} ({x:g}, {y:g})" for i, (x, y) in enumerate(clicks, start=1)]
    return "Clicked points: " + ", ".join(parts)


def _format_user_message(world: World, user_text: str) -> str:
    """Attach the live mine summary and clicked points to the user request."""
    mine_summary = tools.describe_mine(world)["message"]
    with world.lock:
        clicks = [list(p) for p in world.clicks]
    clicks_line = _format_clicks(clicks)
    return (
        f"Current mine state:\n{mine_summary}\n"
        f"{clicks_line}\n\n"
        f"User request:\n{user_text}"
    )


def _get(obj, key: str, default=None):
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _serialize_block(block) -> dict:
    btype = _get(block, "type")
    if btype == "text":
        return {"type": "text", "text": str(_get(block, "text", ""))}
    if btype == "tool_use":
        raw_input = _get(block, "input")
        return {
            "type": "tool_use",
            "id": str(_get(block, "id", "")),
            "name": str(_get(block, "name", "")),
            "input": dict(raw_input) if isinstance(raw_input, dict) else {},
        }
    if hasattr(block, "model_dump"):
        return block.model_dump(exclude_none=True)
    if isinstance(block, dict):
        return dict(block)
    return {"type": str(btype)}


def _extract_usage(response) -> tuple[int, int]:
    usage = _get(response, "usage")
    if usage is None:
        return 0, 0
    in_tok = int(_get(usage, "input_tokens", 0) or 0)
    out_tok = int(_get(usage, "output_tokens", 0) or 0)
    return in_tok, out_tok


def _execute_tool(world: World, name: str, raw_input) -> tuple[dict, bool]:
    """Execute one named tool from mine.tools, returning (result_dict, is_error)."""
    fn = tools.TOOLS.get(name)
    if fn is None:
        return {"ok": False, "message": f"Unknown tool: {name!r}."}, True

    if raw_input is None:
        kwargs: dict = {}
    elif isinstance(raw_input, dict):
        kwargs = raw_input
    else:
        return {"ok": False, "message": f"Tool {name!r} input must be an object."}, True

    try:
        result = fn(world, **kwargs)
    except TypeError as exc:
        return {"ok": False, "message": f"Invalid arguments for {name}: {exc}"}, True
    except Exception as exc:
        logger.exception("Tool %s raised an unexpected error", name)
        return {"ok": False, "message": f"Tool {name} failed: {exc}"}, True

    if not isinstance(result, dict):
        result = {"ok": True, "message": str(result)}
    is_error = not bool(result.get("ok", True))
    return result, is_error


def _zero_usage() -> dict[str, int]:
    return {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0}


def run_agent(world: World, user_text: str, client=None) -> dict:
    """Run one user request through the Anthropic tool-use loop.

    Parameters
    ----------
    world:
        The running ``World`` instance.
    user_text:
        Plain-English instruction from the user.
    client:
        Optional Anthropic client (or fake client in tests). When ``None``,
        constructs ``anthropic.Anthropic`` using ``ANTHROPIC_API_KEY`` from
        the environment.

    Returns
    -------
    dict
        ``{"reply": str, "tool_calls": list[dict], "usage": dict[str, int]}``.
    """
    text = (user_text or "").strip()
    if not text:
        return {
            "reply": "Please enter a request for the mine assistant.",
            "tool_calls": [],
            "usage": _zero_usage(),
        }

    if client is None:
        api_key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
        if not api_key:
            return {
                "reply": (
                    "ANTHROPIC_API_KEY is not set. Export your Anthropic API key in your "
                    "environment (e.g. `export ANTHROPIC_API_KEY=sk-ant-...`) and try again."
                ),
                "tool_calls": [],
                "usage": _zero_usage(),
            }
        client = anthropic.Anthropic(api_key=api_key)

    agent_cfg = world.cfg.get("agent", {})
    model = str(agent_cfg.get("model", DEFAULT_MODEL))
    max_turns = max(1, int(agent_cfg.get("max_turns", DEFAULT_MAX_TURNS)))
    max_tokens = int(agent_cfg.get("max_tokens", DEFAULT_MAX_TOKENS))

    system_prompt = load_system_prompt(world)
    with world.lock:
        raw_history = list(getattr(world, "agent_history", []))[-MAX_HISTORY_MESSAGES:]
    history = [dict(m) for m in raw_history]
    while history and history[0].get("role") != "user":
        history.pop(0)

    messages: list[dict] = history + [
        {"role": "user", "content": _format_user_message(world, text)}
    ]

    tool_calls: list[dict] = []
    total_input_tokens = 0
    total_output_tokens = 0
    turns_used = 0
    reply = ""

    for _ in range(max_turns):
        turns_used += 1
        try:
            response = client.messages.create(
                model=model,
                max_tokens=max_tokens,
                system=system_prompt,
                tools=tools.TOOL_SPECS,
                messages=messages,
            )
        except anthropic.APIError as exc:
            logger.warning("Anthropic API error on turn %d: %s", turns_used, exc)
            usage = {
                "input_tokens": total_input_tokens,
                "output_tokens": total_output_tokens,
                "total_tokens": total_input_tokens + total_output_tokens,
            }
            return {
                "reply": f"Anthropic API error: {exc}",
                "tool_calls": tool_calls,
                "usage": usage,
            }

        in_tok, out_tok = _extract_usage(response)
        total_input_tokens += in_tok
        total_output_tokens += out_tok

        content = list(_get(response, "content") or [])
        text_parts = [
            str(_get(b, "text", ""))
            for b in content
            if _get(b, "type") == "text" and _get(b, "text")
        ]
        tool_uses = [b for b in content if _get(b, "type") == "tool_use"]

        if not tool_uses:
            reply = "\n".join(text_parts).strip()
            if not reply and tool_calls:
                reply = str(tool_calls[-1]["result"].get("message", ""))
            break

        messages.append(
            {"role": "assistant", "content": [_serialize_block(b) for b in content]}
        )
        tool_results: list[dict] = []
        for block in tool_uses:
            tool_use_id = str(_get(block, "id", ""))
            name = str(_get(block, "name", ""))
            raw_input = _get(block, "input")
            result, is_error = _execute_tool(world, name, raw_input)
            tool_calls.append(
                {
                    "name": name,
                    "input": dict(raw_input) if isinstance(raw_input, dict) else {},
                    "result": result,
                }
            )
            tr: dict = {
                "type": "tool_result",
                "tool_use_id": tool_use_id,
                "content": json.dumps(result),
            }
            if is_error:
                tr["is_error"] = True
            tool_results.append(tr)
        messages.append({"role": "user", "content": tool_results})
    else:
        reply = (
            f"Stopped after reaching the maximum of {max_turns} tool-use turns "
            "without a final response."
        )

    usage = {
        "input_tokens": total_input_tokens,
        "output_tokens": total_output_tokens,
        "total_tokens": total_input_tokens + total_output_tokens,
    }
    logger.info(
        "Agent request completed: model=%s turns=%d tool_calls=%d "
        "input_tokens=%d output_tokens=%d total_tokens=%d",
        model,
        turns_used,
        len(tool_calls),
        usage["input_tokens"],
        usage["output_tokens"],
        usage["total_tokens"],
    )

    with world.lock:
        if not hasattr(world, "agent_history"):
            world.agent_history = []
        world.agent_history.append({"role": "user", "content": text})
        world.agent_history.append({"role": "assistant", "content": reply})
        if len(world.agent_history) > MAX_HISTORY_MESSAGES:
            world.agent_history = world.agent_history[-MAX_HISTORY_MESSAGES:]

    return {
        "reply": reply,
        "tool_calls": tool_calls,
        "usage": usage,
    }
