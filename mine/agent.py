"""Tool-use agent for PitCraft (Antigravity CLI, Gemini API, or Anthropic API).

Turns plain-English user requests (plus current mine state and clicked map
points) into tool calls against ``mine.tools``. Provider-specific details live
behind thin adapters (``AntigravityCLIAdapter``, ``GeminiAdapter``, and
``AnthropicAdapter``) so the tool-use loop, ``max_turns``, tool execution,
history, and error handling are shared.
"""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

import anthropic
from google import genai
from google.genai import errors as genai_errors
from google.genai import types as genai_types

from . import tools
from .world import World

logger = logging.getLogger(__name__)

PROMPT_PATH = Path(__file__).resolve().parent / "agent_prompt.md"
DEFAULT_PROVIDER = "antigravity"
DEFAULT_MODEL = "claude-sonnet-5-5"
DEFAULT_GEMINI_MODEL = "gemini-3.8-flash"
DEFAULT_AGY_BIN = "agy"
DEFAULT_AGY_EFFORT = "low"
DEFAULT_AGY_TIMEOUT_S = 60
DEFAULT_MAX_TURNS = 8
DEFAULT_MAX_TOKENS = 1024
MAX_HISTORY_MESSAGES = 10

_GEMINI_UNSUPPORTED_SCHEMA_KEYS = frozenset(
    {
        "additionalProperties",
        "additional_properties",
        "$schema",
        "$id",
    }
)


class _ProviderAPIError(Exception):
    """Unified wrapper for provider API errors inside the shared agent loop."""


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


def _extract_anthropic_usage(response) -> tuple[int, int]:
    usage = _get(response, "usage")
    if usage is None:
        return 0, 0
    in_tok = int(_get(usage, "input_tokens", 0) or 0)
    out_tok = int(_get(usage, "output_tokens", 0) or 0)
    return in_tok, out_tok


def _extract_gemini_usage(response) -> tuple[int, int]:
    usage = _get(response, "usage_metadata")
    if usage is None:
        return 0, 0
    in_tok = int(_get(usage, "prompt_token_count", 0) or 0)
    out_tok = int(_get(usage, "candidates_token_count", 0) or 0)
    return in_tok, out_tok


def _clean_gemini_schema(node):
    """Recursively drop JSON-Schema keys rejected by Gemini's FunctionDeclaration."""
    if isinstance(node, list):
        return [_clean_gemini_schema(item) for item in node]
    if not isinstance(node, dict):
        return node
    cleaned = {}
    for key, value in node.items():
        if key in _GEMINI_UNSUPPORTED_SCHEMA_KEYS:
            continue
        cleaned[key] = _clean_gemini_schema(value)
    return cleaned


def tool_specs_to_gemini_declarations(
    tool_specs: list[dict],
) -> list[genai_types.FunctionDeclaration]:
    """Convert ``mine.tools.TOOL_SPECS`` into Gemini ``FunctionDeclaration`` objects."""
    declarations: list[genai_types.FunctionDeclaration] = []
    for spec in tool_specs:
        raw_schema = spec.get("input_schema")
        params = _clean_gemini_schema(raw_schema) if isinstance(raw_schema, dict) else None
        kwargs: dict = {
            "name": spec["name"],
            "description": spec.get("description", ""),
        }
        # Omit parameters for zero-argument tools; Gemini rejects OBJECT schemas with
        # an empty properties mapping.
        if params and (params.get("type") != "object" or params.get("properties")):
            kwargs["parameters"] = params
        declarations.append(genai_types.FunctionDeclaration(**kwargs))
    return declarations


class AnthropicAdapter:
    """Provider adapter for the Anthropic Messages API."""

    label = "Anthropic"

    def __init__(self, client, model: str, max_tokens: int):
        self.client = client
        self.model = model
        self.max_tokens = max_tokens
        self._last_assistant_content: list[dict] = []

    def init_messages(self, history: list[dict], user_message: str) -> list[dict]:
        return [dict(m) for m in history] + [{"role": "user", "content": user_message}]

    def send(
        self,
        system: str,
        messages: list,
        tool_specs: list[dict],
    ) -> tuple[str, list[dict], tuple[int, int]]:
        try:
            response = self.client.messages.create(
                model=self.model,
                max_tokens=self.max_tokens,
                system=system,
                tools=tool_specs,
                messages=messages,
            )
        except anthropic.APIError as exc:
            raise _ProviderAPIError(str(exc)) from exc

        usage = _extract_anthropic_usage(response)
        content = list(_get(response, "content") or [])
        text_parts = [
            str(_get(b, "text", ""))
            for b in content
            if _get(b, "type") == "text" and _get(b, "text")
        ]
        tool_uses: list[dict] = []
        for block in content:
            if _get(block, "type") == "tool_use":
                raw_input = _get(block, "input")
                tool_uses.append(
                    {
                        "id": str(_get(block, "id", "")),
                        "name": str(_get(block, "name", "")),
                        "input": dict(raw_input) if isinstance(raw_input, dict) else raw_input,
                    }
                )
        self._last_assistant_content = [_serialize_block(b) for b in content]
        return "\n".join(text_parts).strip(), tool_uses, usage

    def append_tool_results(self, messages: list, results: list[dict]) -> None:
        messages.append({"role": "assistant", "content": self._last_assistant_content})
        tool_results: list[dict] = []
        for item in results:
            tr: dict = {
                "type": "tool_result",
                "tool_use_id": item["id"],
                "content": json.dumps(item["result"]),
            }
            if item["is_error"]:
                tr["is_error"] = True
            tool_results.append(tr)
        messages.append({"role": "user", "content": tool_results})


class GeminiAdapter:
    """Provider adapter for the Google Gen AI SDK (``google-genai``)."""

    label = "Gemini"

    def __init__(self, client, model: str, max_tokens: int):
        self.client = client
        self.model = model
        self.max_tokens = max_tokens
        self._last_model_content = None

    def init_messages(self, history: list[dict], user_message: str) -> list[genai_types.Content]:
        contents: list[genai_types.Content] = []
        for msg in history:
            role = "model" if msg.get("role") == "assistant" else "user"
            contents.append(
                genai_types.Content(
                    role=role,
                    parts=[genai_types.Part.from_text(text=str(msg.get("content", "")))],
                )
            )
        contents.append(
            genai_types.Content(
                role="user",
                parts=[genai_types.Part.from_text(text=user_message)],
            )
        )
        return contents

    def send(
        self,
        system: str,
        messages: list,
        tool_specs: list[dict],
    ) -> tuple[str, list[dict], tuple[int, int]]:
        declarations = tool_specs_to_gemini_declarations(tool_specs)
        config = genai_types.GenerateContentConfig(
            system_instruction=system,
            max_output_tokens=self.max_tokens,
            tools=[genai_types.Tool(function_declarations=declarations)],
            automatic_function_calling=genai_types.AutomaticFunctionCallingConfig(disable=True),
        )
        try:
            response = self.client.models.generate_content(
                model=self.model,
                contents=messages,
                config=config,
            )
        except genai_errors.APIError as exc:
            raise _ProviderAPIError(str(exc)) from exc

        usage = _extract_gemini_usage(response)
        text_parts: list[str] = []
        tool_uses: list[dict] = []
        self._last_model_content = None

        candidates = list(_get(response, "candidates") or [])
        cand_content = _get(candidates[0], "content") if candidates else None
        cand_parts = list(_get(cand_content, "parts") or []) if cand_content is not None else []

        if cand_parts:
            self._last_model_content = cand_content
            for part in cand_parts:
                fc = _get(part, "function_call")
                if fc is not None:
                    raw_args = _get(fc, "args")
                    tool_uses.append(
                        {
                            "id": str(_get(fc, "id", "") or ""),
                            "name": str(_get(fc, "name", "")),
                            "input": dict(raw_args) if isinstance(raw_args, dict) else raw_args,
                        }
                    )
                    continue
                part_text = _get(part, "text")
                if part_text and not _get(part, "thought"):
                    text_parts.append(str(part_text))
        else:
            raw_fcs = list(_get(response, "function_calls") or [])
            if raw_fcs:
                model_parts: list[genai_types.Part] = []
                for fc in raw_fcs:
                    name = str(_get(fc, "name", ""))
                    raw_args = _get(fc, "args")
                    args_dict = dict(raw_args) if isinstance(raw_args, dict) else {}
                    tool_uses.append(
                        {
                            "id": str(_get(fc, "id", "") or ""),
                            "name": name,
                            "input": dict(raw_args) if isinstance(raw_args, dict) else raw_args,
                        }
                    )
                    model_parts.append(
                        genai_types.Part.from_function_call(name=name, args=args_dict)
                    )
                self._last_model_content = genai_types.Content(role="model", parts=model_parts)
            resp_text = _get(response, "text")
            if resp_text:
                text_parts.append(str(resp_text))

        return "\n".join(text_parts).strip(), tool_uses, usage

    def append_tool_results(self, messages: list, results: list[dict]) -> None:
        if self._last_model_content is not None:
            messages.append(self._last_model_content)
        response_parts: list[genai_types.Part] = []
        for item in results:
            fr_kwargs: dict = {
                "name": item["name"],
                "response": item["result"],
            }
            if item.get("id"):
                fr_kwargs["id"] = item["id"]
            response_parts.append(
                genai_types.Part(function_response=genai_types.FunctionResponse(**fr_kwargs))
            )
        messages.append(genai_types.Content(role="user", parts=response_parts))


def _find_antigravity_bin(binary: str = DEFAULT_AGY_BIN) -> str | None:
    """Resolve the ``agy`` CLI executable, including ``~/.local/bin`` fallback."""
    cand = (binary or DEFAULT_AGY_BIN).strip()
    if not cand:
        return None
    found = shutil.which(cand)
    if found:
        return found
    p = Path(cand).expanduser()
    if p.is_file() and os.access(p, os.X_OK):
        return str(p)
    local_bin = Path.home() / ".local" / "bin" / cand
    if local_bin.is_file() and os.access(local_bin, os.X_OK):
        return str(local_bin)
    return None


def _format_compact_tool_catalog(tool_specs: list[dict]) -> str:
    """Render PitCraft's tool specs as a compact parameter signature list."""
    lines: list[str] = []
    for spec in tool_specs:
        name = spec["name"]
        desc = str(spec.get("description", "")).strip()
        schema = spec.get("input_schema") or {}
        props = schema.get("properties") or {}
        req = set(schema.get("required") or [])
        params: list[str] = []
        for pname, pspec in props.items():
            ptype = pspec.get("type", "any")
            if ptype == "array":
                items_t = (pspec.get("items") or {}).get("type", "any")
                ptype = f"list[{items_t}]"
            enum_vals = pspec.get("enum")
            if enum_vals:
                ptype = "|".join(str(v) for v in enum_vals)
            star = "*" if pname in req else ""
            params.append(f"{pname}{star}: {ptype}")
        sig = f"{name}({', '.join(params)})"
        lines.append(f"- {sig} — {desc}")
    return "\n".join(lines)


def _extract_json_object(text: str) -> dict | None:
    """Extract a JSON object from raw text or a ```json ... ``` fenced block."""
    raw = (text or "").strip()
    if not raw:
        return None
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass

    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", raw, flags=re.DOTALL | re.IGNORECASE)
    if fence:
        try:
            parsed = json.loads(fence.group(1))
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            pass

    # Balanced-brace scan from the first '{' (or last top-level object)
    decoder = json.JSONDecoder()
    idx = 0
    last_obj: dict | None = None
    while idx < len(raw):
        brace = raw.find("{", idx)
        if brace < 0:
            break
        try:
            obj, end = decoder.raw_decode(raw, brace)
            if isinstance(obj, dict):
                last_obj = obj
            idx = end
        except json.JSONDecodeError:
            idx = brace + 1
    return last_obj


class AntigravityCLIAdapter:
    """Adapter that runs PitCraft's agent turns through the local ``agy`` CLI
    (reusing the user's signed-in Antigravity subscription with zero API keys)."""

    label = "Antigravity"

    def __init__(
        self,
        binary: str,
        model: str = "",
        effort: str = DEFAULT_AGY_EFFORT,
        timeout_s: int = DEFAULT_AGY_TIMEOUT_S,
        runner=None,
    ):
        self.binary = binary
        self.model = model or "antigravity-cli"
        self.effort = effort or DEFAULT_AGY_EFFORT
        self.timeout_s = max(10, int(timeout_s))
        self.runner = runner or subprocess.run
        self._call_seq = 0

    def init_messages(self, history: list[dict], user_message: str) -> list[dict]:
        msgs: list[dict] = []
        for item in history:
            role = item.get("role")
            if role in ("user", "assistant"):
                msgs.append({"role": role, "content": str(item.get("content", ""))})
        msgs.append({"role": "user", "content": user_message})
        return msgs

    def _build_prompt(
        self, system_prompt: str, messages: list[dict], tool_specs: list[dict]
    ) -> str:
        catalog = _format_compact_tool_catalog(tool_specs)
        transcript_lines: list[str] = []
        for m in messages:
            role = m.get("role", "user").upper()
            content = m.get("content", "")
            transcript_lines.append(f"[{role}]\n{content}")
        transcript = "\n\n".join(transcript_lines)
        return (
            f"{system_prompt}\n\n"
            "## Operating mode (embedded PitCraft console)\n"
            "You are acting ONLY as PitCraft's in-app mining engineering assistant.\n"
            "Do NOT call any filesystem, shell, web, or IDE tools. All actions on the mine "
            "MUST be returned as JSON entries in `tool_calls` using ONLY the PitCraft tools listed below.\n"
            "Respond with ONLY a single raw JSON object (no markdown fences, no text outside JSON):\n"
            '{"reply": "<concise 1-3 sentence response for the user>", '
            '"tool_calls": [{"name": "<tool_name>", "input": {<arguments>}}]}\n'
            "- Required parameters are marked with `*`. Omit optional parameters you do not need.\n"
            "- If you need to inspect or act on the mine, include the call(s) in `tool_calls`; "
            "PitCraft will execute them and return the exact tool results on the next turn.\n"
            "- Once all needed tool calls have succeeded (or if no tool call is needed), return "
            "`\"tool_calls\": []` with your final concise response in `\"reply\"`.\n\n"
            f"## Available PitCraft tools\n{catalog}\n\n"
            f"## Conversation\n{transcript}\n"
        )

    def send(
        self,
        system_prompt: str,
        messages: list[dict],
        tool_specs: list[dict],
    ) -> tuple[str, list[dict], tuple[int, int]]:
        prompt = self._build_prompt(system_prompt, messages, tool_specs)
        cmd = [
            self.binary,
            "-p",
            prompt,
            "--output-format",
            "json",
            "--disable-slash-commands",
            "--effort",
            self.effort,
            "--sandbox",
            "--print-timeout",
            f"{self.timeout_s}s",
        ]
        if self.model and self.model != "antigravity-cli":
            cmd.extend(["--model", self.model])

        try:
            proc = self.runner(
                cmd,
                capture_output=True,
                text=True,
                timeout=self.timeout_s + 15,
                cwd=tempfile.gettempdir(),
                check=False,
            )
        except FileNotFoundError as exc:
            raise _ProviderAPIError(f"Antigravity CLI not found at {self.binary!r}: {exc}") from exc
        except subprocess.TimeoutExpired as exc:
            raise _ProviderAPIError(f"Antigravity CLI timed out after {self.timeout_s} s.") from exc
        except Exception as exc:
            raise _ProviderAPIError(str(exc)) from exc

        stdout = (proc.stdout or "").strip()
        stderr = (proc.stderr or "").strip()
        if proc.returncode != 0:
            detail = stderr or stdout or f"exit code {proc.returncode}"
            raise _ProviderAPIError(detail.splitlines()[-1][:300])

        envelope = _extract_json_object(stdout)
        if not envelope:
            raise _ProviderAPIError("Antigravity CLI returned non-JSON output.")
        if str(envelope.get("status", "SUCCESS")).upper() not in ("SUCCESS", "OK", ""):
            raise _ProviderAPIError(str(envelope.get("error") or envelope.get("status")))

        usage_raw = envelope.get("usage") or {}
        usage = (
            int(usage_raw.get("input_tokens", 0) or 0),
            int(usage_raw.get("output_tokens", 0) or 0),
        )

        payload = envelope.get("structured_output")
        resp_text = str(envelope.get("response", "") or "")
        if not isinstance(payload, dict):
            payload = _extract_json_object(resp_text)

        if not isinstance(payload, dict):
            # Model replied in plain text with no tool calls
            return resp_text.strip(), [], usage

        reply = str(payload.get("reply", "") or "").strip()
        raw_calls = payload.get("tool_calls")
        tool_uses: list[dict] = []
        if isinstance(raw_calls, list):
            for item in raw_calls:
                if not isinstance(item, dict):
                    continue
                name = str(item.get("name", "") or "").strip()
                if not name:
                    continue
                self._call_seq += 1
                raw_in = item.get("input")
                tool_uses.append(
                    {
                        "id": f"agy_{self._call_seq}",
                        "name": name,
                        "input": dict(raw_in) if isinstance(raw_in, dict) else (raw_in if raw_in is not None else {}),
                    }
                )

        if tool_uses:
            messages.append(
                {
                    "role": "assistant",
                    "content": json.dumps({"reply": reply, "tool_calls": [{"name": c["name"], "input": c["input"]} for c in tool_uses]}),
                }
            )
        return reply, tool_uses, usage

    def append_tool_results(self, messages: list[dict], results: list[dict]) -> None:
        formatted = [
            {
                "tool": item["name"],
                "ok": not item["is_error"],
                "result": item["result"],
            }
            for item in results
        ]
        messages.append(
            {
                "role": "tool_results",
                "content": json.dumps(formatted, ensure_ascii=False),
            }
        )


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


def _resolve_provider(agent_cfg: dict, client=None, provider: str | None = None) -> str:
    if provider is not None:
        return str(provider).strip().lower()
    if client is not None:
        has_messages = hasattr(client, "messages")
        has_models = hasattr(client, "models")
        if has_messages and not has_models:
            return "anthropic"
        if has_models and not has_messages:
            return "gemini"
        if callable(client):
            return "antigravity"
    env_prov = os.environ.get("PITCRAFT_AGENT_PROVIDER", "").strip().lower()
    if env_prov:
        return env_prov
    return str(agent_cfg.get("provider", DEFAULT_PROVIDER)).strip().lower()


def agent_status(world: World) -> dict:
    """Return non-secret status metadata for the configured AI agent provider."""
    agent_cfg = world.cfg.get("agent", {})
    provider = _resolve_provider(agent_cfg)
    if provider == "antigravity":
        binary = _find_antigravity_bin(str(agent_cfg.get("antigravity_bin", DEFAULT_AGY_BIN)))
        return {
            "provider": "antigravity",
            "label": "Antigravity",
            "ready": binary is not None,
            "detail": "Using local agy CLI subscription" if binary else "agy CLI not found on PATH",
        }
    if provider == "gemini":
        has_key = bool(os.environ.get("GEMINI_API_KEY", "").strip() or os.environ.get("GOOGLE_API_KEY", "").strip())
        return {
            "provider": "gemini",
            "label": "Gemini",
            "ready": has_key,
            "detail": str(agent_cfg.get("gemini_model", DEFAULT_GEMINI_MODEL)) if has_key else "Set GEMINI_API_KEY",
        }
    if provider == "anthropic":
        has_key = bool(os.environ.get("ANTHROPIC_API_KEY", "").strip())
        return {
            "provider": "anthropic",
            "label": "Claude",
            "ready": has_key,
            "detail": str(agent_cfg.get("model", DEFAULT_MODEL)) if has_key else "Set ANTHROPIC_API_KEY",
        }
    return {"provider": provider, "label": provider, "ready": False, "detail": "Unsupported provider"}


def _build_adapter(
    provider: str,
    agent_cfg: dict,
    client=None,
) -> tuple[AntigravityCLIAdapter | GeminiAdapter | AnthropicAdapter | None, str | None]:
    """Construct the provider adapter, or return ``(None, error_reply)``."""
    max_tokens = int(agent_cfg.get("max_tokens", DEFAULT_MAX_TOKENS))

    if provider == "antigravity":
        cfg_bin = str(agent_cfg.get("antigravity_bin", DEFAULT_AGY_BIN))
        runner = client if callable(client) else None
        binary = cfg_bin if runner is not None else _find_antigravity_bin(cfg_bin)
        if not binary:
            return None, (
                f"Antigravity CLI ({cfg_bin!r}) was not found on PATH or in ~/.local/bin. "
                "Install/sign in to `agy` or set `agent.provider = \"gemini\"` in pitcraft.toml."
            )
        model = str(agent_cfg.get("antigravity_model", "") or "")
        effort = str(agent_cfg.get("antigravity_effort", DEFAULT_AGY_EFFORT) or DEFAULT_AGY_EFFORT)
        timeout_s = int(agent_cfg.get("antigravity_timeout_s", DEFAULT_AGY_TIMEOUT_S))
        return (
            AntigravityCLIAdapter(
                binary=binary,
                model=model,
                effort=effort,
                timeout_s=timeout_s,
                runner=runner,
            ),
            None,
        )

    if provider == "gemini":
        if client is None:
            api_key = (
                os.environ.get("GEMINI_API_KEY", "").strip()
                or os.environ.get("GOOGLE_API_KEY", "").strip()
            )
            if not api_key:
                return None, (
                    "GEMINI_API_KEY is not set. Get a free API key from "
                    "https://aistudio.google.com, export it in your environment "
                    "(e.g. `export GEMINI_API_KEY=...`), and try again."
                )
            client = genai.Client(api_key=api_key)
        model = str(agent_cfg.get("gemini_model", DEFAULT_GEMINI_MODEL))
        return GeminiAdapter(client=client, model=model, max_tokens=max_tokens), None

    if provider == "anthropic":
        if client is None:
            api_key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
            if not api_key:
                return None, (
                    "ANTHROPIC_API_KEY is not set. Export your Anthropic API key in your "
                    "environment (e.g. `export ANTHROPIC_API_KEY=sk-ant-...`) and try again."
                )
            client = anthropic.Anthropic(api_key=api_key)
        model = str(agent_cfg.get("model", DEFAULT_MODEL))
        return AnthropicAdapter(client=client, model=model, max_tokens=max_tokens), None

    return None, f"Unsupported agent provider: {provider!r}. Use 'antigravity', 'gemini', or 'anthropic'."


def run_agent(
    world: World,
    user_text: str,
    client=None,
    provider: str | None = None,
) -> dict:
    """Run one user request through the tool-use loop.

    Parameters
    ----------
    world:
        The running ``World`` instance.
    user_text:
        Plain-English instruction from the user.
    client:
        Optional provider client (or fake client in tests). When ``None``,
        constructs ``google.genai.Client`` (using ``GEMINI_API_KEY`` or
        ``GOOGLE_API_KEY``) or ``anthropic.Anthropic`` (using
        ``ANTHROPIC_API_KEY``), depending on ``provider``.
    provider:
        Optional provider override (``"gemini"`` or ``"anthropic"``). When
        omitted, inferred from an injected ``client`` if unambiguous, otherwise
        read from ``world.cfg["agent"]["provider"]`` (default ``"gemini"``).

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

    agent_cfg = world.cfg.get("agent", {})
    resolved_provider = _resolve_provider(agent_cfg, client=client, provider=provider)
    adapter, error_reply = _build_adapter(resolved_provider, agent_cfg, client=client)
    if adapter is None:
        return {
            "reply": error_reply or "Agent provider is not configured.",
            "tool_calls": [],
            "usage": _zero_usage(),
        }

    max_turns = max(1, int(agent_cfg.get("max_turns", DEFAULT_MAX_TURNS)))
    system_prompt = load_system_prompt(world)

    with world.lock:
        raw_history = list(getattr(world, "agent_history", []))[-MAX_HISTORY_MESSAGES:]
    history = [dict(m) for m in raw_history]
    while history and history[0].get("role") != "user":
        history.pop(0)

    messages = adapter.init_messages(history, _format_user_message(world, text))

    tool_calls: list[dict] = []
    total_input_tokens = 0
    total_output_tokens = 0
    turns_used = 0
    reply = ""

    for _ in range(max_turns):
        turns_used += 1
        try:
            turn_text, tool_uses, (in_tok, out_tok) = adapter.send(
                system_prompt, messages, tools.TOOL_SPECS
            )
        except _ProviderAPIError as exc:
            logger.warning("%s API error on turn %d: %s", adapter.label, turns_used, exc)
            usage = {
                "input_tokens": total_input_tokens,
                "output_tokens": total_output_tokens,
                "total_tokens": total_input_tokens + total_output_tokens,
            }
            return {
                "reply": f"{adapter.label} API error: {exc}",
                "tool_calls": tool_calls,
                "usage": usage,
            }

        total_input_tokens += in_tok
        total_output_tokens += out_tok

        if not tool_uses:
            reply = turn_text
            if not reply and tool_calls:
                reply = str(tool_calls[-1]["result"].get("message", ""))
            break

        results: list[dict] = []
        for call in tool_uses:
            tool_use_id = str(call.get("id", ""))
            name = str(call.get("name", ""))
            raw_input = call.get("input")
            result, is_error = _execute_tool(world, name, raw_input)
            tool_calls.append(
                {
                    "name": name,
                    "input": dict(raw_input) if isinstance(raw_input, dict) else {},
                    "result": result,
                }
            )
            results.append(
                {
                    "id": tool_use_id,
                    "name": name,
                    "result": result,
                    "is_error": is_error,
                }
            )
        adapter.append_tool_results(messages, results)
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
        "Agent request completed: provider=%s model=%s turns=%d tool_calls=%d "
        "input_tokens=%d output_tokens=%d total_tokens=%d",
        resolved_provider,
        adapter.model,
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
