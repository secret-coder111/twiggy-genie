"""Single-worker limits for public demos, including a global cap on model attempts."""
import os
from collections import deque
from threading import Lock
from time import monotonic

from starlette.responses import JSONResponse

HOST = os.getenv("PUBLIC_HOST") or os.getenv("RENDER_EXTERNAL_HOSTNAME")


class Window:
    def __init__(self, limit, seconds):
        self.limit = limit
        self.seconds = seconds
        self.times = deque()
        self.lock = Lock()

    def take(self):
        with self.lock:
            now = monotonic()
            while self.times and self.times[0] <= now - self.seconds:
                self.times.popleft()
            if len(self.times) >= self.limit:
                return False
            self.times.append(now)
            return True


model_calls = Window(int(os.getenv("GEMINI_DAILY_LIMIT", "100")), 86400)


class PublicLimits:
    """Bound requests across the demo instance without relying on spoofable proxy headers."""
    def __init__(self, app):
        self.app = app
        self.accounts = Window(15, 60)
        self.tokens = Window(90, 60)
        self.chats = Window(60, 60)
        self.requests = Window(1200, 60)

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["path"] == "/health":
            return await self.app(scope, receive, send)
        path = scope["path"].rstrip("/").lower()
        bucket = None
        if path in ("/api/auth/login", "/api/auth/register", "/api/web/login", "/api/web/register"):
            bucket = self.accounts
        elif path == "/api/chat":
            bucket = self.chats
        elif path == "/api/eval/token":
            bucket = self.tokens
        if not self.requests.take() or (bucket and not bucket.take()):
            error = JSONResponse({"detail": "Demo busy. Please retry in a minute."}, 429,
                                 headers={"Retry-After": "60"})
            return await error(scope, receive, send)
        if scope["method"] in ("POST", "PUT", "PATCH"):
            chunks = bytearray()
            while True:
                msg = await receive()
                if msg["type"] == "http.disconnect":
                    return
                chunks.extend(msg.get("body", b""))
                if len(chunks) > 65536:
                    error = JSONResponse({"detail": "Request too large"}, 413)
                    return await error(scope, receive, send)
                if not msg.get("more_body"):
                    break
            sent = False

            async def replay():
                nonlocal sent
                if sent:
                    return await receive()
                sent = True
                return {"type": "http.request", "body": bytes(chunks), "more_body": False}
            return await self.app(scope, replay, send)
        return await self.app(scope, receive, send)
