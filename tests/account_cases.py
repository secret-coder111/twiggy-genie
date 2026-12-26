"""Browser sessions and order memory, using the same temporary app as the commerce tests."""
import time
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from backend.agent.planner import Plan
from backend.db import transaction


class AccountCases:
    def test_transaction_can_change_workers_and_release_write_lock(self):
        # A sync FastAPI dependency may be entered, used and closed on different
        # workers, even though the steps for this request are strictly sequential.
        with ThreadPoolExecutor(max_workers=1) as worker:
            with transaction(True) as db:
                self.assertEqual(worker.submit(db.one, "SELECT 1 AS ok").result()["ok"], 1)
            with transaction(True) as db:
                self.assertEqual(db.one("SELECT 1 AS ok")["ok"], 1)

    def test_web_session_reload_and_revocation(self):
        browser = {"X-Twiggy-Web":"1"}
        credentials = {"email":"shopper@example.org", "password":"testing-only-4567"}
        profile = {"city":"Pune", "diet":"jain", "budget":750, "allergens":["soy"], "address":"Park Lane"}
        self.assertEqual(self.client.post("/api/web/login", json=credentials).status_code, 403)
        data = self.client.post("/api/web/register", json={**credentials,"profile":profile}, headers=browser)
        self.assertEqual(data.status_code, 200, data.text)
        self.assertIn("HttpOnly", data.headers["set-cookie"])
        self.assertIn("SameSite=strict", data.headers["set-cookie"])
        self.assertNotIn("token", data.json())
        self.assertEqual(self.client.get("/api/web/session", headers=browser).json(), data.json())
        tab = {"X-Twiggy-Session":data.json()["session"]}
        self.assertEqual(self.client.get("/api/profile").status_code, 401)
        self.assertEqual(self.client.get("/api/profile", headers=tab).json()["address"], "Park Lane")
        self.assertEqual(self.client.post("/mcp", headers=tab).status_code, 401)
        self.assertIn("reply", self.post("chat", {"message":"view cart"}, headers=tab))
        self.assertEqual(self.client.get("/api/profile", headers=self.a).json()["city"], "Bengaluru")
        saved = self.client.cookies.get("twiggy_session")
        self.post("auth/logout", headers=tab)
        self.assertEqual(self.client.get("/api/profile", headers={"Authorization":"Bearer "+saved}).status_code, 401)
        self.assertIsNone(self.client.get("/api/web/session", headers=browser).json())
        login = self.client.post("/api/web/login", json=credentials, headers=browser).json()
        self.assertNotEqual(tab["X-Twiggy-Session"], login["session"])
        self.assertEqual(self.client.get("/api/orders", headers=tab).status_code, 401)
        self.post("auth/logout", headers={"X-Twiggy-Session":login["session"]})

    def test_numbered_choice_and_stale_choice_protection(self):
        suggestions = self.say("show me south indian food")
        self.assertEqual(suggestions["choice_count"], 3)
        data = {"message":"the second one", "choice_id":suggestions["choice_id"]}
        self.assertNotIn("review", self.post("chat", data, headers=self.fresh()))
        reply = self.post("chat", data)
        self.assertIn("review", reply)
        self.assertNotIn("order", reply)
        self.assertIn(self.current()["items"][0]["name"], suggestions["reply"].splitlines()[1])
        self.assertNotIn("review", self.post("chat", data))
        self.assertEqual(self.current()["items"][0]["quantity"], 1)

    def test_option_count_is_not_serving_count(self):
        with patch("backend.agent.controller.plan_meal",
                   return_value=Plan(action="search", cuisine="South Indian", quantity=3)):
            result = self.say("Show me three South Indian vegetarian options under 500")
        self.assertEqual(result["choice_count"], 3)
        self.assertEqual(self.current()["budget"], 499)
        self.post("chat", {"message":"option 1","choice_id":result["choice_id"]})
        self.assertEqual(self.current()["items"][0]["quantity"], 1)

    def test_choice_superseded_or_expired(self):
        first = self.say("show me south indian food")
        next_list = self.say("show me something spicy")
        self.assertNotIn("review", self.post("chat", {"message":"option 1","choice_id":first["choice_id"]}))
        with transaction(True) as db:
            db.execute("UPDATE chat_choices SET expires=0 WHERE list_id=?", next_list["choice_id"])
        self.assertNotIn("review", self.post("chat", {"message":"option 1","choice_id":next_list["choice_id"]}))
        self.assertFalse(self.current()["items"])

    def delivered(self, *dishes, age=100):
        for dish in dishes:
            self.post("cart", {"dish_id":dish})
        approval = self.post("orders/preview")["confirmation_id"]
        order = self.post("orders", {"confirmation_id":approval})
        with transaction(True) as db:
            db.execute("UPDATE orders SET placed=? WHERE id=?", int(time.time())-age, order["order_id"])
        return order["order_id"]

    def history(self, headers=None):
        return self.client.get("/api/orders", headers=headers or self.a).json()

    def change_city(self, city, **changes):
        profile = dict(city=city, diet="veg", budget=600, allergens=[])
        self.client.put("/api/profile", headers=self.a, json={**profile, **changes}).raise_for_status()

    def test_usual_after_moving_to_hyderabad(self):
        self.delivered("D2114", age=500)
        old = self.delivered("D2114", age=400)
        self.change_city("Hyderabad")
        local = self.delivered("D0079")
        # The browser may still hold the ID of a previously tracked order.
        result = self.say("order as usual", order_id=old)
        self.assertIn("review", result, result)
        self.assertEqual(self.current()["total"], 286)
        self.assertEqual(self.current()["items"][0]["id"], "D0079")
        h = self.history()
        self.assertEqual(h["usual_id"], local)
        self.assertEqual(h["latest_delivered_id"], local)
        self.assertEqual([o["city"] for o in h["orders"]], ["Hyderabad", "Bengaluru", "Bengaluru"])
        self.assertEqual(len(h["orders"]), 3)
        self.change_city("Bengaluru")
        self.assertEqual(self.history()["usual_id"], old)
        self.assertNotIn("order", self.say("yes", result["review"]))

    def test_previous_is_latest_delivery_not_favourite_or_tracked_order(self):
        self.delivered("D2114", age=500)
        old = self.delivered("D2114", age=400)
        last = self.delivered("D2101", age=200)
        pending = self.post("orders", self.prepare())["order_id"]
        self.say("cancel order", order_id=pending)
        self.post("orders", self.prepare())
        with patch("backend.agent.controller.plan_meal") as planner:
            result = self.say("repeat my previous order", order_id=old)
            planner.assert_not_awaited()
        self.assertIn("review", result)
        self.assertEqual(self.history()["latest_delivered_id"], last)
        self.assertEqual(self.current()["items"][0]["id"], "D2101")
        self.assertEqual(len(self.history()["orders"]), 5)
        self.assertNotIn("review", self.say("repeat my last order", result["review"]))
        self.assertEqual(self.current()["items"][0]["quantity"], 1)
        self.assertNotIn("order", self.say("yes", result["review"]))

    def test_repeat_never_crosses_city_or_changes_a_specific_request(self):
        old = self.delivered("D2114", age=400)
        self.change_city("Hyderabad")
        self.assertIsNone(self.history()["usual_id"])
        for command in ("order as usual", "repeat my previous order"):
            result = self.say(command, order_id=old)
            self.assertIn("current city", result["reply"])
            self.assertNotIn("review", result)
        self.delivered("D0079")
        self.assertNotIn("review", self.say("repeat this order", order_id=old))
        self.assertFalse(self.current()["items"])
        self.change_city("Hyderabad", allergens=["dairy"])
        self.assertNotIn("review", self.say("reorder my last order"))
        self.assertFalse(self.current()["items"])
        self.change_city("Hyderabad", budget=285)
        self.assertNotIn("review", self.say("repeat my previous order"))
        self.assertFalse(self.current()["items"])

    def test_previous_variants_and_qualified_repeats(self):
        with patch("backend.agent.controller.plan_meal") as planner:
            for text in ("Please repeat my previous order!", "Re-order my last meal, please.",
                         "same as last time", "mera pichla order repeat karo", "मेरा पिछला ऑर्डर दोहराओ"):
                with self.subTest(text=text):
                    response = self.say(text)
                    self.assertIn("delivered", response["reply"])
                    self.assertNotIn("review", response)
            self.delivered("D2114")
            for text in ("don't repeat my previous order", "repeat my previous order without dairy",
                         "repeat my last order but make it two", "repeat my last order under 150"):
                with self.subTest(text=text):
                    result = self.say(text)
                    self.assertNotIn("repeat_order", [event["name"] for event in result["trace"]])
                    self.assertFalse(self.current()["items"])
            planner.assert_not_awaited()

    def test_order_as_usual_previews_the_favourite_before_consent(self):
        self.delivered("D2114", age=500)
        self.delivered("D2114", age=350)
        last = self.delivered("D2101", age=190)
        result = self.say("order as usual", order_id=last)
        self.assertEqual([event["name"] for event in result["trace"]],
                         ["view_cart", "repeat_order", "preview_order"])
        self.assertNotIn("order", result)
        self.assertIn("₹272", result["reply"])
        self.assertEqual(self.current()["items"][0]["id"], "D2114")
        self.assertEqual(len(self.history()["orders"]), 3)
        self.assertNotIn("order", self.say("no", result["review"]))
        self.assertNotIn("order", self.say("yes", result["review"]))
        self.assertEqual(len(self.history()["orders"]), 3)

    def test_usual_is_personal_and_rechecks_the_current_profile(self):
        self.delivered("D2114", age=500)
        latest = self.delivered("D2114", age=350)
        self.delivered("D2101", age=190)
        history = self.history()
        self.assertEqual(history["usual_id"], latest)
        self.assertEqual(len(history["orders"]), 3)
        self.assertNotIn("address", history["orders"][0])
        other = self.fresh()
        self.assertFalse(self.history(other)["orders"])
        self.assertNotIn("review", self.say("repeat this order", order_id=latest, headers=other))
        self.assertNotIn("review", self.say("order my usual", headers=other))
        result = self.say("order my usual")
        self.assertIn("review", result)
        self.assertEqual(self.current()["items"][0]["id"], "D2114")
        self.assertEqual(len(self.history()["orders"]), 3)
        self.assertNotIn("review", self.say("order my usual", result["review"]))
        self.assertEqual(self.current()["total"], 272)
        self.assertNotIn("order", self.say("yes", result["review"]))
        low = {"city":"Bengaluru","diet":"veg","budget":200}
        self.client.put("/api/profile", headers=self.a, json=low).raise_for_status()
        self.assertNotIn("review", self.say("order my usual"))
        self.assertFalse(self.current()["items"])
        self.client.put("/api/profile", headers=self.a, json={**low,"city":"Delhi","budget":600}).raise_for_status()
        self.assertNotIn("review", self.say("order my usual"))
        self.assertFalse(self.current()["items"])

    def test_usual_variants_need_delivered_history_and_obey_limits(self):
        with patch("backend.agent.controller.plan_meal") as planner:
            for text in ("Order as usual!", "Please order the usual", "Same as usual, please.", "as usual"):
                with self.subTest(text=text):
                    result = self.say(text)
                    self.assertIn("delivered", result["reply"])
                    self.assertNotIn("review", result)
            planner.assert_not_awaited()
        self.delivered("D2114")
        self.say("set budget to 200")
        self.assertNotIn("review", self.say("order as usual"))
        self.assertFalse(self.current()["items"])

    def test_usual_does_not_swallow_qualifiers_or_negation(self):
        self.delivered("D2114")
        for text in ("Don't order as usual", "Order as usual but under ₹200", "Order as usual without dairy"):
            result = self.say(text)
            self.assertNotIn("repeat_order", [event["name"] for event in result["trace"]])
            self.assertNotIn("order", result)
        self.assertFalse(self.current()["items"])

    def test_repeat_all_or_nothing_new_allergy_and_price(self):
        self.a = self.fresh(allergens=[])
        oid = self.delivered("D2101","D2103")
        profile = dict(city="Bengaluru",diet="veg",allergens=["peanut"],budget=600)
        self.client.put("/api/profile", headers=self.a, json=profile).raise_for_status()
        before = self.current()
        self.assertNotIn("review", self.say("repeat this order", order_id=oid))
        self.assertEqual(self.current(), before)
        profile.update(allergens=[], address="New Road")
        self.client.put("/api/profile", headers=self.a, json=profile).raise_for_status()
        with transaction(True) as db:
            db.execute("UPDATE dishes SET price=275 WHERE id='D2103'")
        try:
            result = self.say("repeat this order", order_id=oid)
            self.assertIn("New Road", result["reply"])
            self.assertEqual(self.current()["total"], 547)
            self.assertEqual(self.history()["orders"][0]["total"], 544)
            self.assertEqual(self.say("yes", result["review"])["order"]["total"], 547)
        finally:
            with transaction(True) as db:
                db.execute("UPDATE dishes SET price=272 WHERE id='D2103'")

    def test_no_usual_for_pending_or_cancelled_orders(self):
        oid = self.post("orders", self.prepare())["order_id"]
        self.assertIsNone(self.history()["usual_id"])
        self.assertNotIn("review", self.say("repeat this order", order_id=oid))
        self.say("cancel order", order_id=oid)
        self.assertIsNone(self.history()["usual_id"])
        self.assertNotIn("review", self.say("order my usual"))
        self.assertFalse(self.current()["items"])
