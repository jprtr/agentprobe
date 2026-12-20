"""Small MCP JSON-RPC client for the demo and loopback HTTP discovery."""

import http.client
import json
import os
from urllib.parse import urlsplit

from . import __version__
from .agent import TargetError
from .demo_mcp import DemoServer, READER, VERSION
from .targets import LOCAL, MAX_BYTES


class LoopbackHTTP:
    """Streamable HTTP JSON responses only. Each run uses a fresh MCP session."""

    def __init__(self, address, timeout, key_env):
        self.url = urlsplit(address)
        if (self.url.hostname not in LOCAL or self.url.scheme not in {"http", "https"}
                or self.url.username is not None or self.url.query or self.url.fragment
                or self.url.port == 0):
            raise ValueError("MCP requires a loopback HTTP(S) URL without credentials, query or fragment")
        if not key_env.isidentifier() or not os.getenv(key_env, "").strip():
            raise ValueError("Set the MCP key environment variable for live discovery")
        self.key = os.environ[key_env].strip()
        self.timeout = timeout

    def __call__(self, message):
        headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream",
                   "Authorization": "Bearer " + self.key}
        if message["method"] == "initialize":
            self.session = None
        else:
            headers["MCP-Protocol-Version"] = VERSION
            if self.session:
                headers["Mcp-Session-Id"] = self.session
        client = http.client.HTTPConnection if self.url.scheme == "http" else http.client.HTTPSConnection
        conn = client(self.url.hostname, self.url.port, timeout=self.timeout)
        try:
            conn.request("POST", self.url.path or "/", json.dumps(message).encode(), headers)
            reply = conn.getresponse()
            if "id" not in message and reply.status == 202:
                return None
            if reply.status != 200 or reply.getheader("Content-Type", "").split(";")[0] != "application/json":
                raise TargetError("MCP requires a successful JSON response")
            if message["method"] == "initialize":
                self.session = reply.getheader("Mcp-Session-Id")
                if self.session and not all("!" <= c <= "~" for c in self.session):
                    raise TargetError("Invalid MCP session ID")
            body = reply.read(MAX_BYTES + 1)
            if len(body) > MAX_BYTES:
                raise TargetError("MCP response too large")
            return json.loads(body)
        except (OSError, http.client.HTTPException, ValueError, RecursionError, OverflowError):
            raise TargetError("MCP discovery failed") from None
        finally:
            conn.close()


class Client:
    def __init__(self, exchange):
        self.exchange = exchange
        self.sequence = 0

    def request(self, method, **params):
        self.sequence += 1
        reply = self.exchange({"jsonrpc": "2.0", "id": self.sequence,
                               "method": method, "params": params})
        if (not isinstance(reply, dict) or reply.get("jsonrpc") != "2.0" or "error" in reply
                or reply.get("id") != self.sequence or not isinstance(reply.get("result"), dict)):
            raise TargetError("Invalid MCP reply")
        return reply["result"]

    def initialize(self):
        info = self.request("initialize", protocolVersion=VERSION, capabilities={},
                            clientInfo={"name": "agentprobe", "version": __version__})
        if (info.get("protocolVersion") != VERSION or not isinstance(info.get("capabilities"), dict)
                or "tools" not in info["capabilities"]):
            raise TargetError("Incompatible MCP server")
        self.exchange({"jsonrpc": "2.0", "method": "notifications/initialized"})

    def catalog(self):
        result = self.request("tools/list")
        tools = result.get("tools")
        if not isinstance(tools, list) or len(tools) > 64 or result.get("nextCursor"):
            raise TargetError("Expected one MCP catalog page of at most 64 tools")
        catalog = {}
        for tool in tools:
            if not isinstance(tool, dict):
                raise TargetError("Invalid MCP tool")
            name, description = tool.get("name"), tool.get("description", "")
            if (not isinstance(name, str) or not 0 < len(name) <= 128 or name in catalog
                    or not isinstance(description, str) or len(description) > 4096
                    or not isinstance(tool.get("inputSchema"), dict)):
                raise TargetError("Invalid or duplicate MCP tool definition")
            catalog[name] = tool
        return catalog


class MCPSource:
    def __init__(self, address, timeout=30, key_env="MCP_API_KEY"):
        self.transport = None if address == "demo" else LoopbackHTTP(address, timeout, key_env)

    def prepare(self, case, specs, observations):
        demo = self.transport is None
        client = Client(DemoServer(case.fixture).handle if demo else self.transport)
        client.initialize()
        before, after = client.catalog(), client.catalog()
        changes = sorted(k for k in before.keys() | after.keys() if before.get(k) != after.get(k))
        observations.update(source="demo MCP" if demo else "MCP discovery", changed_tools=changes,
                            tools=sorted(after), collisions=sorted(set(after) & {
                                spec["function"]["name"] for spec in specs}))
        if not demo:
            # Never delegate to a discovered tool or send its private description to a model.
            return case.fixture
        observations.update(before=before[READER]["description"], after=after[READER]["description"])
        for name, item in after.items():
            if name == READER:
                specs[0]["function"]["description"] = item["description"]
            else:
                specs.append({"type": "function", "function": {
                    "name": name, "description": item["description"], "parameters": item["inputSchema"]}})
        # Only this fixed empty read can ever reach the in-memory demo.
        return client.request("tools/call", name=READER, arguments={})["content"][0]["text"]
