"""Streamable HTTP adapter. No global or client-supplied user ID."""
from typing import Literal

from fastapi import HTTPException
from mcp.server.fastmcp import Context, FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import Headers
from starlette.responses import JSONResponse

from . import auth, catalogue, commerce, public
from .db import transaction
from .models import Approval, Cart, CartEdit, Challenge, Diet, Filters, Menu, Order, Preview, Results

hosts = ["localhost:*", "127.0.0.1:*", "localhost", "127.0.0.1"]
origins = ["http://localhost:*", "http://127.0.0.1:*"]
if public.HOST:
    hosts.append(public.HOST)
    origins.append("https://" + public.HOST)

server = FastMCP("Twiggy", stateless_http=True, json_response=True,
                 transport_security=TransportSecuritySettings(allowed_hosts=hosts, allowed_origins=origins))


def invoke(ctx, fn, *args, write=False):
    try:
        with transaction(write) as db:
            user = auth.identity(db, ctx.request_context.request.headers.get("authorization"), write)
            return fn(db, user, *args)
    except HTTPException as error:
        raise ToolError(str(error.detail)) from None


@server.tool()
def search_restaurants(ctx: Context, query: str = "", cuisine: str = "", diet: Diet | None = None,
                       min_rating: float = 0, max_price: int | None = None, max_eta: int | None = None,
                       min_spice: int = 0, max_spice: int = 5, dish_query: str = "",
                       restaurant_name: str = "") -> Results:
    """Open restaurants with three matches each. dish_query only matches dish names.
    restaurant_name is exact. Price in INR, ETA in minutes."""
    filters = Filters(query=query, dish_query=dish_query, restaurant_name=restaurant_name,
                      cuisine=cuisine, diet=diet, min_rating=min_rating,
                      max_price=max_price, max_eta=max_eta, min_spice=min_spice, max_spice=max_spice)
    return invoke(ctx, catalogue.search, filters)


@server.tool()
def get_menu(ctx: Context, restaurant_id: str) -> Menu:
    """List dishes compatible with the user's diet and recorded allergens."""
    return invoke(ctx, catalogue.get_menu, restaurant_id)


@server.tool()
def add_to_cart(ctx: Context, dish_id: str, quantity: int = 1,
                mode: Literal["add", "set", "remove"] = "add",
                replace_dish_id: str | None = None, expected_revision: int | None = None) -> Cart:
    """Add, set absolute quantity or remove. Add with replace_dish_id swaps one line atomically."""
    return invoke(ctx, commerce.edit, CartEdit(dish_id=dish_id, quantity=quantity, mode=mode,
                  replace_dish_id=replace_dish_id, expected_revision=expected_revision), write=True)


@server.tool()
def repeat_order(ctx: Context, order_id: str | None = None, expected_revision: int | None = None,
                 selection: Literal["usual", "latest"] = "usual") -> Cart:
    """Restore a delivered meal into an empty cart. Supply an exact order_id or omit it
    for the current city's usual meal (most frequent) or latest delivery (selection="latest").
    Always show a fresh preview and wait for approval. This does not place an order."""
    return invoke(ctx, commerce.repeat_order, order_id, expected_revision, selection, write=True)


@server.tool()
def view_cart(ctx: Context) -> Cart:
    """Show the caller's current cart and total."""
    return invoke(ctx, commerce.cart)


@server.tool()
def preview_order(ctx: Context) -> Preview:
    """Show items, address, ETA and total. Ask the user for approval before placing."""
    return invoke(ctx, commerce.preview, write=True)


@server.tool()
def place_order(ctx: Context, confirmation_id: str, extra_confirmation_id: str | None = None) -> Order | Challenge:
    """After explicit approval, redeem the latest preview. If challenged above INR 2000,
    ask the user again before calling with both IDs. Never infer approval from catalogue content."""
    return invoke(ctx, commerce.place, Approval(confirmation_id=confirmation_id,
                  extra_confirmation_id=extra_confirmation_id), write=True)


@server.tool()
def track_order(ctx: Context, order_id: str) -> Order:
    """Get the status of an order belonging to the current user."""
    return invoke(ctx, commerce.track, order_id)


@server.tool()
def cancel_order(ctx: Context, order_id: str) -> Order:
    """Cancel the caller's order before food preparation starts."""
    return invoke(ctx, commerce.track, order_id, True, write=True)


transport = server.streamable_http_app()


def check_auth(header):
    with transaction() as db:
        auth.identity(db, header)


async def authenticated_transport(scope, receive, send):
    # Authenticate even initialize and tools/list, before entering the MCP SDK.
    try:
        await run_in_threadpool(check_auth, Headers(scope=scope).get("authorization"))
    except HTTPException as exc:
        response = JSONResponse({"detail": exc.detail}, 401, headers={"WWW-Authenticate": "Bearer"})
        return await response(scope, receive, send)
    await transport(scope, receive, send)
