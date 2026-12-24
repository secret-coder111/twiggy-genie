"""Use the same authenticated Streamable HTTP route as an external client."""
from contextlib import asynccontextmanager

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client


class Rejected(Exception):
    pass


@asynccontextmanager
async def connect(app, authorization, emit):
    # Fixed in-process URL keeps bearer credentials away from user-controlled hosts.
    url = "http://localhost/mcp"
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), timeout=20,
                                 headers={"Authorization": authorization}, trust_env=False) as http:
        async with streamable_http_client(url, http_client=http) as (read, write, _):
            async with ClientSession(read, write) as session:
                await session.initialize()
                tools = {tool.name for tool in (await session.list_tools()).tools}

                async def call(name, **args):
                    if name not in tools:
                        raise Rejected("Unavailable tool")
                    result = await session.call_tool(name, args)
                    emit({"type": "tool", "name": name, "ok": not result.isError})
                    if result.isError:
                        raise Rejected(getattr(result.content[0], "text", "") if result.content else "")
                    data = result.structuredContent
                    return data.get("result", data)

                yield call
