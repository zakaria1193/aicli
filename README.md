# aicli

**A proxy for AI coding CLIs.** Point your scripts, cron jobs and services at
`aicli`, and it runs them through the AI CLI subscriptions you already pay for
(Claude Code, Antigravity, more to come), routed and logged from one place.

## Why

- **Subscriptions are far cheaper than APIs.** A flat monthly plan for a
  coding CLI covers an amount of work that would cost many times more at
  per-token API prices. If you already pay for one, your own automation
  should use it too.
- **Nothing lets you use several and switch between them.** Each CLI has its
  own flags, model names and quota. Every script ends up hardcoding one of
  them, and moving a job from one provider to another means editing every
  caller.

aicli fixes both. Callers say *what kind of work* they're doing (a workload
class like `lightweight-task` or `deep-spec`). aicli decides *which CLI and
model* runs it, from one config file you can change live, and keeps one log
of who used what.

## How it works

```
your script ──> aicli run --client myrepo:summarize --class lightweight-task -- -p "..."
                  │
                  ├─ looks up the class in routes.json   -> agy, tier "low"
                  ├─ builds the real argv               -> agy --model gemini-4-carbon-low -p "..."
                  ├─ appends one line to the usage log
                  └─ execs the unmodified CLI under your own login
```

aicli never reads, stores or forwards your OAuth tokens, and never calls a
vendor backend itself. It only builds a command line and runs the official
CLI, exactly as you would by hand. Exit code, stdin/stdout, signals and TTY
are the real CLI's.

For callers that want text in, text out, an optional HTTP service
(`server.py`) puts the same backends and tiers behind an **OpenAI-compatible
`/v1/chat/completions`** endpoint. See [HTTP API](#http-api).

`stream_events.py` turns a raw `claude`/`agy` `stream-json` line into one
tool-neutral shape (`text` delta, `hint` like "Reasoning…"/"Calling tool: X",
or the final `result`). `server.py`'s SSE endpoint uses it to pull out text
deltas; a chat UI driving `aicli run --output-format stream-json` directly
can vendor this single stdlib-only file to turn the same stream into a live
"still working" indicator instead of a dead one. See AGENTS.md.

## Backends

| Backend | CLI | Status |
|---|---|---|
| Claude Code | `claude` | supported |
| Antigravity | `agy` | supported |
| Others (Codex, Gemini CLI, ...) | | planned |

Each backend is a table in `aicli.toml`: its binary, model flag, effort flag
and three model tiers (`low`, `default`, `deep`).

When adding a new backend to `aicli`, it should provide the same job-level
abstraction across every row in [Jobs](#jobs) — in particular **interactive
mode (`--interactive`) paired with a `Stop` / turn-completion hook** (so
supervisors like `pjm` can run live, inspectable TUI sessions in tmux where
the operator can intervene at any time, instead of headless-only runs),
token-usage logging, and explicit handling (or documented no-op) for every
other job option.

## Quick start

Needs Python 3.11+ and nothing else (standard library only).

```sh
git clone https://github.com/zakaria1193/aicli ~/my_repos/aicli
cd ~/my_repos/aicli
make install    # links ~/.local/bin/aicli -> aicli.py, then fetches the latest skills
make test       # unit tests against a fake CLI; never spends real quota

aicli resolve --class standard-dev                 # where would this go?
aicli run --client demo --class lightweight-task -- -p "say hi"
```

## Concepts

**Workload classes** describe the job, not the tool. The defaults:

| Class | For |
|---|---|
| `lightweight-task` | extraction, scraping, tagging; high volume |
| `maintenance` | background fixes, dependency bumps, CI repairs |
| `managerial-audit` | scheduled reports, watchdogs, audits |
| `standard-dev` | everyday code changes |
| `code-review` | fresh-context review of a change against its spec and plan (pjm auto-review) |
| `deep-spec` | architecture, long specs, deep reviews |
| `brainstorm` | divergent idea generation, mind maps |
| `conversation` | talking to a project agent, quick answers (pjm Chief of staff, Tech lead) |
| `conversation-deep` | talking to a project agent that must think and push back (pjm Product lead, Designer) |
| `deploy-engineer` | deploying a finished change and checking it live (pjm deploy step) |
| `google-chrome-handler` | browser-authenticated tasks needing Claude in Chrome (pjm owner-approved restart) |
| `interactive-shell` | a human at a terminal |

**Clients** name the caller, like `myrepo:summarize`. A client maps to a
workload class. A client can carry a route adjustment, and a longer name also
matches a shorter one (`pjm:p-0001:auto-execute` falls back to `pjm:auto-execute`).

> [!IMPORTANT]
> **temporary_override (5h Max)**: The model override feature is named
> `temporary_override` and is strictly temporary, lasting at most **5 hours**
> (after which it expires and reverts to the class route). Clients must **stop
> using model overrides as permanent configurations**. Callers should always
> **reuse an existing class first** or **create a new persona class in `aicli.toml`**
> if their workload really does not fit any existing class. Workload classes
> represent types of persons/roles, not models.

**Routing order:** the client's own route (`ID@CLASS` before `ID`), then its
class, then the quota fallback. A caller passes only `--client` and `--class`:
there is no `--tool`, `--tier`, `--effort` or `--model` on `aicli run`, `argv`
or `resolve`. The router picks the CLI, and aicli builds and runs that CLI's
command (see "Jobs"). The tier, model and effort live in the router (`aicli.toml`'s
defaults, overridden live by `aicli route`). Without a class or a known client,
aicli exits 2.

## Config

aicli reads the first config that exists:

1. `$AICLI_CONFIG`
2. `~/.config/aicli/aicli.toml`
3. `aicli.toml` in this repo (the defaults)

`aicli.toml` holds the backends and the default classes and clients - the
one thing `git pull` ever changes. The live switchboard is a separate,
untracked state file, `~/.local/state/aicli/routes.json` (or `$AICLI_ROUTES`,
or `routes_file` in the config): it holds only what `aicli route ...` or a
UI actually changed - a changed field of a default class/client, or a whole
client row added there - laid over the toml defaults field by field. A class
or client not in `aicli.toml` keeps its override even if a field of it is
later pointless; a field override for a class/client that was *removed* from
`aicli.toml` is ignored (and `aicli routes` marks it stale) unless the state
file's row has enough of its own to stand alone.

Writes are diff-only and never touch `aicli.toml`: `aicli route set-class`/
`set-client` save only the fields that now differ from the toml default,
and drop a field from the state file the moment it is set back to that
default. `aicli route reset-class NAME [--field F]` / `reset-client NAME
[--field F]` drop one field's override, or the whole row's, without ever
writing to `aicli.toml`. `aicli route remove-client NAME` is for a client
row that was added from the state file, not a default one - edit
`aicli.toml` to drop a default client. Two writers at once (a UI and `aicli
route`) never race: every write is atomic (temp file + rename).

### Jobs

`run` and `argv` take a tool-neutral job; aicli turns it into the flags of
whichever CLI the router picked, so a caller never knows or names the CLI.

| Option | claude | agy |
|---|---|---|
| `--prompt=TEXT` / `--prompt-file F` | the prompt (a leading `-` is safe) | `-p` prompt |
| `--system-prompt-file F` | `--append-system-prompt-file` | text put in front of the prompt |
| `--oneshot` | `-p`: print the answer and exit | `-p` |
| `--interactive` | no `-p`: stays open | `-i`: stays open |
| neither | no `-p` (hooks end it) | `-p` (runs to completion) |
| `--output-format json\|stream-json` | `-p --output-format F`; `stream-json` also adds `--verbose --include-partial-messages` | `--output-format F` |
| `--session-id ID` / `--resume ID` / `--name N` | same flags | ignored (agy has no way to name a session) |
| `--conversation ID` | ignored | `--conversation ID` (an id agy printed in its stream); the system prompt is not added again |
| `--settings F` (hooks) / `--mcp-config F` | `--settings`, `--strict-mcp-config --mcp-config` | ignored |
| `--permission-mode dontAsk\|auto\|bypass` | `--permission-mode` (`bypass` is `bypassPermissions`) | only `bypass` (`--dangerously-skip-permissions`); agy's own otherwise |
| `--remote-control` | `--remote-control` (Remote Control on at start; suppressed if `remote_control = false` in `[claude]`) | `--remote-control` (same; suppressed if `remote_control = false` in `[agy]`) |
| `--chrome` | `--chrome` (enable Claude in Chrome integration) | ignored (agy has no Claude in Chrome) |
| `--skill NAME_OR_DIR` (repeatable) / `--no-skills` | the class's skills plus these, as a per-run plugin (`--plugin-dir`) | the same skills, kept in agy's own skills folder; see [Skills](#skills) |

Pass a prompt that may start with `-` as `--prompt=-text`. Everything after `--`
is appended verbatim and is only for a human at a terminal
(`interactive-shell`): those flags belong to one CLI. A caller that must learn
which CLI ran reads `--meta-out` (written before the CLI starts) or the usage
log; a hook-based caller (claude `--settings`) must also end on the CLI's exit,
because agy runs no hooks.

### Fallback

`[fallback]` moves runs off a plan that is out of quota. Once a tool's
five-hour or weekly bar reaches `at` percent (97 by default), `resolve`,
`argv` and `run` use the first `[[fallback.<tool>]]` step that still has
room. A step names a tool, the agy quota `group` that limits it, and a model
per tier. agy meters its Claude models apart from Gemini, so the shipped
chain is: Claude plan → Claude through agy → Gemini 4 Carbon through agy.

- Keep `at` equal to the caller's own pause threshold (pjm pauses Claude steps at 97%).
  A lower `at` sends work to the fallback while the primary still has room in the caller's
  eyes, and the fallback's smaller pool runs out first.
- The choice is made each time a run starts: once the primary is under `at` again (or its
  reset time has passed and a fresh reading says so), the next run is on the primary. A
  run already going on the fallback finishes there.
- An unknown reading counts as room. A probe that times out never moves work.
- Quota is read only when a fallback decision needs it: a class with no
  `fallback` step never probes and never waits, on `run` or `resolve`.
  `run` probes with a short timeout when a fallback decision needs one; when
  that probe fails, it uses the last good reading of the last 30 minutes,
  kept in `~/.local/state/aicli/quota.json` (`$AICLI_QUOTA_CACHE`).
- `--meta-out`, `resolve --json` and the usage log use that cached reading if
  one exists (from a fallback decision in the same call, or an earlier
  probe) and leave `quota` out of their output otherwise - they never start a
  probe of their own. Only `resolve --quota`, `aicli usage` and `aicli
  fallback` force a live probe.
- A fallback may change the CLI (claude -> agy), because the caller never built
  that CLI's flags itself: it describes a job (below) and aicli builds it.
- `--no-fallback` turns it off for one call. The usage log and `--meta-out`
  record every fallback with its reason.

**When the primary fails, not only when it is out of quota.** A run whose class has a
fallback step holds its first output for up to `[fallback] early_window` seconds (20)
or 64 KB. If the CLI fails inside that window (a non-zero exit, or a JSON result with
`"status": "ERROR"` / `"is_error": true`, as agy prints for a removed model or a dead
backend), aicli drops that output, says so on stderr and runs the same job on the next
fallback step, so the caller only ever sees one answer. Past the window the output
streams as before, and a later failure is the caller's to handle.
`[fallback] on_failure = false` turns this off; an interactive (tty) run never retries.
(2026-12-01: agy removed Gemini 3.8 Flash and every low-tier run failed outright while
their Claude fallback sat unused.)

**Alerts.** Every failed run and every runtime fallback is appended to
`~/.local/state/aicli/failures.jsonl` (`$AICLI_FAILURES_LOG`). When one tool/model has
failed 3 times within 30 minutes, aicli runs `[alerts] command` (an argv list; the message
is appended as its last argument; `$AICLI_ALERT_COMMAND` overrides it), at most once an
hour per tool/model. Point it at something that needs no model, e.g. a Slack notifier:

```toml
[alerts]
command = ["~/my_repos/homelab/tools/slackbot-notify.sh", "--title", "aicli backend failing", "--status", "error"]
```

## Commands

| Command | Does |
|---|---|
| `aicli run [opts] [--meta-out FILE] -- ARGS` | Route, log, then exec the real CLI |
| `aicli argv [opts] [--json] -- ARGS` | Print the command `run` would exec (for tmux, systemd) |
| `aicli resolve [opts] [--quota] [--json]` | Print where a call would go, without running it |
| `aicli which <tool>` | Print the real binary's path |
| `aicli usage [--json]` | Each subscription's quota bars, from the CLI's `/usage` |
| `aicli fallback [--json]` | Each fallback chain, its readings and the step in use |
| `aicli routes [--json]` | Show the routing table |
| `aicli routes-api get\|save\|page\|static [--scope PREFIX]` | The routing page (`routes_static/`): its data, its saving, its HTML. See [Routing page](#routing-page) |
| `aicli route set-class NAME --tool T [--tier ...]` | Change a class's route |
| `aicli route set-client ID [--class C] [--tool T] [--tier ...] [--effort E] [--model M]` | Route one client. `--model` sets a **temporary override** lasting at most 5 hours: callers should reuse an existing class or create one in `aicli.toml` rather than using model overrides |
| `aicli route reset-class NAME [--field F]` | Drop a class's override (one field, or all of it), back to `aicli.toml` |
| `aicli route reset-client ID [--field F]` | Same, for a default client's override |
| `aicli route remove-client ID` | Drop a client row that was added from the state file (not a default one) |
| `aicli skills list [--class C] [--tool T] [--json]` | The skills each class loads, per CLI. See [Skills](#skills) |
| `aicli skills update [--vendor] [--only NAME]` | Fetch the latest of every catalog skill (never fails) |

`opts` are `--client ID`, `--class NAME`, `--no-fallback`, `--skill NAME_OR_DIR` and `--no-skills`.

Details worth knowing:

- If your args already set the model or effort, aicli leaves them alone, and
  the log records what really ran.
- A backend with `model_sets_effort = true` (agy, whose model names include
  the effort) gets no separate effort flag when aicli picks the model.
- `which` skips `/usr/local/bin` and `/usr/local/sbin`, so a wrapper that
  symlinks `claude` there can't make aicli call itself.
- `usage` exits 0 even when a backend's state is `unknown`; the state is in
  the output.

## Routing page

`routes_static/` is the page that shows and edits `routes.json`: a Board (clients, classes, tools and models,
joined by cables) and a List for phones, every class's fallback, and one **Fallbacks** switch that shows the
fallback of every class in view and sets or clears them all at once. `routes_api.py` is its data and its saving,
and `aicli routes-api page` prints its HTML, so a host serves it without copying code:

- `aicli routes-api page --scope pjm: --api /api/ai-routes --static /routes_static` prints the page.
- `aicli routes-api get [--scope P] [--live]` is what the page loads (`--live` probes the CLIs for the plan meters,
  otherwise the last readings are used). `aicli routes-api save [--scope P]` takes the page's JSON on stdin.
- The host serves the folder `aicli routes-api static` prints at the `--static` URL.
- `--scope pjm:` limits the view to clients starting with `pjm:` and the classes they run as. A save can only touch those
  clients and classes; a class also used by other clients says so.

pjm serves it at `/routes` this way. Homelab's cockpit keeps its own copy for now and can switch to this one
(it adds its CLI sign-in strip through `__EXTRA_TOP__`).

## HTTP API

`python3 server.py` starts an OpenAI-compatible server on `127.0.0.1:8500`.
Any OpenAI client library works if you point its base URL at
`http://127.0.0.1:8500/v1`. Settings are environment variables (see
`.env.example`):

| Variable | Default | Meaning |
|---|---|---|
| `AICLI_HOST` | `127.0.0.1` | Bind address |
| `AICLI_PORT` | `8500` | Port |
| `AICLI_MAX_CONCURRENT` | `2` | CLI runs at once; more requests wait their turn |
| `AICLI_TIMEOUT` | `600` | Seconds before a run is killed (504) |
| `AICLI_USAGE_LOG` | `~/.local/state/aicli/usage.jsonl` | Where each request is logged |
| `AICLI_ALLOW_NON_LOOPBACK` | unset | `1`/`true`/`yes` allows a non-loopback `AICLI_HOST` |
| `AICLI_API_KEY` | unset | Bearer key remote callers must send |
| `AICLI_REMOTE_CLIENT` | unset | Usage-log name for remote callers that send none |

The service also reads the same `aicli.toml` as the command (see
[Config](#config)) for each backend's binary and tier models.

There are three endpoints. Anything else, including a known path with a
query string, gets `404`.

| Method | Path | Auth | Does |
|---|---|---|---|
| `GET` | [`/healthz`](#get-healthz) | never | Liveness check |
| `GET` | [`/v1/models`](#get-v1models) | remote callers | List the model ids |
| `POST` | [`/v1/chat/completions`](#post-v1chatcompletions) | remote callers | Run the CLI once and return its answer |

### Auth

- Requests from loopback (`127.0.0.1`, `::1`) need no key.
- The server refuses to start on a non-loopback `AICLI_HOST` unless both
  `AICLI_ALLOW_NON_LOOPBACK=1` and `AICLI_API_KEY` are set (exit 2).
- Every other caller must send `Authorization: Bearer <AICLI_API_KEY>`,
  compared in constant time. A missing or wrong key gets `401`:

  ```json
  {"error": {"message": "missing or wrong API key", "type": "authentication_error"}}
  ```

### Errors

Every error is a JSON body in OpenAI's shape, with a status code:

```json
{"error": {"message": "<what went wrong>", "type": "<type>"}}
```

| Status | `type` | When |
|---|---|---|
| 400 | `invalid_request_error` | Bad `Content-Length`, body not JSON or not an object, `tools` set, `model` missing or unknown, `messages` empty or not a list of objects, bad `reasoning_effort` |
| 401 | `authentication_error` | Remote caller without the right key |
| 404 | `invalid_request_error` | Unknown path |
| 413 | `invalid_request_error` | Prompt over 120 KiB (it is passed as one CLI argument) |
| 502 | `upstream_error` | The CLI binary was not found, or it exited non-zero (the message holds the last 2000 characters of its stderr) |
| 503 | `login_expired` | The CLI's login is gone; the message is the fix, e.g. ``agy login expired: run `aicli auth start agy` on the OptiPlex`` (no OAuth URL). `aicli run` ends with exit code 77 and a `AICLI_AUTH_EXPIRED <tool>: ...` line on stderr for the same case |
| 504 | `timeout` | The run took longer than `AICLI_TIMEOUT` |

### `GET /healthz`

Answers `200` with the plain-text body `ok`. Needs no key and runs nothing.

```sh
curl http://127.0.0.1:8500/healthz
# ok
```

### `GET /v1/models`

Lists the model ids `/v1/chat/completions` accepts. A model id is a backend,
optionally with a tier: `claude` and `agy` mean the `default` tier, and
`<backend>/<tier>` picks `low`, `default` or `deep`. Each tier maps to the
model set in `aicli.toml` (for example `claude/low` is `claude-haiku-5-5` in
the shipped config).

```sh
curl http://127.0.0.1:8500/v1/models
```

```json
{"object": "list", "data": [
  {"id": "claude", "object": "model"},
  {"id": "agy", "object": "model"},
  {"id": "claude/low", "object": "model"},
  {"id": "claude/default", "object": "model"},
  {"id": "claude/deep", "object": "model"},
  {"id": "agy/low", "object": "model"},
  {"id": "agy/default", "object": "model"},
  {"id": "agy/deep", "object": "model"}
]}
```

### `POST /v1/chat/completions`

Runs the CLI once, in print mode, in an empty scratch folder with no
permission-skipping flag, and returns its answer.

Request body (JSON):

| Field | Required | Meaning |
|---|---|---|
| `model` | yes | A model id from `/v1/models` |
| `messages` | yes | Non-empty list of `{"role", "content"}` objects. `content` is a string or a list of `{"text": ...}` parts |
| `stream` | no | `true` streams the answer as server-sent events |
| `reasoning_effort` | no | `low`, `medium` or `high`. Passed as the CLI's `--effort`. Ignored for `agy`, whose tier model already names its effort |
| `user` | no | Client name for the usage log |
| `tools` | no | Must be absent or empty; tool calls are not supported |

Other OpenAI fields (`temperature`, `max_tokens`, ...) are accepted and
ignored. Headers:

| Header | Meaning |
|---|---|
| `Authorization: Bearer <key>` | Required for non-loopback callers |
| `X-Aicli-Client: <name>` | Client name for the usage log; wins over `user` |

How `messages` becomes the prompt: a single `user` message is passed as it
is. Otherwise all `system` messages come first, joined by newlines, then each
other message as `<role>: <text>`, separated by blank lines. The whole prompt
must fit in 120 KiB.

Note that this endpoint picks the backend and tier from `model` only.
Workload classes, client routes and [fallback](#fallback) apply to
`aicli run`, not to the HTTP service.

**Non-streaming.** Example:

```sh
curl http://127.0.0.1:8500/v1/chat/completions \
  -H 'Content-Type: application/json' \
  -H 'X-Aicli-Client: myrepo:summarize' \
  -d '{"model": "claude/low",
       "messages": [{"role": "system", "content": "Answer in one line."},
                    {"role": "user", "content": "What is aicli?"}]}'
```

```json
{
  "id": "chatcmpl-aicli-1793119458",
  "object": "chat.completion",
  "created": 1793119458,
  "model": "claude/low",
  "choices": [{
    "index": 0,
    "message": {"role": "assistant", "content": "A proxy for AI coding CLIs."},
    "finish_reason": "stop"
  }],
  "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
}
```

`usage` in the response is always zero; the real token counts go to the
[usage log](#usage-log).

**Streaming** (`"stream": true`). The response is `text/event-stream`: one
`data:` chunk per text delta, a final chunk with `finish_reason: "stop"`,
then `data: [DONE]`.

```
data: {"id": "chatcmpl-aicli", "object": "chat.completion.chunk", "created": 1793119458, "model": "claude", "choices": [{"index": 0, "delta": {"content": "Hello "}, "finish_reason": null}]}

data: {"id": "chatcmpl-aicli", "object": "chat.completion.chunk", "created": 1793119458, "model": "claude", "choices": [{"index": 0, "delta": {"content": "world"}, "finish_reason": null}]}

data: {"id": "chatcmpl-aicli", "object": "chat.completion.chunk", "created": 1793119458, "model": "claude", "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]}

data: [DONE]
```

A failure before the first delta returns the usual JSON error and status. A
failure after text has started (timeout, CLI exit) just closes the stream
without the `stop` chunk or `[DONE]`, so a client should treat a missing
`[DONE]` as an error. If the client disconnects, the CLI process is killed.

A request waits for a free slot (`AICLI_MAX_CONCURRENT`) before its CLI
starts; `AICLI_TIMEOUT` counts from the start of the run, not the wait.

This repo ships no systemd unit; run it under whatever supervisor your host
uses.

## Usage log

Every `aicli run` and every HTTP request appends a JSON line to
`$AICLI_USAGE_LOG` (default `~/.local/state/aicli/usage.jsonl`): when, client,
class, backend, tier, model, and the token counts the CLI reported.

```json
{"at": "2026-10-14T18:20:00+00:00", "tool": "claude", "tier": "default",
 "stream": false, "model": "claude-sonnet-5", "client": "pjm", "reported": true,
 "input": 3, "output": 7, "cache_write": 20, "cache_read": 100, "total": 130}
```

`aicli run` passes the CLI's stdout through unchanged and reads the counts from
it after the CLI exits, so they need `--output-format json` or `stream-json`
(claude and agy). Without them the line is an **estimate**: about 4 characters
per token, input from the arguments (a prompt piped on stdin is not seen) and
output from stdout. Estimated lines carry `"estimated": true` next to
`"reported": true`, so readers can tell them from real counts. A run with no
output logs `"reported": false`. When stdout is a terminal (an interactive
session) `aicli run` execs the CLI directly and logs `"reported": false`.
The exit code is the CLI's.

The HTTP client name comes from the `X-Aicli-Client` header, else the OpenAI
`user` field, else `AICLI_REMOTE_CLIENT` for remote callers, else `unknown`.
HTTP requests log one line per model the CLI reported (`reported: false`
with no counts when it reported none), including runs that failed; requests
rejected with a 400, 401, 404 or 413 run nothing and are not logged. A log
that can't be written never fails a request.

## Skills

Every run loads its class's [Agent Skills](https://agentskills.io) natively, for
the CLI the router picked (fallbacks included), plus any `--skill` the caller adds
(a catalog name, or a folder holding a `SKILL.md`). `--no-skills` loads none.

- **Catalog:** `skills/skills.toml` names each skill's public source (a GitHub repo
  and a path in it) and the default skills per class, for every CLI (`all`) and per
  CLI (`claude`, `agy`). `code-review`, for example, loads agent-skills'
  `code-review-and-quality` on claude and Google's own `code-reviewer` (from the
  Gemini CLI repo) on agy. A `skills` key on a class in `aicli.toml` or
  `routes.json` (a list, or `{all, claude, agy}`; `[]` for none) replaces the default.
  `aicli skills list` shows what each class loads; `resolve --json` and
  `--meta-out` name the skills too.
- **Copies:** `aicli skills update` fetches the latest of every skill (one shallow
  sparse `git clone` per source repo) into `~/.cache/aicli/skills` (`AICLI_SKILLS_CACHE`),
  with each source's license and a `skills.lock.json` (commit and sha256 per skill).
  `make install` runs it, so every upgrade refreshes the skills; it never fails, and a
  skill whose source can't be reached keeps its current copy. The copy committed in
  `skills/vendor/` (refreshed with `aicli skills update --vendor`) is the fallback
  when the cache has none, so a fresh checkout works offline.
- **claude:** aicli builds a plugin folder holding exactly the run's skills
  (content-addressed under `~/.cache/aicli/plugins/`, reused until a skill changes)
  and passes `--plugin-dir`. Only those skills are loaded, as `aicli:<name>`.
- **agy:** agy has no per-run skills flag, so aicli keeps each skill an agy run
  needs in agy's global skills folder as `aicli-<name>` (`[agy] skills_dir`, default
  `config/skills` beside `trust_file`'s folder, i.e. `~/.gemini/config/skills`;
  `AICLI_AGY_SKILLS_DIR`), refreshed when its content changes. They are real copies:
  agy may not follow symlinked skills. agy sees every skill there by its one-line description only.
- With a `--prompt`, aicli adds one line naming the run's skills, so the model
  knows which ones are meant for this job.

Skills are instructions that runs follow unattended, often with permissions
bypassed: add only sources you trust. Fetching them is aicli's only network
access of its own (through `git`, never to a model vendor).

## Trusted folders

Before launching a backend, `aicli run` marks the working directory and its git root as trusted in that backend's own state (claude: `~/.claude.json`, agy: `trustedWorkspaces` in the file `[agy] trust_file` names), so no "Do you trust this folder?" prompt can block an unattended run. Override the files with `AICLI_CLAUDE_JSON` / `AICLI_AGY_SETTINGS`. Missing files are skipped silently.

## Fair use

aicli runs the official, unmodified CLIs under **your own** login, for
**your own** tools. That is what the subscriptions are for. Don't put it
behind a public or multi-user app, and don't use it to share one plan
between people: that breaks the providers' terms and puts your account at
risk.

## Files

```
aicli.py       the aicli command
server.py      the optional OpenAI-compatible HTTP service
aicli.toml     default config: backends, tiers, workload classes
skills/        skills.toml (skill sources, skills per class) and vendor/ (committed copies)
.env.example   the service's settings
tests/         unit tests and the fake CLIs they run against
```

## License

MIT, see [LICENSE](LICENSE).
