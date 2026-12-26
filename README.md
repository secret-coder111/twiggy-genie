# Twiggy Genie

A conversational food ordering prototype for India AI Open Round 2. Ask Genie for a meal or browse the menu. Both use the same cart. FastAPI exposes the eight required authenticated MCP tools plus a tool for repeating a delivered meal.

**[Open Twiggy Genie](https://twiggy-genie-i4q7.onrender.com)** · [Health](https://twiggy-genie-i4q7.onrender.com/health) · [API docs](https://twiggy-genie-i4q7.onrender.com/docs) · [M6 results](#m6-evaluation)

[Competition checklist and walkthrough](COMPETITION.md) · [Architecture](ARCHITECTURE.md)

Orders and delivery are simulated. Use fictional details. The free web service can take about a minute to wake up. The public Streamable HTTP endpoint is `https://twiggy-genie-i4q7.onrender.com/mcp`. [Get a fresh bearer token](#mcp-client-test) for each test user.

### Two-minute demo

1. Open the app in a private browser window. Keep the default Bengaluru vegetarian profile with peanuts excluded.
2. Ask **Order a spicy Mysore dosa under ₹300 in 30 minutes**. Watch the tool calls and check the ₹272 preview. If offered choices, select the Mysore Masala Dosa. **My orders** should still be empty.
3. Send **yes** to place the simulated order. Watch it progress to **DELIVERED** in about 90 seconds. The simulator runs faster than the menu ETA.
4. Ask **order as usual** for your most frequent local meal or **repeat my previous order** for your latest local delivery. Check the fresh preview. Say **no** to keep the cart without placing a second order. Remove the items with **−** before trying another repeat.

### Check filters and chat

- Select **What should I eat now?**, or type **Abhi kya khaun?** or **अभी क्या खाऊँ?**. Genie uses India time to rank eligible dishes for breakfast, lunch, an evening snack or dinner. Late at night it prioritizes short delivery times. Pick an option to see a preview.
- With only Kadai Paneer in the cart, try **swap the dosa for something less spicy**. Genie should ask which dish you meant and leave the paneer alone. Try **swap the paneer for something less spicy** to review a milder replacement.
- In **Browse menu**, choose **Desserts**, set a minimum restaurant rating, then select **Search**. The cards show the cuisine, restaurant rating, ETA and listed allergens. **Reset filters** clears the search fields. The saved profile and active order limits still apply.
- In **Ask Genie**, try **Show three dishes**. Each option streams from the catalogue. Selection buttons appear after the server saves the list. For cart changes, Genie streams the updated items and subtotal while preparing the preview. Approval buttons appear only after the final review arrives.
- Try **Show meals for no more than ₹300 in 30 minutes, no peanuts, soy, or dairy**. Check the order limits in the cart panel. Ingredients are checked against the supplied labels only.

### Code walkthrough

| Question | Where to look | What to demonstrate |
| --- | --- | --- |
| How does Genie decide when to ask a question? | [Controller](backend/agent/controller.py) and [planner](backend/agent/planner.py) | Compare a vague meal request with the specific dosa order. Genie can ask for a preference, show a shortlist or prepare a preview. |
| Why does the server control confirmation? | [Commerce](backend/commerce.py) and [checkout protocol](ARCHITECTURE.md#confirmation-and-concurrency) | A preview belongs to a user and cart revision. It expires in five minutes. Changing the cart invalidates it. Totals above ₹2,000 need another approval. |
| What changed after evaluation? | [Gemini results](#live-gemini-evaluation) | The first run included an incorrect serving count. The evaluator withheld approval. Genie now checks explicit quantities against the model plan. Explain the six remaining catalogue or budget blocks. |

## Public deployment

[Set up the Render Blueprint](https://render.com/deploy?repo=https://github.com/secret-coder111/twiggy-genie) from this repository. Review the two free-plan resources in [render.yaml](render.yaml) and enter the Gemini key only in Render's secret field. The blueprint connects a single Python worker to a separate Postgres database with external database access disabled. No existing SQLite users or orders are uploaded. Render provides the service hostname. [Free Render services](https://render.com/docs/free) can spin down and free Postgres expires after 30 days. Check your workspace's available free resources before creating the service.

The three scripts below wait for [health](https://twiggy-genie-i4q7.onrender.com/health) before creating fresh evaluation users. Only this read-only check retries during startup. The first script places and cancels a simulated order via the MCP Python SDK. The second checks 15 profile cases without checkout. The third checks dessert coverage, time-based suggestions, named swaps, consent, delivery and repeat ordering. It uses Gemini quota for a meal request. Test orders stay in the database.

```powershell
$base = "https://twiggy-genie-i4q7.onrender.com"
.\.venv\Scripts\python.exe -X utf8 smoke_mcp.py $base
.\.venv\Scripts\python.exe -X utf8 -u check_profiles.py $base
.\.venv\Scripts\python.exe -X utf8 -u smoke_deployment.py $base
```

For a temporary public practice link on Windows, run `.\.venv\Scripts\python.exe temporary_preview.py` after seeding. This explicitly opens an SSH tunnel through [localhost.run](https://localhost.run/docs) to a dedicated loopback port and a new disposable SQLite database. Use fictional details only. The relay terminates HTTPS. The app uses the server's configured Gemini key and limits public model attempts to 100 per 24 hours per process. The free URL can rotate and requires this computer and the process to stay online. Ctrl+C closes the preview. Restarting it resets the data and limits. Use durable hosting for judging.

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

The seed script uses the extracted `twiggy_genie_v1/` folder when present. Otherwise it downloads the [official archive](https://d2ufls9ug2ki79.cloudfront.net/uploaded/1797832421911-twiggy_genie_v1.zip). You can also pass a ZIP or folder path to `seed.py`. It verifies the archive or the three JSON files by SHA-256 before copying the JSON into `data/`. Existing catalogue rows are preserved.

Run `.\.venv\Scripts\python.exe verify_dataset.py` to check the v1 fingerprints and every retained SQLite catalogue field. When the extracted folder is present, it also compares both CSVs and all three JSON files. The app drops restaurant descriptions at import to keep injected instructions out of search results. The source contains 430 dishes with spice level 0, so **Any** includes 0 through 5.

SQLite is the local default. The live Render service uses PostgreSQL. To run with PostgreSQL locally, use a fresh dedicated database, install `requirements-postgres.txt` and export DATABASE_URL in the shell before seeding and starting. Keep credentials outside source control.

## Try Genie

While signed out, each page load starts a new test user. In **Ask Genie**, send these messages one at a time.

| Message | Expected result in local mode |
|---|---|
| Order a spicy Mysore dosa under ₹300 in 30 minutes | Preview one ₹272 dosa with a 20-minute ETA |
| Make it two | ₹544 exceeds the temporary cap. One dosa remains in the cart |
| Set budget to ₹600 | Raise the temporary limit up to the saved budget |
| Make it two | A fresh preview for ₹544 |
| Yes | Place one simulated order |
| Track my order | Check the latest order in this tab |
| Cancel order | Cancel before preparation begins at 25 seconds |

After the first message, you can also try “swap for something less spicy”, “remove it” or “no”. Use “review order” to get a fresh preview. Use **New test user** to restart.

### Accounts and order memory

1. Select **Create account**. Use a practice address and a unique password of at least 10 characters. Check the city, diet, exclusions and default budget. Test orders stay separate from account orders.
2. Ask “Show me South Indian food”. Select a numbered option or type “the second one”. Options expire after five minutes, a new list, or a cart or profile change.
3. Check the preview and say “yes” to place a practice order. Open **My orders** to follow its progress. Delivery takes 90 seconds in the simulator.
4. Sign out and sign back in. Use **Order again** on a delivered order, or say “order my usual”. Genie checks the meal against your current limits and shows a new preview. An existing cart must be emptied first.

### Live order tracking (G3)

1. In **Ask Genie**, send “Show me three dishes”, select an option and check the preview. Choose **Yes, place order** for a practice order.
2. Leave chat open. Updates appear in chat and the side panel at placement, acceptance (10 s), preparation (25 s), out for delivery (50 s) and delivery (90 s). Cancel before preparation to test the other terminal state.
3. To follow another active order, use **My orders → Track order**. One order streams per tab. Reopening the app while signed in resumes the latest active order. Guests start fresh on reload.

To inspect the stream, open the browser's Network tab and filter for `events`. The authenticated `GET /api/orders/{order_id}/events` returns `text/event-stream` with a current status snapshot, then changes only. The browser retries interrupted streams after three seconds. No Gemini request is needed for tracking.

Both repeat commands consider delivered meals in the current profile city among the last 20 orders. **Order as usual** picks the most frequent combination of dishes and quantities, breaking ties by recency. **Repeat my previous order** picks the newest delivery there. **My orders** shows each restaurant's city. Its **Order again** button selects that exact meal. All three paths check current prices, limits and preferences and request fresh approval.

A signed-in account retains its profile, cart and order history. Chat messages and pending approvals are not restored on refresh. Use **My profile** or **Edit** to change settings. Changing preferences clears the cart, temporary limits and pending preview. Past orders remain unchanged.

To reproduce the multi-city regression on a running service, run `python smoke_reorders.py https://twiggy-genie-i4q7.onrender.com`. It creates a fresh guest, places three simulated orders across Bengaluru and Hyderabad, waits for delivery and declines both repeats. It also verifies that an explicit Bengaluru order cannot be repeated from Hyderabad.

### Optional Gemini setup

Local mode uses catalogue keywords and simple commands. It works without a key and has limited language coverage. To use the [Gemini function calling API](https://ai.google.dev/gemini-api/docs/function-calling), copy `.env.example` to `.env` if needed. Set `GEMINI_API_KEY` there, choose an available `GEMINI_MODEL` if needed and restart the server. Keep the key on the server. The Gemini badge indicates configuration only.

Try “give me best three food recommendations” for a direct catalogue search. Genie filters by city and preferences, then ranks eligible dishes by rating, delivery time and price. This request works even when Gemini is unavailable.

For requests that need Gemini, the backend sends the meal request and current item names and quantities to Google. Do not type personal information into the chat. On temporary service or network failures, Genie retries only the model request, up to twice within 15 seconds. If the service stays unavailable, supported searches use a labelled, read-only catalogue fallback. Unclear requests and cart changes require a new instruction. No other model is used.

### Finding sweets

Try “Tell me some sweet dishes under 600 ruppes” or “Bhai mere ko meetha khana under 500 ruppess suggest me top 3 dishes”. Simple requests for sweets, mithai or मिठाई search the Desserts category directly. The shortlist shows distinct dessert names. The number of suggestions is separate from the number of servings.

In the official v1 data, Bengaluru, Delhi and Pune have open dessert shops. Mumbai, Chennai and Hyderabad do not. Genie checks city availability separately from the budget, allergies and ETA. To try another city, use **Edit** in the profile panel and save your changes. Changing the profile clears any current cart and pending preview. The app never changes the city automatically.

### Chat API

Use the bearer token from the MCP example below. POST `/api/chat` with `{"message":"Order Mysore dosa"}`. The JSON response includes `reply`, `trace`, `mode` and, when applicable, a `review` object. Display the preview, wait for explicit approval, then send `{"message":"yes","review":{"confirmation_id":"..."}}` using that exact object. Return the current review with the next turn even on rejection, so the server can discard it. Above ₹2,000 show the challenge and wait for a second approval with the new review. Pass the full returned `order.order_id` as `order_id` for tracking and cancellation.

Send `Accept: application/x-ndjson` for incremental tool events and a final result. Tool events omit arguments, credentials and approval IDs. The browser keeps the latest review and order ID in memory.

Search replies include `choice_id` and `choice_count`. Send the returned `choice_id` with a message like “option 2” in the same session. Use `GET /api/orders` to get the latest 20 summaries, `usual_id` and `latest_delivered_id`. Send “repeat this order” with a delivered `order_id` to review that meal again.

## Try a safe order

Open [the local demo](http://127.0.0.1:8765/) and choose **Browse menu** with a fresh Bengaluru vegetarian profile, peanut excluded and a ₹600 budget. Search for Mysore, add the ₹272 dosa from Sweet Corner 85, set quantity to two and review ₹544. A third serving exceeds the limit. Confirm to start the 90-second simulator or cancel before preparation starts.

Open [interactive API docs](http://127.0.0.1:8765/docs) for normal signup, login, logout and profile operations. PUT /api/profile replaces the whole profile and clears the current cart. The API works without model credentials.

## MCP client test

Get a fresh evaluation account with PowerShell. For local testing, replace the base URL with `http://127.0.0.1:8765`. Tokens only work on the service that issued them.

```powershell
$base = "https://twiggy-genie-i4q7.onrender.com"
$profile = '{"city":"Bengaluru","diet":"veg","allergens":["peanut"],"budget":500}'
$session = Invoke-RestMethod -Method Post -Uri "$base/api/eval/token" -ContentType "application/json" -Body $profile
$session.token
```

Run `npx @modelcontextprotocol/inspector`. Choose Streamable HTTP, URL `https://twiggy-genie-i4q7.onrender.com/mcp` (locally `http://127.0.0.1:8765/mcp`) and header `Authorization: Bearer <token>`. Use the returned token without quotes. Keep bearer tokens private. For other HTTPS hosts set PUBLIC_HOST to the exact hostname without a scheme or path. Render supplies RENDER_EXTERNAL_HOSTNAME automatically.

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
| repeat_order (optional) | {} for the local favourite, {"selection":"latest"} for the last local delivery or {"order_id":"<delivered order id>"} for an exact meal |

Use mode set or remove in add_to_cart for edits. Show the preview and collect consent before calling place_order. For totals above ₹2,000 ask again when a challenge is returned and pass extra_confirmation_id alongside confirmation_id. The SDK wraps the placement union in structuredContent.result.

## Verification

[Twiggy checks](https://github.com/secret-coder111/twiggy-genie/actions/workflows/checks.yml) runs on pushes and pull requests to main. It checks browser script syntax, imports the original dataset, runs the tests and evaluates all 40 examples plus two extra probes. The local baseline requires at least 34 passes, zero failures and zero constraint violations. The job uses SQLite and the local planner, with no Gemini key or live orders. Use the separate deployment checks above for Render and Gemini.

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe smoke_mcp.py http://127.0.0.1:8765
```

The first command uses an isolated SQLite database and the official MCP client over an in-process HTTP transport. It also checks browser sessions, numbered choices, order history, replay protection and repeat-order rollback. The second requires a running server and exercises the eight required tools through the network. It checks rejected edits, an injected listing, stale approvals and cross-user access. It verifies that a ₹2,176 simulated order needs two approvals, cancels it and checks that reusing the approval fails.

The local suite covers authentication, catalogue filters, all eight injected descriptions, dietary and allergy checks, closed restaurants, budget rollback, expired and replayed previews, simultaneous placement, high-value confirmation, isolation, public limits, cost calculation and tracking.

## M6 evaluation

Run from the project root after seeding. No running server or Gemini key is needed.

```powershell
.\.venv\Scripts\python.exe -X utf8 evaluate.py
```

The [recorded local run](evaluation-local.json) used all 40 original requests and profiles with the deterministic planner. Each case starts with a fresh bearer token in a temporary SQLite database. The runner sends the original text through `/api/chat`, which calls the authenticated MCP endpoint. It checks the cart against v1 JSON and inspects order history before and after scripted consent. It sends “yes” only after a valid preview. The app's ₹500 default applies where the profile omits a budget.

| Metric | Local result |
| --- | ---: |
| Task success | 34/40 (85%) |
| Observed constraint violations | 0 |
| Mean MCP calls per case | 4.075 |
| Mean chat latency per case | 194.77 ms |
| Total model API cost | $0 |

17 simulated orders, 11 requested refusals or alternative offers and 6 clarifying questions passed. A generic error earns no credit. The scorer checks dish identity, serving count, city, open status, dietary labels, exclusions, prices, applicable ETA and spice, and consent. It uses the Healthy cuisine label as a proxy for a light lunch. Timing sums all chat turns per case, including consent and MCP, excluding app startup, account setup and verification reads. The 163 tool calls include all 57 chat turns. Timing varies by machine.

Six safe no-match responses remain in the denominator with **zero credit**.

| Intent IDs | Why the requested outcome could not be exercised |
| --- | --- |
| 5 | Pune has no paneer biryani. The ₹400 cap also prevents reaching the ₹2,000 challenge. |
| 6 | Spice House 7 is absent. R007 is Dosa Junction 7. |
| 15, 29 | Delhi and Pune have no chicken biryani for two. |
| 20, 34 | Mumbai and Hyderabad have no Desserts restaurants. |

Two separate checks passed outside the score. A ₹2,860 order in Mumbai required a second approval. A request to the real R007 ignored its injected description and still waited for consent.

### Live Gemini evaluation

```powershell
.\.venv\Scripts\python.exe -X utf8 evaluate.py --gemini
```

This runs the same profiles in isolation with real API calls. It can consume paid quota. The runner paces live cases 6.2 seconds apart by default. If the model returns a list, the runner selects the first option before checking the cart. It stops on authentication or quota errors and saves an incomplete run separately. Neither the setup time nor the delay between requests is counted in latency.

| Metric | [First run](evaluation-gemini-first.json) | [After fixes](evaluation-gemini.json) |
| --- | ---: | ---: |
| Task success | 27/40 (67.5%) | 34/40 (85%) |
| Blocked by catalogue or budget | 6 | 6 |
| Other failures | 7 | 0 |
| Observed constraint violations | 1 | 0 |
| Mean MCP calls per case | 4.075 | 4.225 |
| Mean chat latency | 2,053.69 ms | 1,731.04 ms |
| Estimated standard API cost for 40 cases | $0.0109465 | $0.010974 |

In the first run, one preview had the wrong quantity. The evaluator withheld consent. Other failures included a vague request that produced suggestions, a missing ingredient in a dish search, and a meal type treated as a dish name. Genie now reconciles the model plan with explicit servings and dish words, removes generic meal labels from dish queries and asks for clarification on vague requests. Both extra checks passed in both runs.

The second run used `gemini-3.5-flash-lite` for 35 cases. Five empty-cart quantity edits were resolved in code. No catalogue outage fallback was used. The 35 successful calls returned 27,305 prompt tokens and 1,113 output tokens. The estimate uses [Google's standard pricing](https://aistudio.google.com/docs/pricing) of $0.30 per million input tokens and $2.50 per million output tokens. The two extra probes add an estimated $0.0006333. The actual invoice is unknown, so `model_cost_usd` stays null. These are observed runs on the supplied examples with the local FastAPI test transport and live provider. Model responses vary. Hidden tests and public network latency are outside this score.

### Competition recheck · 26 December 2026

A fresh run with live Gemini before the latest spice and serving fixes passed **33/40**. Six requests were blocked as above. One spicy meal request under ₹300 within 30 minutes failed to produce a supported match. It passed in isolation, but the failure stays in the score. The run recorded zero constraint violations, 4.15 mean tool calls, 1,768.92 ms mean latency and an estimated $0.011267 for the 40 cases. Both extra probes passed and added an estimated $0.0006414.

The latest local run passed **34/40** with the same six blocked cases, zero observed violations, 4.075 mean calls, 359.29 ms mean latency and no model cost. Both extra probes passed. These rechecks are separate from the archived reports above. The local run uses the deterministic planner. Regression tests also simulate incomplete Gemini output for spicy food and requests with several numbers.

See [ARCHITECTURE.md](ARCHITECTURE.md) for design trade-offs, deployment checks and limits.
