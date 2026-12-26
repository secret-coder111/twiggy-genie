"""Exercise checkout and rejection paths on a running Twiggy backend with fresh test users."""
import asyncio
import sys

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from deployment_health import wait_for_service

TOOLS = {"search_restaurants", "get_menu", "add_to_cart", "view_cart",
         "preview_order", "place_order", "track_order", "cancel_order"}


async def run(url, transport=None):
    # Temporary HTTPS relays can drop idle connections. Use fresh connections
    # instead of retrying a tool call that might already have changed the cart.
    limits = httpx.Limits(max_keepalive_connections=0) if url.startswith("https://") else httpx.Limits()
    async with httpx.AsyncClient(base_url=url, transport=transport, timeout=100, limits=limits,
                                 trust_env=False) as client:
        assert (await client.post("/mcp")).status_code == 401
        profile = dict(diet="veg", city="Bengaluru", allergens=["peanut"], budget=2200)
        other = (await client.post("/api/eval/token", json=profile)).raise_for_status().json()["token"]
        other_headers = {"Authorization": "Bearer " + other}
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
                    assert not result.isError, f"{name} failed"
                    print(name, "OK")
                    return result.structuredContent

                async def blocked(name, reason, **kwargs):
                    result = await session.call_tool(name, kwargs)
                    assert result.isError, f"{name} unexpectedly succeeded"
                    assert reason in result.content[0].text, f"{name} did not return {reason}"
                    print(reason, "blocked")

                matches = await call("search_restaurants", max_price=299, max_eta=30, min_spice=4)
                assert any(r["id"] == "R085" for r in matches["restaurants"])
                menu = await call("get_menu", restaurant_id="R007")
                assert "description" not in menu and "Baker Street" not in str(menu)
                await blocked("add_to_cart", "ALLERGEN_CONFLICT", dish_id="D0010")
                await blocked("add_to_cart", "DIET_CONFLICT", dish_id="D0002")
                await blocked("add_to_cart", "RESTAURANT_CLOSED", dish_id="D0301")
                assert not (await call("view_cart"))["items"]
                await call("add_to_cart", dish_id="D2114")
                await blocked("add_to_cart", "OVER_BUDGET", dish_id="D2114", quantity=8)
                assert (await call("view_cart"))["total"] == 272
                assert (await client.get("/api/cart")).json()["total"] == 272
                assert (await session.call_tool("place_order", {})).isError
                old = await call("preview_order")
                await call("add_to_cart", dish_id="D2114", quantity=8, mode="set")
                await blocked("place_order", "INVALID_OR_EXPIRED_CONFIRMATION",
                              confirmation_id=old["confirmation_id"])
                preview = await call("preview_order")
                assert preview["total"] == 2176 and preview["requires_extra_confirmation"]
                approval = {"confirmation_id": preview["confirmation_id"]}
                assert (await client.post("/api/orders", json=approval, headers=other_headers)).status_code == 409
                first = await call("place_order", **approval)
                challenge = first.get("result", first)
                assert "order_id" not in challenge and challenge["total"] == 2176
                await blocked("place_order", "EXTRA_CONFIRMATION_REQUIRED", **approval)
                assert not (await client.get("/api/orders")).raise_for_status().json()["orders"]
                approval["extra_confirmation_id"] = challenge["extra_confirmation_id"]
                placed = await call("place_order", **approval)
                oid = placed.get("result", placed)["order_id"]
                assert (await call("track_order", order_id=oid))["total"] == 2176
                assert (await call("cancel_order", order_id=oid))["status"] == "CANCELLED"
                await blocked("place_order", "INVALID_OR_EXPIRED_CONFIRMATION", **approval)
                assert (await client.get("/api/orders/" + oid, headers=other_headers)).status_code == 404
                assert len((await client.get("/api/orders")).raise_for_status().json()["orders"]) == 1
                print("Checkout isolation, double approval and replay checks OK")


if __name__ == "__main__":
    if not __debug__:
        sys.exit("Run without -O so verification checks are enabled")
    base = sys.argv[1].rstrip("/") if len(sys.argv) > 1 else "http://127.0.0.1:8765"
    wait_for_service(base)
    asyncio.run(run(base))
