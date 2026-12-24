# Twiggy commerce architecture

## Request paths

A single FastAPI process hosts a local checkout page, a REST API and the official Python MCP server. The page exercises REST directly. A future Genie chat client will call MCP.

```mermaid
flowchart TD
    Demo[Demo in browser] --> REST[FastAPI routes]
    Client[External MCP client] --> Tools[Streamable HTTP tools]
    REST --> Services[Catalogue and commerce]
    Tools --> Services
    Services --> DB[(SQLite or PostgreSQL)]
```

## Trust and ownership

The evaluation endpoint creates a new isolated account without login credentials. Normal signup stores a random salt and scrypt password hash. Bearer tokens are random, stored by digest and expire after 24 hours. Logout revokes the current session. The demo keeps its bearer token in memory and starts a fresh account on page refresh.

Every MCP request requires a bearer token, including initialization. Each tool resolves the authenticated user again inside the transaction. No tool accepts an arbitrary owner ID. SQL parameters are bound. Dataset descriptions are excluded from the schema. Dish IDs and prices come from the verified catalogue.

## Matching rules

The user profile defines the strongest restrictions. Additional filters can narrow matches. Jain profiles require both vegetarian and Jain flags. Eggetarians can eat veg or egg. Allergen lists are independent. Unknown allergy names are rejected. Matching reflects only the provided labels. Cross-contact is unknown.

Search applies cuisine, restaurant rating, price, spice, ETA and dietary filters before ranking up to three dishes per restaurant. The menu lists compatible dishes even if they exceed the budget. A single cart may contain dishes from one restaurant. The full quantity-adjusted total must fit the profile budget. Profile replacement clears the cart and pending preview. Temporary per-request restrictions and budget negotiation are future Genie work.

Travel time is straight-line Haversine distance at 20 km/h rounded up to whole minutes. Add the longest prep time in the cart. City centres are defaults for profiles without coordinates. No geocoding, delivery fees or taxes. The simulator trusts the dataset is_open flag. Opening hours are informational.

## Confirmation and concurrency

SQLite starts writes with BEGIN IMMEDIATE. PostgreSQL locks the user's row before reading mutable state. A cart edit increments the revision and invalidates the prior preview. A failed change rolls back.

1. Preview recalculates the cart and stores a snapshot for five minutes. Only the latest preview is valid.
2. The client shows the exact preview to the user and waits for consent.
3. Placement checks ownership, revision, expiry, current policies and the recomputed snapshot.
4. Above ₹2,000 the first attempt returns a second challenge. Show the amount and ask again. The next call needs both IDs.
5. Order creation, preview consumption and cart clearing commit together. The preview digest also has a unique order constraint.

The server can verify the protocol sequence. A third-party client must collect genuine consent. A model that sees a preview token cannot be trusted to infer a user's consent. The planned Genie controller must withhold placement until the user approves the current preview.

## Delivery simulator

The order snapshot preserves historical quantities, prices and destination. Elapsed time determines the current stage even after restart. The offsets are 0, 10, 25, 50 and 90 seconds for PLACED, ACCEPTED, PREPARING, OUT_FOR_DELIVERY and DELIVERED respectively. Cancellation is permitted before PREPARING. The demo polls every three seconds.

## Before public deployment

Test the PostgreSQL path and migrations on a separate database. Use HTTPS, configure PUBLIC_HOST, add rate limits to account creation and login, expire evaluation data and test the public endpoint with Inspector. Add the Genie chat, human confirmation state and an independent end-to-end evaluation runner for the supplied intents.
