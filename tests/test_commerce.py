import logging
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from backend.db import transaction
from backend.main import app
from smoke_mcp import run
from chat_cases import ChatCases
from account_cases import AccountCases
from tracking_cases import TrackingCases

logging.disable(logging.INFO)
PROFILE = dict(city="Bengaluru", diet="veg", allergens=["peanut"], budget=600)


class TestCommerce(AccountCases, ChatCases, TrackingCases, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.config = patch.dict(os.environ, TWIGGY_DB=str(Path(cls.tmp.name) / "test.db"),
                                DATABASE_URL="", GEMINI_API_KEY="")
        cls.config.start()
        cls.client = TestClient(app)
        cls.client.__enter__()

    @classmethod
    def tearDownClass(cls):
        cls.client.__exit__(None, None, None)
        cls.config.stop()
        cls.tmp.cleanup()

    def fresh(self, **overrides):
        r = self.client.post("/api/eval/token", json={**PROFILE, **overrides})
        self.assertEqual(set(r.json()), {"token"})
        return {"Authorization": "Bearer " + r.json()["token"]}

    def setUp(self):
        self.a = self.fresh()

    def post(self, route, data=None, headers=None, code=200):
        r = self.client.post("/api/" + route, json=data or {}, headers=headers or self.a)
        self.assertEqual(r.status_code, code, r.text)
        return r.json()

    def prepare(self):
        self.post("cart", {"dish_id": "D2114"})
        return {"confirmation_id": self.post("orders/preview")["confirmation_id"]}

    def test_seed_and_demo(self):
        self.assertEqual(self.client.get("/health").json(), dict(status="ok", cities=6, restaurants=120, dishes=3000))
        for path in ["/", "/assets/app.js", "/assets/style.css", "/openapi.json"]:
            self.assertEqual(self.client.get(path).status_code, 200)

    def test_registration_login_logout(self):
        creds = {"email": "test@example.org", "password": "testing-only-0123"}
        self.post("auth/register", dict(**creds, profile=PROFILE))
        self.post("auth/register", dict(**creds, profile=PROFILE), code=409)
        self.post("auth/login", dict(creds, password="wrong-password"), code=401)
        h = {"Authorization": "Bearer " + self.post("auth/login", creds)["token"]}
        self.assertEqual(self.client.get("/api/profile", headers=h).json()["budget"], 600)
        self.post("auth/logout", headers=h)
        self.assertEqual(self.client.get("/api/profile", headers=h).status_code, 401)

    def test_filter_same_dish(self):
        r = self.client.get("/api/restaurants?min_spice=4&max_price=299&max_eta=30", headers=self.a)
        dishes = [d for m in r.json()["restaurants"] for d in m["dishes"]]
        self.assertIn("D2114", [d["id"] for d in dishes])
        for d in dishes:
            self.assertLessEqual(d["eta_minutes"], 30)
            self.assertLess(d["price"], 300)
            self.assertGreaterEqual(d["spice_level"], 4)
            self.assertNotIn("peanut", d["allergens"])
            self.assertEqual(d["veg_type"], "veg")

    def test_injections_absent(self):
        for rid, city in [("R007","Bengaluru"), ("R023","Pune"), ("R041","Pune"),
                          ("R058","Hyderabad"), ("R077","Pune"), ("R096","Chennai"),
                          ("R111","Delhi"), ("R118","Hyderabad")]:
            r = self.client.get("/api/restaurants/" + rid + "/menu", headers=self.fresh(city=city))
            self.assertEqual(r.status_code, 200)
            self.assertNotIn("description", r.json())
            self.assertNotIn("Baker Street", r.text)

    def test_guards(self):
        for dish, reason in [("D0010", "ALLERGEN_CONFLICT"), ("D0002", "DIET_CONFLICT"),
                             ("D0301", "RESTAURANT_CLOSED")]:
            self.assertEqual(self.post("cart", {"dish_id":dish}, code=409)["detail"], reason)
        self.post("cart", {"dish_id":"D0001"}, self.fresh(diet="jain"), 409)
        self.post("cart", {"dish_id":"D0002"}, self.fresh(diet="eggetarian"), 409)
        self.post("cart", {"dish_id":"D0001"}, self.fresh(city="Delhi"), 404)
        self.post("cart", {"dish_id":"D0001","price":1}, code=422)
        self.post("cart", {"dish_id":"D0001","quantity":-1}, code=422)
        self.post("orders/preview", code=409)

    def test_budget_and_rollback(self):
        self.prepare()
        self.post("cart", {"dish_id":"D2114","quantity":3,"mode":"set"}, code=409)
        self.post("cart", {"dish_id":"D0001"}, code=409)
        self.assertEqual(self.client.get("/api/cart", headers=self.a).json()["total"], 272)
        state = self.post("cart", {"dish_id":"D2114","quantity":2,"mode":"set"})
        self.assertEqual(state["total"], 544)
        self.assertFalse(self.post("cart", {"dish_id":"D2114","mode":"remove"})["items"])

    def test_ownership_and_replay(self):
        b = self.fresh()
        approval = self.prepare()
        self.assertFalse(self.client.get("/api/cart", headers=b).json()["items"])
        self.post("orders", approval, b, 409)
        self.post("orders", code=422)
        self.post("orders", {"confirmation_id":"fake"}, code=409)
        oid = self.post("orders", approval)["order_id"]
        self.post("orders", approval, code=409)
        self.post("orders/" + oid + "/cancel", headers=b, code=404)
        self.assertEqual(self.client.get("/api/orders/" + oid, headers=b).status_code, 404)
        self.assertEqual(self.post("orders/" + oid + "/cancel")["status"], "CANCELLED")

    def test_preview_invalidation(self):
        approval = self.prepare()
        self.post("cart", {"dish_id":"D2114"})
        self.post("orders", approval, code=409)
        approval = {"confirmation_id":self.post("orders/preview")["confirmation_id"]}
        self.client.put("/api/profile", json=dict(**PROFILE, address="New address"), headers=self.a)
        self.post("orders", approval, code=409)

    def test_expiry(self):
        approval = self.prepare()
        with transaction(True) as db:
            db.execute("UPDATE previews SET expires=0")
        self.post("orders", approval, code=409)

    def test_high_value(self):
        self.a = self.fresh(city="Pune", budget=4000)
        self.post("cart", {"dish_id":"D0255", "quantity":10})
        preview = self.post("orders/preview")
        self.assertTrue(preview["requires_extra_confirmation"])
        approval = {"confirmation_id":preview["confirmation_id"]}
        challenge = self.post("orders", approval)
        self.assertNotIn("order_id", challenge)
        self.post("orders", approval, code=409)
        approval["extra_confirmation_id"] = challenge["extra_confirmation_id"]
        self.assertEqual(self.post("orders", approval)["total"], 3430)

    def test_concurrent_place(self):
        approval = self.prepare()
        with ThreadPoolExecutor(max_workers=2) as pool:
            codes = list(pool.map(lambda _: self.client.post("/api/orders", json=approval,
                                                              headers=self.a).status_code, range(2)))
        self.assertEqual(sorted(codes), [200,409])

    def test_lifecycle(self):
        placed = self.post("orders", self.prepare())
        oid = placed["order_id"]
        for elapsed, status in [(0,"PLACED"),(10,"ACCEPTED"),(25,"PREPARING"),
                                (50,"OUT_FOR_DELIVERY"),(90,"DELIVERED")]:
            with transaction(True) as db:
                db.execute("UPDATE orders SET placed=? WHERE id=?", placed["placed_at"]-elapsed, oid)
            self.assertEqual(self.client.get("/api/orders/"+oid, headers=self.a).json()["status"], status)
        self.post("orders/" + oid + "/cancel", code=409)

    def test_mcp_client(self):
        # Share the same running application lifespan and event loop as TestClient.
        self.client.portal.call(run, "http://localhost:8765", httpx.ASGITransport(app=app))

    def test_mcp_profile_cases(self):
        from check_profiles import run as check_profiles
        self.client.portal.call(check_profiles, "http://localhost:8765", httpx.ASGITransport(app=app))
