"""Exercise the demo limits without depending on live Gemini or a public URL."""
import unittest
from unittest.mock import patch

from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from backend.public import PublicLimits, Window


class TestPublic(unittest.TestCase):
    def test_window_expires(self):
        limit = Window(2, 60)
        with patch("backend.public.monotonic", side_effect=[1, 2, 60, 61]):
            self.assertEqual([limit.take() for _ in range(4)], [True, True, False, True])

    def test_public_limits_preserve_json_and_bound_auth(self):
        app = FastAPI()
        app.add_middleware(PublicLimits)

        @app.post("/api/web/login")
        async def login(request: Request):
            return await request.json()

        with TestClient(app) as client:
            self.assertEqual(client.post("/api/web/login", content=b"a"*65537).status_code, 413)
            for _ in range(14):
                self.assertEqual(client.post("/api/web/login", json={"ok": True}).json(), {"ok": True})
            self.assertEqual(client.post("/api/web/login", json={}).status_code, 429)
