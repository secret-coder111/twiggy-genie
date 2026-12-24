# Twiggy Genie

A working first milestone for India AI Open Round 2. FastAPI serves a simulated food ordering API, a browser checkout demo and eight authenticated MCP tools.

**Current scope** — Local prototype. No real payment or delivery. Genie chat, streaming, the agent evaluation report and public deployment are still pending.

## Start on Windows

Double-click **start.cmd** with Python 3.10+ installed. It uses the project environment, imports the competition data if missing and opens the demo in a browser. Look for the printed URL if port 8765 is taken. Keep the window open while testing. Press Ctrl+C to stop.

## Manual setup

Run from the repository root with Python 3.10 or later.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe seed.py
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --port 8765
```

The seed script downloads the [official archive](https://d2ufls9ug2ki79.cloudfront.net/uploaded/1797832421911-twiggy_genie_v1.zip) and verifies its SHA-256. For an offline import pass the downloaded ZIP as the first argument to seed.py. The archive and database are excluded from Git. The seed preserves all IDs across 120 restaurants and 3,000 dishes.

SQLite is the default. To try PostgreSQL use a fresh dedicated database, install psycopg from requirements and set DATABASE_URL before seeding and starting. The PostgreSQL adapter has not yet been integration tested. Keep credentials outside source control.

## Try a safe order

Open [the local demo](http://127.0.0.1:8765/). Each page load creates a fresh Bengaluru vegetarian profile with peanut excluded and a ₹600 budget. Search for Mysore, add the ₹272 dosa from Sweet Corner 85, set quantity to two and review ₹544. A third serving exceeds the limit. Confirm to start the 90-second simulator or cancel before preparation starts.

Open [interactive API docs](http://127.0.0.1:8765/docs) for normal signup, login, logout and profile operations. PUT /api/profile replaces the whole profile and clears the current cart. The API works without model credentials.

## MCP client test

Get a fresh evaluation account with PowerShell.

```powershell
$base = "http://127.0.0.1:8765"
$profile = '{"city":"Bengaluru","diet":"veg","allergens":["peanut"],"budget":500}'
$session = Invoke-RestMethod -Method Post -Uri "$base/api/eval/token" -ContentType "application/json" -Body $profile
$session.token
```

Run `npx @modelcontextprotocol/inspector`. Choose Streamable HTTP, URL `http://127.0.0.1:8765/mcp` and header `Authorization: Bearer <token>`. Use the returned token without quotes. Keep bearer tokens private. A deployed instance must set PUBLIC_HOST to its exact hostname without a scheme or path.

| Tool | Example arguments |
|---|---|
| search_restaurants | {"max_price":299,"max_eta":30,"min_spice":4} |
| get_menu | {"restaurant_id":"R085"} |
| add_to_cart | {"dish_id":"D2114","quantity":1} |
| view_cart | {} |
| preview_order | {} |
| place_order | {"confirmation_id":"<latest preview id>"} |
| track_order | {"order_id":"<placed order id>"} |
| cancel_order | {"order_id":"<placed order id>"} |

Use mode set or remove in add_to_cart for edits. Show the preview and collect consent before calling place_order. For totals above ₹2,000 ask again when a challenge is returned and pass extra_confirmation_id alongside confirmation_id. The SDK wraps the placement union in structuredContent.result.

## Verification

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe smoke_mcp.py http://127.0.0.1:8765
```

The first command uses an isolated SQLite database and the official MCP client over an in-process HTTP transport. The second requires a running server and exercises all eight tools through the network. It places and cancels one simulated order for a fresh account.

The local suite covers authentication, catalogue filters, all eight injected descriptions, dietary and allergy checks, closed restaurants, budget rollback, expired and replayed previews, simultaneous placement, high-value confirmation, isolation and tracking. These are software tests. No LLM evaluation scores have been measured yet.

See [ARCHITECTURE.md](ARCHITECTURE.md) for trade-offs and remaining deployment work.
