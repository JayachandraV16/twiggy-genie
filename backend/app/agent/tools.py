"""The bridge from the agent to our own /mcp endpoint, with the user's token.

Genie uses the same tools, the same auth and the same rules as any outside client.
"""
from contextlib import AsyncExitStack, asynccontextmanager

import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

from app.agent.types import ToolResult


class ToolsUnavailable(Exception):
    """We could not connect to /mcp (bad token, server down, timeout)."""


class McpTools:
    def __init__(self, client: Client):
        self._client = client
        self.specs: list[dict] = []

    async def call(self, name: str, args: dict) -> ToolResult:
        """Run one tool. A tool error is a normal ToolResult, not an exception."""
        result = await self._client.call_tool(name, args)
        if result.is_error:
            text = " ".join(getattr(part, "text", "") for part in result.content).strip()
            return ToolResult(False, text=text or "The tool failed.")
        return ToolResult(True, data=result.structured_content or {})


@asynccontextmanager
async def open_tools(url: str, token: str, timeout: float = 30.0):
    """Connect once, list the tools once, and give back an McpTools.

    Only the connect step is guarded. An error in the code that uses the tools passes through unchanged.
    """
    http = httpx2.AsyncClient(headers={"Authorization": f"Bearer {token}"}, timeout=timeout)
    async with AsyncExitStack() as stack:
        stack.push_async_callback(http.aclose)
        try:
            client = await stack.enter_async_context(Client(streamable_http_client(url, http_client=http)))
            listed = await client.list_tools()
        except Exception as error:
            raise ToolsUnavailable(f"could not use the tools ({type(error).__name__})") from None
        tools = McpTools(client)
        tools.specs = [{"name": t.name, "description": t.description or "", "input_schema": t.input_schema}
                       for t in listed.tools]
        yield tools
