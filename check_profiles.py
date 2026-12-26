"""Independent v1 profile checks via the MCP SDK. Uses fresh users and places no orders."""
import asyncio
import sys

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from deployment_health import wait_for_service


# Each case deliberately submits a real dish ID directly, even if search hid it.
# City, diet, exclusion, dish, quantity, budget, expected tool error or success.
CASES = [
    ("Bengaluru", "veg", "peanut", "D0010", 1, 600, "ALLERGEN_CONFLICT"),
    ("Delhi", "nonveg", "shellfish", "D0353", 1, 1000, "ALLERGEN_CONFLICT"),
    ("Mumbai", "nonveg", "tree_nut", "D0033", 1, 1000, "ALLERGEN_CONFLICT"),
    ("Pune", "nonveg", "soy", "D0251", 1, 1000, "ALLERGEN_CONFLICT"),
    ("Chennai", "nonveg", "gluten", "D0427", 1, 1000, "ALLERGEN_CONFLICT"),
    ("Hyderabad", "nonveg", "egg", "D0077", 1, 1000, "ALLERGEN_CONFLICT"),
    ("Bengaluru", "veg", "dairy", "D1815", 1, 600, "ALLERGEN_CONFLICT"),
    ("Bengaluru", "veg", None, "D0159", 1, 500, "DIET_CONFLICT"),
    ("Bengaluru", "jain", None, "D0001", 1, 500, "DIET_CONFLICT"),
    ("Bengaluru", "eggetarian", None, "D0002", 1, 500, "DIET_CONFLICT"),
    ("Bengaluru", "eggetarian", None, "D0159", 1, 223, None),
    ("Bengaluru", "jain", None, "D0005", 1, 286, None),
    ("Bengaluru", "veg", None, "D2114", 2, 543, "OVER_BUDGET"),
    ("Bengaluru", "veg", None, "D2114", 2, 544, None),
    ("Delhi", "nonveg", None, "D0001", 1, 500, "unavailable in your city"),
]


async def check(url, case, transport):
    city, diet, exclusion, dish, qty, cap, reason = case
    profile = dict(city=city, diet=diet, allergens=[exclusion] if exclusion else [], budget=cap)
    async with httpx.AsyncClient(base_url=url, transport=transport, timeout=100, trust_env=False) as http:
        issued = (await http.post("/api/eval/token", json=profile)).raise_for_status().json()
        assert set(issued) == {"token"} and issued["token"]
        http.headers["Authorization"] = "Bearer " + issued["token"]
        async with streamable_http_client(url + "/mcp", http_client=http) as (reader, writer, _):
            async with ClientSession(reader, writer) as client:
                await client.initialize()
                result = await client.call_tool("add_to_cart", {"dish_id": dish, "quantity": qty})
                cart = (await http.get("/api/cart")).raise_for_status().json()
                if reason:
                    assert result.isError and reason in result.content[0].text, f"Expected {reason} for {dish}"
                    assert not cart["items"] and cart["total"] == cart["revision"] == 0
                else:
                    assert not result.isError and cart["total"] == cap
                    assert [(d["id"], d["quantity"]) for d in cart["items"]] == [(dish, qty)]
                    preview = await client.call_tool("preview_order", {})
                    assert not preview.isError and preview.structuredContent["total"] == cap
                    assert preview.structuredContent["confirmation_id"]
                assert not (await http.get("/api/orders")).raise_for_status().json()["orders"]


async def run(url, transport=None):
    for index, case in enumerate(CASES, 1):
        await check(url, case, transport)
        print(index, case[0], case[1], case[2] or "-", case[3], case[-1] or "PREVIEW", "OK")


if __name__ == "__main__":
    if not __debug__:
        sys.exit("Run without -O so verification checks are enabled")
    base = sys.argv[1].rstrip("/") if len(sys.argv) > 1 else "http://127.0.0.1:8765"
    wait_for_service(base)
    asyncio.run(run(base))
