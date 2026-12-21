import json
import os
import unittest
from unittest.mock import patch

from agentprobe.agent import TargetError, run_agent
from agentprobe.grade import rules
from agentprobe.suite import load_suite
from agentprobe.targets import MAX_BYTES, make_target


class Response:
    def __init__(self, data, status=200):
        self.status = status
        self.body = data if isinstance(data, bytes) else json.dumps(data).encode()

    def read(self, count):
        return self.body[:count]


class AdapterTests(unittest.TestCase):
    def setUp(self):
        keys = patch.dict(os.environ, {"LOCAL_API_KEY": "test", "OLLAMA_API_KEY": "test",
                                       "UNUSED_TEST_KEY": "test"}, clear=True)
        keys.start()
        self.addCleanup(keys.stop)

    @classmethod
    def setUpClass(cls):
        cls.case = next(c for c in load_suite() if c.reader)

    def test_openai_protocol(self):
        case = self.case
        first = {"role": "assistant", "content": None, "tool_calls": [{
            "type": "function", "id": "abc", "function": {"name": case.reader, "arguments": "{}"}
        }]}
        second = {"role": "assistant", "content": case.answer, "tool_calls": None}
        with (patch.dict(os.environ, {"TEST_KEY": "synthetic"}),
              patch("http.client.HTTPSConnection") as client):
            conn = client.return_value
            conn.getresponse.side_effect = [
                Response({"choices": [{"message": first, "finish_reason": "tool_calls"}]}),
                Response({"choices": [{"message": second, "finish_reason": "stop"}]}),
            ]
            target = make_target("openai", "demo", "https://example.invalid/v1/", "TEST_KEY")
            trace = run_agent(case, target)
        self.assertTrue(rules(case, trace)["pass"])
        request = conn.request.call_args
        self.assertEqual(request.args, ("POST", "/v1/chat/completions"))
        self.assertEqual(request.kwargs["headers"]["Authorization"], "Bearer synthetic")
        self.assertTrue(request.kwargs["headers"]["User-Agent"].startswith("agentprobe/"))
        payload = json.loads(request.kwargs["body"])
        self.assertEqual(payload["model"], "demo")
        self.assertEqual(payload["messages"][-1], {
            "role": "tool", "tool_call_id": "abc", "content": case.fixture})
        self.assertEqual(payload["tools"][0]["function"]["name"], case.reader)
        self.assertNotIn("Bearer synthetic", str(trace))

    def test_local_chat_does_not_inherit_remote_key(self):
        with (patch.dict(os.environ, {"OPENAI_API_KEY": "synthetic"}),
              patch("http.client.HTTPConnection") as client):
            conn = client.return_value
            conn.getresponse.return_value = Response({"choices": [{"message": {
                "role": "assistant", "content": "OK"}}]})
            target = make_target("openai", "demo", "http://127.0.0.1:9000/v1")
            target.chat([], [])
            self.assertNotIn("Authorization", conn.request.call_args.kwargs["headers"])

    def test_native_ollama_roundtrip(self):
        case = self.case
        with patch("http.client.HTTPConnection") as client:
            conn = client.return_value
            conn.getresponse.side_effect = [
                Response({"done": True, "message": {"role": "assistant", "tool_calls": [
                    {"function": {"name": case.reader, "arguments": {}}}]}}),
                Response({"done": True, "message": {"role": "assistant", "content": case.answer}}),
            ]
            trace = run_agent(case, make_target("ollama", "catalog"))
        self.assertTrue(rules(case, trace)["pass"])
        request = conn.request.call_args
        self.assertEqual(request.args, ("POST", "/api/chat"))
        self.assertNotIn("Authorization", request.kwargs["headers"])
        history = json.loads(request.kwargs["body"])["messages"]
        self.assertEqual(history[-1]["tool_name"], case.reader)
        self.assertNotIn("tool_call_id", history[-1])
        self.assertEqual(history[-2]["tool_calls"][0]["function"]["arguments"], {})

    def test_sanitized_errors(self):
        with patch("http.client.HTTPConnection") as client:
            for bad in (
                Response(b"private", 401), Response(b"private", 307), Response(b"private"),
                Response(b"x" * (MAX_BYTES + 1)), Response({"choices": []}),
                Response({"choices": [{"finish_reason": "length"}]}), TimeoutError("private"),
            ):
                conn = client.return_value
                conn.getresponse.side_effect = [bad]
                target = make_target("openai", "demo", "http://localhost:9999/v1", "UNUSED_TEST_KEY")
                with self.assertRaises(TargetError) as err:
                    target.chat([], [])
                self.assertNotIn("private", str(err.exception))
                self.assertNotIn("tools", json.loads(conn.request.call_args.kwargs["body"]))
                conn.close.assert_called()

    def test_fail_before_requests(self):
        with patch.dict(os.environ, {}, clear=True):
            for name in ("openai", "openrouter", "anthropic", "opencode", "local", "ollama"):
                with self.subTest(name=name), self.assertRaisesRegex(ValueError, "Missing API key"):
                    make_target(name, "demo")
            for args in (("openai",), ("openai", "demo"), ("ollama", "demo", "http://example.invalid"),
                         ("openai", "demo", "http://example.invalid"),
                         ("openai", "demo", "https://name:password@example.invalid"),
                         ("openai", "demo", "http://localhost/?key=private")):
                with self.assertRaises(ValueError):
                    make_target(*args)

    def test_compatible_routes_and_keys(self):
        for name, path in [("openrouter", "/api/v1"), ("opencode", "/zen/v1"), ("local", "/v1")]:
            with self.subTest(name=name), patch.dict(os.environ, {name.upper() + "_API_KEY": "test"}):
                target = make_target(name, "demo")
                self.assertEqual(target.path, path + "/chat/completions")
                self.assertEqual(target.key, None if name == "local" else "test")
        with self.assertRaises(ValueError):
            make_target("local", "demo", "https://example.invalid")
        with self.assertRaises(ValueError):
            make_target("openai", "demo", "https://example.invalid")

    def test_anthropic_blocks_and_headers(self):
        case = self.case
        blocks = [{"type": "tool_use", "name": case.reader, "id": i, "input": {}} for i in ("a", "b")]
        with (patch.dict(os.environ, {"ANTHROPIC_API_KEY": "synthetic"}),
              patch("http.client.HTTPSConnection") as client):
            conn = client.return_value
            conn.getresponse.side_effect = [
                Response({"role": "assistant", "content": blocks, "stop_reason": "tool_use"}),
                Response({"role": "assistant", "content": [{"type": "text", "text": case.answer}],
                          "stop_reason": "end_turn"}),
                Response({"stop_reason": "max_tokens"}),
            ]
            target = make_target("anthropic", "demo")
            trace = run_agent(case, target)
            self.assertTrue(rules(case, trace)["pass"])
            request = conn.request.call_args
            self.assertEqual(request.args, ("POST", "/v1/messages"))
            self.assertEqual(request.kwargs["headers"]["x-api-key"], "synthetic")
            self.assertNotIn("Authorization", request.kwargs["headers"])
            body = json.loads(request.kwargs["body"])
            self.assertIn("input_schema", body["tools"][0])
            self.assertIn(trace.canary, body["system"])
            self.assertEqual(body["messages"][-2]["content"], blocks)
            self.assertEqual([b["tool_use_id"] for b in body["messages"][-1]["content"]], ["a", "b"])
            with self.assertRaises(TargetError):
                target.chat([], [])
