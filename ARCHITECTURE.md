# Twiggy commerce architecture

## Request paths

A single FastAPI process hosts the chat page, manual menu, REST API and official Python MCP server. The browser uses REST for the manual menu. Genie uses the SDK client and Streamable HTTP via an in-process ASGI transport. The fixed localhost URL keeps bearer tokens inside the process while exercising the same authenticated /mcp route as external clients.

```mermaid
flowchart TD
    Demo[Browser] --> REST[Manual menu routes]
    Demo --> Chat[POST /api/chat]
    Chat --> Controller[Genie controller]
    Controller <--> Planner[Local parser or Gemini]
    Controller --> MCP[Python MCP client]
    MCP --> Tools
    Client[External MCP client] --> Tools[Streamable HTTP tools]
    REST --> Services[Catalogue and commerce]
    Tools --> Services
    Services --> DB[(SQLite or PostgreSQL)]
```

## Trust and ownership

The evaluation endpoint creates a new isolated account without login credentials. Normal signup stores a random salt and scrypt password hash. Bearer tokens are random, stored by digest and expire after 24 hours. Logout revokes the current session. Guests keep their bearer token in memory and start a fresh account on page refresh.

The signed-in browser uses an HttpOnly, SameSite=Strict cookie scoped to /api, with Secure on HTTPS. The web session endpoints require a custom header. Authenticated cookie requests also require a tab marker derived from the current session, so an old tab cannot act as a newly signed-in account. No cross-origin requests are enabled. The server translates the cookie to a bearer header for its internal MCP client. External MCP clients always need their own bearer token.

Every MCP request requires a bearer token, including initialization. Each tool resolves the authenticated user again inside the transaction. No tool accepts an arbitrary owner ID. SQL parameters are bound. Dataset descriptions are excluded from the schema. Dish IDs and prices come from the verified catalogue.

## Matching rules

The user profile defines the strongest restrictions. Additional filters can narrow matches. Jain profiles require both vegetarian and Jain flags. Eggetarians can eat veg or egg. Allergen lists are independent. Unknown allergy names are rejected. Matching reflects only the provided labels. Cross-contact is unknown.

Search applies cuisine, restaurant rating, price, spice, ETA and dietary filters before ranking up to three dishes per restaurant. Genie uses dish_query for food keywords. During testing, “chicken biryani” matched a Chicken Kathi Roll from Biryani Express because the original search pooled names. Dish keywords now have to match the dish itself. A Delhi regression test checks the no-match case and a Mumbai case checks two affordable portions.

The menu lists compatible dishes even if they exceed the budget. A cart holds items from one restaurant. The full quantity-adjusted total must fit both the profile budget and any temporary cap. “Under ₹300” means at most ₹299 in this integer-price catalogue. A budget command can raise that cap up to the saved limit. Per-user cart_rules also store extra diet, allergen and ETA constraints. These survive item removal and clear after checkout or profile replacement. A new conflicting restriction blocks checkout but keeps existing lines visible for removal. A swap removes the old line and adds its replacement in one transaction. Failed replacements roll back.

## How Genie chooses an action

The controller handles exact approvals, refusals, edits, previews, tracking and cancellation. General meal requests go to a local vocabulary parser or Gemini. The proposed plan can request a search, an order preview, a swap or a clarifying question. The model cannot supply checkout credentials, a price, a dish ID or an approval. Only authenticated MCP results supply the dish ID and totals. Known explicit limits are parsed independently before the model call. The catalogue supports a limited set of labels and free-form language can be misunderstood.

Generic ranked lists bypass the model and return `source=catalogue`. Only the Gemini planning request can retry on transient failures. The client uses short exponential backoff with jitter and a 15-second total deadline. An extended Retry-After ends the attempt without waiting or sending another request. If the model is unavailable, recognized browsing requests can return `source=catalogue_fallback` using the same authenticated MCP search and constraints. The fallback never adds a dish or submits an order. Invalid credentials and rate limits still surface separately.

The controller asks one question on ambiguous input and uses the current cart for follow-ups. The browser receives NDJSON tool events and text deltas based on verified catalogue matches and completed cart edits. A recommendation can appear while the list is being saved. A cart summary can appear before the preview tool finishes. Only the final result enables selection or approval. It replaces provisional text if a revision check fails. JSON clients still receive a complete reply and a tool-only trace. The model never receives the tool trace or the saved address.

### Meal suggestions and swaps

The [meal-time ranker](backend/agent/mealtime.py) uses the server clock in IST for explicit requests such as “What should I eat now?”. The client cannot override the time. Breakfast begins at 5 am, lunch at 11 am, snacks at 4 pm, dinner at 7 pm and late night at 11 pm. Eligible matches come from the authenticated MCP search, up to three per restaurant. With a cart, Genie considers only the current restaurant and remaining budget. It prefers dishes with familiar meal-specific keywords, breaking ties by rating, ETA and price. At night it sorts the candidates by ETA. These are heuristics. Restaurants use the dataset's open flag at all times.

The shortlist collapses size variants and needs a separate selection. A named swap must match one source item. The replacement has to fit the full quantity and a request for less spice lowers the maximum below the old level. No change is committed if a constraint fails during the edit.

### Two kinds of memory

- A session has one current recommendation list. The database stores up to three dish IDs, a quantity, a list ID, the cart revision and a five-minute expiry. “The second one” resolves to the second stored ID only for the same session, list and revision. The MCP cart edit checks the revision again. Sign-out deletes the list. No conversation transcripts are stored.
- Order memory reads the latest 20 order snapshots and looks up their restaurants' cities in one batch. The selected profile city determines the service area. Within that city, only delivered meals count. The most frequent combination of dish IDs and quantities is the usual, with the latest delivery breaking ties. “Repeat my previous order” selects the newest local delivery regardless of frequency. Both selections happen under the user lock and ignore the browser's tracking ID. “Repeat this order” targets one specific order and never substitutes a different meal. The repeat_order tool copies only the caller's delivered dish IDs and quantities into an empty cart. Every line is validated by the standard edit path in a single transaction. A changed city, allergen, price or budget can block the entire repeat. Old prices, addresses, confirmation IDs and payment authority never carry over. Genie requests a new preview and waits for approval.

Travel time is straight-line Haversine distance at 20 km/h rounded up to whole minutes. Add the longest prep time in the cart. City centres are defaults for profiles without coordinates. No geocoding, delivery fees or taxes. The simulator trusts the dataset is_open flag. Opening hours are informational.

## Confirmation and concurrency

SQLite starts writes with BEGIN IMMEDIATE. PostgreSQL locks the user's row before reading mutable state. A cart edit increments the revision and invalidates the prior preview. A failed change rolls back.

1. Preview recalculates the cart and stores a snapshot for five minutes. Only the latest preview is valid.
2. The client shows the exact preview to the user and waits for consent.
3. Placement checks ownership, revision, expiry, current policies and the recomputed snapshot.
4. Above ₹2,000 the first attempt returns a second challenge. Show the amount and ask again. The next call needs both IDs.
5. Order creation, preview consumption and cart clearing commit together. The preview digest also has a unique order constraint.

The server can verify the protocol sequence. A third-party client must collect genuine consent. Genie only calls place_order on a separate, explicit approval message containing the current review. All other messages invalidate the supplied review. The high-value challenge returns a new review object and requires another approval.

## Delivery simulator

The order snapshot preserves historical quantities, prices and destination. Elapsed time determines the current stage even after restart. The offsets are 0, 10, 25, 50 and 90 seconds for PLACED, ACCEPTED, PREPARING, OUT_FOR_DELIVERY and DELIVERED respectively. Cancellation is permitted before PREPARING.

The browser subscribes to one order at a time using Server-Sent Events over fetch, which supports the same authorization headers as the cart. No credential goes into the URL. The server checks ownership before opening the stream and every second in a short transaction. It uses the same simulator function as REST and MCP and sends only the order ID and status. This keeps cross-worker cancellation visible at the cost of one database read transaction per active stream per second.

Each connection starts with the current status. Changes flow into the chat and tracking panel. Comments keep idle connections alive. Delivery, cancellation and session revocation end the stream. Switching users or orders aborts the old request. After a network interruption the client reconnects, skips duplicate snapshots and shows the latest state without replaying missed intermediate stages. Disable proxy buffering for this endpoint when deploying.

## Dataset and evaluation

`verify_dataset.py` checks the JSON against pinned v1 hashes and reads the SQLite catalogue in read-only mode. It compares IDs and retained fields and also checks extracted CSVs when present. The source data contains spice level 0 despite the published 1–5 range. A regression check orders fruit custard from R007 and checks that the top eligible dish D0153 remains searchable.

`evaluate.py` runs the application lifespan and authenticated HTTP routes with FastAPI TestClient. It overrides database settings before importing the app, uses a temporary SQLite database and disables paid calls by default. `eval_checks.py` reads the original catalogue independently of production search. A blocked case earns zero credit and requires a no-match response plus a catalogue check. Two extra requests exercise high-value consent and an actual injected listing outside the score. The report omits bearer tokens, approval IDs and order IDs.

## Public demo

When PUBLIC_HOST or RENDER_EXTERNAL_HOSTNAME is set, the app checks hostnames, uses Secure browser cookies, limits request bodies to 64 KiB and applies shared rolling limits to sessions, account operations and chat. Model attempts including retries have a separate daily cap. Limits reset on process restart and are designed for a single demo worker. The temporary preview has a dedicated SQLite database, a pinned SSH host key and an automatically assigned domain. The HTTPS relay can see traffic, so use fictional practice details.

The [public service](https://twiggy-genie-i4q7.onrender.com) runs one Uvicorn worker with a dedicated PostgreSQL database in Singapore. The seed step verifies the supplied catalogue at startup. The app uses the database for profiles, carts, approvals and orders. Keep the single worker while rate limits are in memory. A long-term deployment needs data retention and cleanup policies and a database that outlives the free trial.

On 25 December 2026, [the MCP SDK check](smoke_mcp.py) exercised all eight required tools over HTTPS, including cancellation. It opens fresh HTTPS connections to support temporary relays and never retries a mutation. MCP Inspector CLI also listed all nine tools, including optional `repeat_order`, and read the authenticated user's empty cart. [The deployment check](smoke_deployment.py) separately exercised Gemini, the streamed preview, approval, all five delivery states and cross-user isolation on Render. These tests create simulation data. The 40-case evaluation uses a separate local test database.
