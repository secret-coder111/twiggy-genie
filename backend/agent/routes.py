"""JSON for scripts and incremental NDJSON for the browser."""
import asyncio
import json
import logging
import os
from contextlib import suppress
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse

from .. import auth
from ..db import transaction
from ..web_session import authorization
from .controller import Message, run_turn

router = APIRouter()


def verified_header(header: Annotated[str, Depends(authorization)]):
    # Release the connection BEFORE the agent calls MCP or an external model.
    with transaction() as db:
        auth.identity(db, header)
    return header


@router.get("/api/chat/mode")
def mode():
    return {"mode": "gemini" if os.getenv("GEMINI_API_KEY") else "local"}


async def respond(app, header, msg, emit):
    try:
        result = await run_turn(app, header, msg, emit)
    except Exception as exc:
        # Do not log raw model payloads, tokens or tool arguments.
        logging.getLogger(__name__).error("Chat transport failed (%s)", type(exc).__name__)
        result = {"reply": "Connection interrupted. Check your cart and order status before retrying.",
                  "error": "transport"}
    return {**mode(), **result}


async def events(app, header, msg):
    queue = asyncio.Queue()

    async def produce():
        result = await respond(app, header, msg, queue.put_nowait)
        queue.put_nowait({"type": "result", **result})

    # The MCP task group starts and ends in one task, including on disconnect.
    task = asyncio.create_task(produce())
    try:
        while True:
            event = await queue.get()
            yield json.dumps(event) + "\n"
            if event["type"] == "result":
                break
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task


@router.post("/api/chat")
async def chat(msg: Message, request: Request, header: Annotated[str, Depends(verified_header)]):
    if "application/x-ndjson" in request.headers.get("accept", ""):
        return StreamingResponse(events(request.app, header, msg), media_type="application/x-ndjson",
                                 headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})
    trace = []
    result = await respond(request.app, header, msg, trace.append)
    return {**result, "trace": [event for event in trace if event["type"] == "tool"]}
