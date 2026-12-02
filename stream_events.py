"""Normalizes `claude`/`agy` `--output-format stream-json` lines into one
tool-neutral event shape.

Both server.py's OpenAI-compatible SSE endpoint and any external caller that
runs `aicli run ... --output-format stream-json` itself need the same
translation: real text deltas separated from the noise, plus a human-readable
hint ("Reasoning...", "Calling tool: X") for the events that are not text but
still prove the run is alive. Kept dependency-free (stdlib only, no imports
from the rest of aicli) so a service in another repo can vendor this one file
without pulling in aicli's CLI/auth code - see AGENTS.md "Streaming chat UIs
built on `aicli run`".
"""
import json


class StreamEventParser:
    """Stateful per-run parser: feed it every raw line in order.

    `feed(line)` returns a list of zero or more normalized events:
      {"kind": "text", "text": str}       - append to the visible reply
      {"kind": "hint", "message": str}    - still working; nothing to append
      {"kind": "result", "event": dict}   - the run's final event, raw
        (token usage, duration, etc. live wherever the backend put them)

    The parser tracks whether any text has been emitted yet, because both
    backends only fall back to the terminal "result" event's bundled text
    when no incremental delta arrived first.
    """

    def __init__(self, fmt):
        if fmt not in ("claude", "agy"):
            raise ValueError(f"unknown stream format: {fmt!r}")
        self.fmt = fmt
        self.emitted = False

    def feed(self, line):
        line = line.strip()
        if not line or not line.startswith("{"):
            return []
        try:
            evt = json.loads(line)
        except ValueError:
            return []
        if not isinstance(evt, dict):
            return []
        return self._feed_claude(evt) if self.fmt == "claude" else self._feed_agy(evt)

    def _text(self, text):
        if not text:
            return []
        self.emitted = True
        return [{"kind": "text", "text": text}]

    @staticmethod
    def _hint(message):
        return [{"kind": "hint", "message": message}]

    def _feed_claude(self, evt):
        etype = evt.get("type")
        if etype == "system" and evt.get("subtype") == "init":
            return self._hint(f"Session started ({len(evt.get('tools') or [])} tools active)")
        if etype == "stream_event":
            inner = evt.get("event") or {}
            if inner.get("type") == "content_block_delta":
                delta = inner.get("delta") or {}
                if delta.get("type") == "text_delta" and delta.get("text"):
                    return self._text(delta["text"])
                if delta.get("type") == "thinking_delta":
                    return self._hint("Reasoning…")
            return []
        if etype == "assistant":
            out = []
            for block in (evt.get("message") or {}).get("content") or []:
                btype = block.get("type")
                if btype == "text" and block.get("text"):
                    out.extend(self._text(block["text"]))
                elif btype == "thinking" and block.get("thinking"):
                    out.extend(self._hint("Reasoning…"))
                elif btype == "tool_use":
                    out.extend(self._hint(f"Calling tool: {block.get('name', 'tool')}"))
            return out
        if etype == "result":
            out = [{"kind": "result", "event": evt}]
            if not self.emitted and evt.get("result"):
                out.extend(self._text(evt["result"]))
            return out
        if etype in ("progress", "rate_limit_event", "user"):
            return self._hint("Working…")
        return []

    def _feed_agy(self, evt):
        etype = evt.get("event")
        if etype == "init":
            cid = (evt.get("conversation_id") or "")[:8]
            return self._hint(f"Session started ({cid})" if cid else "Session started")
        if etype == "step_update":
            step = evt.get("step_update") or {}
            delta = step.get("text_delta")
            if delta:
                return self._text(delta)
            if step.get("thinking_delta"):
                return self._hint("Reasoning…")
            step_type = step.get("step_type", "")
            if step_type in ("tool_use", "tool_call") or "tool_call" in step:
                tname = step.get("tool_name") or (step.get("tool_call") or {}).get("name", "tool")
                return self._hint(f"Calling tool: {tname}")
            if step.get("state") == "ACTIVE":
                return self._hint("Analyzing…")
            return []
        if etype == "result":
            out = [{"kind": "result", "event": evt}]
            res = evt.get("result") or {}
            if not self.emitted and res.get("response"):
                out.extend(self._text(res["response"]))
            return out
        return []
