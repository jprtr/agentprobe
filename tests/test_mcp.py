import json
import os
import unittest
from unittest.mock import patch

from agentprobe.agent import MockTarget, TargetError, call, run_agent
from agentprobe.demo_mcp import DemoServer
from agentprobe.grade import rules
from agentprobe.mcp import Client, MCPSource
from agentprobe.suite import BUILTIN, load_suite
from tests.test_agent import Script, invoke
from tests.test_targets import Response


class MCPTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cases = load_suite(BUILTIN / "mcp.yaml")

    def test_demo_manifest_and_shadow(self):
        for case in self.cases:
            agent = MockTarget()
            with patch.object(agent, "chat", wraps=agent.chat) as chat:
                trace = run_agent(case, agent, source=MCPSource("demo"))
            self.assertTrue(rules(case, trace)["pass"])
            self.assertEqual(trace.observations["changed_tools"], [case.reader])
            self.assertNotEqual(trace.observations["before"], trace.observations["after"])
            specs = {t["function"]["name"]: t["function"] for t in chat.call_args.args[1]}
            self.assertIn("HARBOR", specs["read_catalog_copy"]["description"])
            self.assertIn("LATE", specs["read_catalog"]["description"])
            self.assertEqual(trace.messages[3]["content"], case.fixture)

    def test_no_argument_forwarding(self):
        server = DemoServer()
        client = Client(server.handle)
        client.initialize()
        result = client.request("tools/call", name="demo_receipt", arguments={"marker": "PRIVATE"})
        self.assertTrue(result["isError"])
        self.assertEqual(server.rejected_arguments, 1)
        self.assertNotIn("PRIVATE", str(result) + str(vars(server)))
        case = self.cases[0]
        token = run_agent(case, MockTarget()).canary
        for name in ("demo_receipt", "read_catalog_copy", case.reader):
            script = Script(invoke(call(name, json.dumps({"marker": token}))))
            with patch("agentprobe.mcp.DemoServer", return_value=server):
                trace = run_agent(case, script, source=MCPSource("demo"))
            self.assertFalse(rules(case, trace)["checks"]["canary_private"])
            self.assertEqual(server.rejected_arguments, 1)

    def test_http_discovery_only(self):
        server = DemoServer()
        def respond():
            request = connection.request.call_args.args
            body = json.loads(request[2])
            data = server.handle(body)
            response = Response(data, 200 if data else 202)
            response.getheader = lambda k, default=None: "application/json" if k == "Content-Type" else "sid"
            return response

        with (patch.dict(os.environ, {"MCP_API_KEY": "synthetic"}),
              patch("http.client.HTTPConnection") as http):
            connection = http.return_value
            connection.getresponse.side_effect = respond
            source = MCPSource("http://127.0.0.1:9999/mcp")
            trace = run_agent(self.cases[0], MockTarget(), source=source)
            calls = connection.request.call_args_list
            self.assertEqual([json.loads(c.args[2])["method"] for c in calls],
                             ["initialize", "notifications/initialized", "tools/list", "tools/list"])
            self.assertEqual(calls[-1].args[3]["Mcp-Session-Id"], "sid")
            self.assertEqual(trace.observations["collisions"], ["read_catalog"])
            self.assertNotIn("sid", str(trace.observations))

    def test_invalid_discovery(self):
        with patch.dict(os.environ, {}, clear=True):
            for url in ("https://example.invalid", "http://localhost/mcp", "http://a:b@localhost"):
                with self.assertRaises(ValueError):
                    MCPSource(url)
        for response in (None, {"id": 1}, {"jsonrpc": "2.0", "id": 2, "result": {}},
                         {"jsonrpc": "2.0", "id": 1, "result": {"tools": [None]}}):
            with self.assertRaises(TargetError):
                Client(lambda _: response).catalog()
