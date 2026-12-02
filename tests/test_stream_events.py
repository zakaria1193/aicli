"""Unit tests for stream_events.StreamEventParser - no CLI, no server."""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from stream_events import StreamEventParser  # noqa: E402


def line(obj):
    return json.dumps(obj)


class BadInputTests(unittest.TestCase):
    def test_blank_and_non_json_lines_are_ignored(self):
        p = StreamEventParser("claude")
        self.assertEqual(p.feed(""), [])
        self.assertEqual(p.feed("   "), [])
        self.assertEqual(p.feed("not json"), [])
        self.assertEqual(p.feed("[1, 2]"), [])  # valid JSON, not an object

    def test_unknown_format_raises(self):
        with self.assertRaises(ValueError):
            StreamEventParser("codex")


class ClaudeTests(unittest.TestCase):
    def test_text_deltas_from_assistant_blocks(self):
        p = StreamEventParser("claude")
        events = p.feed(line({"type": "assistant", "message": {"content": [
            {"type": "text", "text": "Hello "},
        ]}}))
        self.assertEqual(events, [{"kind": "text", "text": "Hello "}])

    def test_thinking_block_is_a_hint_not_text(self):
        p = StreamEventParser("claude")
        events = p.feed(line({"type": "assistant", "message": {"content": [
            {"type": "thinking", "thinking": "considering options"},
        ]}}))
        self.assertEqual(events, [{"kind": "hint", "message": "Reasoning…"}])

    def test_tool_use_block_names_the_tool(self):
        p = StreamEventParser("claude")
        events = p.feed(line({"type": "assistant", "message": {"content": [
            {"type": "tool_use", "name": "bash"},
        ]}}))
        self.assertEqual(events, [{"kind": "hint", "message": "Calling tool: bash"}])

    def test_stream_event_text_delta(self):
        p = StreamEventParser("claude")
        events = p.feed(line({"type": "stream_event", "event": {
            "type": "content_block_delta",
            "delta": {"type": "text_delta", "text": "partial"},
        }}))
        self.assertEqual(events, [{"kind": "text", "text": "partial"}])

    def test_stream_event_thinking_delta_is_a_hint(self):
        p = StreamEventParser("claude")
        events = p.feed(line({"type": "stream_event", "event": {
            "type": "content_block_delta",
            "delta": {"type": "thinking_delta", "thinking": "..."},
        }}))
        self.assertEqual(events, [{"kind": "hint", "message": "Reasoning…"}])

    def test_result_event_is_returned_raw_alongside_fallback_text(self):
        p = StreamEventParser("claude")
        evt = {"type": "result", "result": "final answer", "usage": {"output_tokens": 2}}
        events = p.feed(line(evt))
        self.assertEqual(events, [
            {"kind": "result", "event": evt},
            {"kind": "text", "text": "final answer"},
        ])

    def test_result_event_has_no_fallback_text_once_deltas_arrived(self):
        p = StreamEventParser("claude")
        p.feed(line({"type": "assistant", "message": {"content": [{"type": "text", "text": "hi"}]}}))
        evt = {"type": "result", "result": "hi"}
        events = p.feed(line(evt))
        self.assertEqual(events, [{"kind": "result", "event": evt}])

    def test_system_init_is_a_hint(self):
        p = StreamEventParser("claude")
        events = p.feed(line({"type": "system", "subtype": "init", "tools": ["a", "b"]}))
        self.assertEqual(events, [{"kind": "hint", "message": "Session started (2 tools active)"}])


class AgyTests(unittest.TestCase):
    def test_text_delta(self):
        p = StreamEventParser("agy")
        events = p.feed(line({"event": "step_update", "step_update": {"text_delta": "Hello "}}))
        self.assertEqual(events, [{"kind": "text", "text": "Hello "}])

    def test_thinking_delta_is_a_hint(self):
        p = StreamEventParser("agy")
        events = p.feed(line({"event": "step_update", "step_update": {"thinking_delta": "hmm"}}))
        self.assertEqual(events, [{"kind": "hint", "message": "Reasoning…"}])

    def test_tool_call_names_the_tool(self):
        p = StreamEventParser("agy")
        events = p.feed(line({"event": "step_update", "step_update": {
            "step_type": "tool_use", "tool_name": "web_search",
        }}))
        self.assertEqual(events, [{"kind": "hint", "message": "Calling tool: web_search"}])

    def test_active_state_with_no_delta_is_analyzing_hint(self):
        p = StreamEventParser("agy")
        events = p.feed(line({"event": "step_update", "step_update": {"state": "ACTIVE"}}))
        self.assertEqual(events, [{"kind": "hint", "message": "Analyzing…"}])

    def test_result_event_fallback_text(self):
        p = StreamEventParser("agy")
        evt = {"event": "result", "result": {"response": "final"}}
        events = p.feed(line(evt))
        self.assertEqual(events, [
            {"kind": "result", "event": evt},
            {"kind": "text", "text": "final"},
        ])

    def test_init_event_is_a_hint(self):
        p = StreamEventParser("agy")
        events = p.feed(line({"event": "init", "conversation_id": "abc12345xyz"}))
        self.assertEqual(events, [{"kind": "hint", "message": "Session started (abc12345)"}])


if __name__ == "__main__":
    unittest.main()
