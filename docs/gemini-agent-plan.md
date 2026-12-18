# Plan: Gemini as the in-app agent (default), Anthropic optional

Goal: the plain-English agent works with a free Google AI Studio key (`GEMINI_API_KEY`).
Anthropic stays available by config. One task; one commit:
`Agent: Gemini provider (default), Anthropic optional`.

Read `AGENTS.md` first. Same rules: tests never call a real API, don't edit
`tests/test_my_checks.py`, don't weaken existing tests, record choices in `DECISIONS.md`.

## Config (`pitcraft.toml`, document each in `ASSUMPTIONS.md`)
```toml
[agent]
provider = "gemini"          # "gemini" or "anthropic"
model = "claude-sonnet-5-5"  # keep: used when provider = "anthropic"
gemini_model = "..."         # a current Gemini Flash model that is on the AI Studio free tier
max_turns = 8
max_tokens = 1024
```
Pick the Gemini model ID you know is current and free-tier; write why in `DECISIONS.md`.

## Dependency
Add Google's official Gen AI SDK, `google-genai`, pinned in `requirements.txt` and installed
into `.venv`. No other new dependencies.

## Code (`mine/agent.py`)
- Keep `run_agent(world, user_text, client=None)` and its return dict
  `{reply, tool_calls, usage}` exactly as now. `/api/say`, the console and history must not change.
- Split the provider-specific parts behind a small adapter with one method, e.g.
  `send(system, messages, tools) -> (text: str, tool_uses: list[{id, name, input}], usage: (in, out))`,
  plus a way to append tool results. Keep the tool-use loop, `max_turns`, tool execution
  and error handling shared, so both providers behave identically.
- **Gemini adapter:** `google.genai.Client(api_key=...)`; convert `TOOL_SPECS` into function
  declarations (`input_schema` becomes `parameters`; drop JSON-schema keys Gemini rejects,
  such as `additionalProperties`); **turn automatic function calling off** so our loop runs
  the tools; send the system prompt as the system instruction; return model function calls
  as tool_uses and send results back as function responses. Usage comes from the response's
  usage metadata (prompt and candidate token counts).
- **Anthropic adapter:** today's behaviour, unchanged.
- Key lookup: Gemini reads `GEMINI_API_KEY` (fall back to `GOOGLE_API_KEY`); Anthropic reads
  `ANTHROPIC_API_KEY`. A missing key returns a helpful reply naming the right variable and,
  for Gemini, saying a free key comes from https://aistudio.google.com.
- `client=` still injects a fake for tests. The provider comes from config, or is passed in.

## Tests (`tests/test_agent_gemini.py`, fake Gemini client only)
- A scripted function call to `propose_pit`, then text, leaves a pending pit and the
  reply text is returned.
- Unknown function name returns an error result to the model, no crash.
- `max_turns` stops an endless loop.
- No key gives the AI Studio message.
- Schema conversion: every `TOOL_SPECS` entry converts, and no `additionalProperties` key is
  left anywhere in the converted schemas.
- All existing Anthropic agent tests still pass unchanged (provider = "anthropic" in them,
  or via the injected client).

## Docs
- README: replace the API-key section. Default: free Gemini key from AI Studio,
  `export GEMINI_API_KEY=...`, plus Codespaces secret. Optional: Anthropic
  (`provider = "anthropic"`, `ANTHROPIC_API_KEY`, paid).
- ROADMAP: one line under Phase 2 noting the Gemini default.
