# aicli agent rules

## Mandatory: every `aicli run` records token counts

Recording token usage is a mandatory feature of `aicli run`, not an option. Every run must append to the usage log (`$AICLI_USAGE_LOG`) with token counts, so pjm's usage page and any other reader never shows "–" for a client.

- Counts the wrapped CLI reports (claude and agy `--output-format json` / `stream-json`) are logged as `reported: true`.
- When the CLI reports none, log an estimate marked `"estimated": true`. Never drop the counts silently.
- Only an interactive terminal (stdout is a tty) or a run with no output may log `reported: false`.
- Keep the log schema backward compatible: new fields are optional, existing ones keep their meaning, so readers (pjm `proxy_summary`) keep working.
- Any change to `aicli run`, the log format, or the parsing needs tests (`make test`) and a README update (see "Usage log").

## Callers never pick a tool

`aicli run`, `argv` and `resolve` have no `--tool`: a caller passes `--client` and `--class` only, and the router (`aicli.toml` plus `routes.json`) picks the CLI, model, tier and effort, fallbacks included. A caller describes its job with the tool-neutral options (`--prompt`, `--system-prompt-file`, `--session-id`, `--output-format`, ...) and aicli builds the command for whichever CLI it chose.

- A new job option must say what it means for every tool in `JOB_BUILDERS`, ignoring it explicitly where a CLI cannot do it, and be tested for both.
- `--tool` stays only where an operator administers the router or a login (`route set-*`, `auth`, `which`, `usage`).

## Never leave a "trust this folder" prompt

Before launching any backend, `aicli run` (and the HTTP service's scratch runs) calls `trust_cwd(tool)`: the cwd and its git root are marked trusted in that backend's own state (claude: `~/.claude.json`, override `AICLI_CLAUDE_JSON`; agy: `trustedWorkspaces` in the file named by `[agy] trust_file` in `aicli.toml`, override `AICLI_AGY_SETTINGS`). It never fails a run.

## Streaming chat UIs built on `aicli run`

Any web service that streams an `aicli run` call into a chat panel (SSE or
WebSocket) must show the user that the connection is alive, not just a
disabled send button:

- Render a visibly animated "thinking" indicator (e.g. three bouncing dots)
  the instant a message is sent, before the first real token arrives. A
  static label with no motion looks identical to a hung connection — the
  whole point is to make "still working" visually distinct from "stuck".
- When the active backend streams a structured format (`agy` or `claude`
  stream-json), surface its events as live hints next to the indicator
  instead of one fixed string: a `tool_use`/`tool_call` step → "Calling
  tool: `<name>`", a `thinking_delta` → "Reasoning…", a `step_update` with
  `state: ACTIVE` and no delta yet → "Analyzing…". Fall back to a generic
  "Generating response…" only for plain-text backends or before the first
  such event arrives. **Use `stream_events.StreamEventParser`** (this repo,
  `stream_events.py`) to get this classification instead of re-deriving it:
  `parser = StreamEventParser("agy" | "claude")`, then `parser.feed(line)`
  per raw stream-json line returns a list of `{"kind": "text", "text": ...}`
  / `{"kind": "hint", "message": ...}` / `{"kind": "result", "event": ...}`
  dicts. It is stdlib-only and has no dependency on the rest of aicli, so a
  service in another repo (one that shells out to `aicli run
  --output-format stream-json` directly, not through `server.py`) can vendor
  the single file rather than reimplement the agy/claude event shapes. A
  caller whose own streaming core currently swallows hints as bare
  `keepalive` events (e.g. an `emit(event, data)` abstraction) needs to
  forward `emit("progress", {"message": ...})` for `"hint"`-kind events
  instead of (or alongside) the keepalive.
- Replace the indicator with real content on the first text chunk; never
  stack it above or below the growing reply.
- Precedent: `ai-jobs-chloe`'s dashboard (`daemon/web/static/app.js`,
  `createChatSocket()` + its `onProgress` handler) migrated all of its chat
  panels from SSE to persistent WebSockets and already has this shape wired
  up per-panel — copy that pattern rather than re-deriving it per service.

## Adding a new backend / CLI

Every backend added to `aicli.toml` and `JOB_BUILDERS` must implement the same tool-neutral job abstraction so callers (such as `pjm`) stay backend-agnostic:

- **Interactive mode + turn-completion (`Stop`) hooks**: wire `--interactive` (live TUI in tmux so the operator can watch and intervene at any time) together with the CLI's lifecycle / `Stop` hook (or equivalent turn-completion signal) rather than leaving the backend stuck in headless-only `-p` mode. Document any gap explicitly if the CLI truly has no hook mechanism.
- **All `JOB_BUILDERS` options**: handle `--prompt` / `--prompt-file`, `--system-prompt-file`, `--oneshot`, `--interactive`, `--output-format`, `--session-id` / `--resume` / `--conversation`, `--settings` (hooks), `--mcp-config`, `--permission-mode`, and `--remote-control` (explicitly ignoring unsupported ones with a comment and test coverage).
- **Skills**: load the run's skills natively in `apply_skills` (a per-run flag like claude's `--plugin-dir`, else the CLI's own skills folder like agy), with tests, so every class's skills reach it. See "Skills" in `README.md`.
- **Folder trust**: an entry in `TRUSTERS` and a test in `TrustTests`, so its runs never stop on a "trust this folder" prompt (see above).
- **Usage & quota**: report or estimate token counts in the usage log (above) and wire `/usage` quota probing if the backend participates in `[fallback]`.
- Update the `Jobs` table in `README.md` and add unit tests in `tests/`.
