"""Authenticated order status snapshots over Server-Sent Events."""
from asyncio import sleep
import json
import time
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from starlette.concurrency import run_in_threadpool

from . import auth, commerce
from .db import transaction
from .web_session import authorization

router = APIRouter()
TERMINAL = {"CANCELLED", "DELIVERED"}


def read_status(header, order_id):
    # Recheck ownership and session expiry on each read. Never sleep with a DB lock.
    with transaction() as db:
        user = auth.identity(db, header)
        row = db.one("SELECT placed, cancelled FROM orders WHERE id=? AND user_id=?",
                     order_id, user["id"])
        if not row:
            raise HTTPException(404, "Order not found")
        return commerce.status_at(row, int(time.time()))


async def events(request, header, order_id, status):
    previous = None
    last_sent = 0
    while not await request.is_disconnected():
        if status != previous:
            data = json.dumps({"order_id": order_id, "status": status})
            yield f"event: status\ndata: {data}\n\n"
            if status in TERMINAL:
                return
            previous = status
            last_sent = time.monotonic()
        elif time.monotonic() - last_sent >= 10:
            yield ": keep-alive\n\n"
            last_sent = time.monotonic()
        await sleep(1)
        try:
            status = await run_in_threadpool(read_status, header, order_id)
        except HTTPException:
            # The headers have already been sent. Tell the client to stop retrying.
            yield 'event: unavailable\ndata: {}\n\n'
            return


@router.get("/api/orders/{order_id}/events", response_class=StreamingResponse,
            responses={200: {"content": {"text/event-stream": {}}}})
def stream_order(order_id: str, request: Request, header: Annotated[str, Depends(authorization)]):
    # Validate before opening the stream so unknown orders and sessions get normal HTTP errors.
    initial = read_status(header, order_id)
    return StreamingResponse(events(request, header, order_id, initial), media_type="text/event-stream",
                             headers={"Cache-Control": "no-store, no-transform", "X-Accel-Buffering": "no"})
