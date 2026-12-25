"""Run against a running local or deployed Twiggy backend using a new evaluation account."""
import asyncio
import sys

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

TOOLS = {"search_restaurants", "get_menu", "add_to_cart", "view_cart",
         "preview_order", "place_order", "track_order", "cancel_order"}


async def run(url, transport=None):
    # Temporary HTTPS relays can drop idle connections. Use fresh connections
    # instead of retrying a tool call that might already have changed the cart.
    limits = httpx.Limits(max_keepalive_connections=0) if url.startswith("https://") else httpx.Limits()
    async with httpx.AsyncClient(base_url=url, transport=transport, timeout=30, limits=limits,
                                 trust_env=False) as client:
        assert (await client.post("/mcp")).status_code == 401
        profile = dict(diet="veg", city="Bengaluru", allergens=["peanut"], budget=500)
        token = (await client.post("/api/eval/token", json=profile)).raise_for_status().json()["token"]
        client.headers["Authorization"] = "Bearer " + token
        async with streamable_http_client(url + "/mcp", http_client=client) as (read, write, _):
            async with ClientSession(read, write) as session:
                await session.initialize()
                tools = (await session.list_tools()).tools
                assert TOOLS.issubset(t.name for t in tools)
                assert all(t.inputSchema and t.outputSchema for t in tools)

                async def call(name, **kwargs):
                    result = await session.call_tool(name, kwargs)
                    assert not result.isError, result.content
                    print(name, "OK")
                    return result.structuredContent

                matches = await call("search_restaurants", max_price=299, max_eta=30, min_spice=4)
                assert any(r["id"] == "R085" for r in matches["restaurants"])
                await call("get_menu", restaurant_id="R085")
                assert (await session.call_tool("add_to_cart", {"dish_id": "D0010"})).isError
                await call("add_to_cart", dish_id="D2114")
                assert (await call("view_cart"))["total"] == 272
                assert (await client.get("/api/cart")).json()["total"] == 272
                assert (await session.call_tool("place_order", {})).isError
                preview = await call("preview_order")
                placed = await call("place_order", confirmation_id=preview["confirmation_id"])
                oid = placed.get("result", placed)["order_id"]
                await call("track_order", order_id=oid)
                assert (await call("cancel_order", order_id=oid))["status"] == "CANCELLED"


if __name__ == "__main__":
    asyncio.run(run(sys.argv[1].rstrip("/") if len(sys.argv) > 1 else "http://127.0.0.1:8765"))
