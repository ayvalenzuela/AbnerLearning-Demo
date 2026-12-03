"""A synchronous handle on an in-process MCP client session.

The agent loop (common/agent.py) calls plain Python functions, but the MCP client is async. This bridge runs one
`mcp.client.Client` session on its own event loop in a background thread and lets the agent's tool handlers call
`bridge.call(name, args)`. Every tool call is a real MCP `tools/call` round trip to pms_mcp_server.py.
"""
from __future__ import annotations

import asyncio
import json
import threading


def tool_result(r):
    """Read an MCP CallToolResult: structured content if the server sent it, else the JSON text blocks."""
    if r.structured_content is not None:
        return r.structured_content.get("result", r.structured_content)
    parts = [json.loads(c.text) for c in r.content if c.type == "text"]
    return parts[0] if len(parts) == 1 else parts


class McpBridge:
    def __init__(self, server):
        self._loop = asyncio.new_event_loop()
        self._ready = threading.Event()
        self._error: BaseException | None = None
        self._thread = threading.Thread(target=self._run, args=(server,), daemon=True)
        self._thread.start()
        self._ready.wait(30)
        if self._error:
            raise self._error

    def _run(self, server):
        asyncio.set_event_loop(self._loop)
        try:
            self._loop.run_until_complete(self._main(server))
        except BaseException as e:  # surface start-up errors to the caller
            self._error = e
            self._ready.set()

    async def _main(self, server):
        from mcp.client import Client
        self._stop = asyncio.Event()
        async with Client(server) as client:
            self._client = client
            self.tools = (await client.list_tools()).tools
            self._ready.set()
            await self._stop.wait()

    def tool_defs(self) -> list[dict]:
        """MCP tool listing -> Claude Messages API tool definitions."""
        return [{"name": t.name, "description": t.description or "", "input_schema": t.input_schema} for t in self.tools]

    def call(self, name: str, args: dict):
        fut = asyncio.run_coroutine_threadsafe(self._client.call_tool(name, args), self._loop)
        return tool_result(fut.result(timeout=60))

    def close(self):
        self._loop.call_soon_threadsafe(self._stop.set)
        self._thread.join(10)
