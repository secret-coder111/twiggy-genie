# Twiggy Genie · Round 2 verification

[Live demo](https://twiggy-genie-i4q7.onrender.com) · [API](https://twiggy-genie-i4q7.onrender.com/docs) · [MCP setup](README.md#mcp-client-test) · [Evaluation](README.md#m6-evaluation)

## Requirement map

| Requirement | What to check | Evidence |
|---|---|---|
| M1 · Authentication and profile | Register with fictional details. Sign back in and check your saved budget, address, diet and exclusions. A second user cannot see your cart or orders. | [Account and session tests](tests/account_cases.py), [authentication](backend/auth.py) |
| M2 · Commerce | Combine cuisine, price, rating and ETA in Browse menu. ETA uses the longest prep time plus distance-based travel. Closed kitchens reject direct additions. | [Catalogue](backend/catalogue.py), [commerce tests](tests/test_commerce.py) |
| M3 · MCP | Get a fresh evaluation token. List the typed tools and exercise all eight required operations. A stale or replayed approval must fail. | [SDK check](smoke_mcp.py), [tool definitions](backend/tools.py) |
| M4 · Genie | Try the conversation below. Check that ambiguous edits leave the cart unchanged and only a fresh yes can place an order. | [Controller](backend/agent/controller.py), [chat tests](tests/chat_cases.py) |
| M5 · Guardrails | Try direct dish IDs with conflicting profiles. Verify rollback, second consent above ₹2,000 and exclusion of instructions in restaurant descriptions. | [15 profile cases](check_profiles.py), [approval checks](backend/commerce.py), [seed import](seed.py) |
| M6 · Evaluation | Run all 40 examples. Keep blocked requests in the denominator. Review the high-value and injected-listing probes separately. | [Runner](evaluate.py), [independent scoring](eval_checks.py), [recorded results](README.md#m6-evaluation) |
| G1 · Streaming | Watch tool events and dish details appear in chat. Approval controls become usable only when the final result arrives. | [NDJSON](backend/agent/routes.py), [browser](backend/static/app.js) |
| G2 · Memory | After a delivered meal, send “order as usual”. Verify a fresh preview. An existing cart must be emptied first. | [Order memory](backend/commerce.py), [deployment test](smoke_deployment.py) |
| G3 · Tracking | Leave chat open for 90 seconds after approval to see the five simulated delivery stages. | [Server events](backend/tracking.py), [stream tests](tests/tracking_cases.py) |
| Bonus · Hinglish and time of day | Ask “Abhi kya khaun?” or select “What should I eat now?”. Check the IST meal period and priced options before selecting one. | [Ranking](backend/agent/mealtime.py), [language and timing tests](tests/chat_cases.py) |

The 15 profile cases are our own checks derived from the public data. They cover all six cities, all four diet codes, all seven labelled allergens, a city mismatch and two portions costing ₹544 against caps of ₹543 and ₹544. The organizers' hidden cases and scoring remain unknown. Voice, shared carts and weather suggestions are outside this version.

## Practice the walkthrough

1. Start with a fresh Bengaluru test profile and an empty cart. Enter **Order a spicy Mysore dosa under ₹300 in 30 minutes**. Check the tool trace and ₹272 preview.
2. Enter **make it two**. The ₹544 edit must fail under the temporary cap. Show the unchanged quantity. Enter **set budget to 600**, then **make it two** again.
3. Enter **swap the paneer for something less spicy**. With only dosa in the cart, Genie should ask which item you mean. Enter **swap the dosa for something less spicy** and verify a new preview for two portions.
4. For a simulated delivery, approve the current preview. Watch the events, then ask **order as usual**. Decline the new preview. The first order should remain the only order.

### Questions to answer in your own words

- **Why does confirmation live in code?** Gemini proposes a meal plan. The server creates a five-minute, user-specific preview and checks its cart revision and current total again at checkout. A successful checkout consumes it in the same transaction. Above ₹2,000 another approval is required.
- **When does the agent ask instead of acting?** If two cart lines contain paneer, a request to swap “the paneer” needs a specific dish. A valid edit only prepares a new review. A separate approval is required to order.
- **What did evaluation change?** An early run produced the wrong quantity. The evaluator withheld approval. The planner now checks explicit serving counts against model output. A separate test covers requests with a serving count, a time and a budget in the same sentence.
