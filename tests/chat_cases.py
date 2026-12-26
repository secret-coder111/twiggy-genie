"""Exercise Genie in the same application lifespan as the commerce suite."""
import json
import os
from unittest.mock import patch

import httpx

from backend.db import transaction


class ChatCases:
    def test_spice_and_quantity_survive_incomplete_plans(self):
        from backend.agent.planner import Plan, reconcile_plan
        with patch.dict(os.environ, GEMINI_API_KEY="mock"), patch(
                "backend.agent.planner.gemini_plan", return_value=Plan(action="order", query="something spicy")):
            result = self.say("Order something spicy within 30 minutes under ₹300, no peanuts")
            self.assertIn("review", result)
            cart = self.current()
            self.assertGreaterEqual(cart["items"][0]["spice_level"], 4)
            self.assertLess(cart["total"], 300)
            self.assertLessEqual(cart["eta_minutes"], 30)
        plan = reconcile_plan("order two mysore dosa in 30 minutes under 600", Plan(action="order"))
        self.assertEqual(plan.quantity, 2)
        plan = reconcile_plan("order a dosa, not spicy", Plan(action="order", max_spice=2))
        self.assertEqual(plan.min_spice, 0)

    def test_mealtime_windows_and_ranking(self):
        from backend.agent.mealtime import period_at, priority
        periods = ["Late night"] * 5 + ["Breakfast"] * 6 + ["Lunch"] * 5
        periods += ["Evening snack"] * 3 + ["Dinner"] * 4 + ["Late night"]
        self.assertEqual([period_at(hour) for hour in range(24)], periods)
        dishes = [{"name": name, "eta_minutes": eta} for name, eta in
                  [("Idli Sambar", 30), ("Veg Thali", 40), ("Pani Puri", 25),
                   ("Kadai Paneer", 23), ("Lemon Rice", 12)]]
        for period, expected in [("Breakfast", 0), ("Lunch", 1), ("Evening snack", 2), ("Late night", 4)]:
            self.assertEqual(min(dishes, key=lambda dish: priority(period, dish)), dishes[expected])
        self.assertLess(priority("Dinner", dishes[3]), priority("Dinner", dishes[0]))

    def test_suggestions_for_now_are_read_only_and_use_the_same_cart(self):
        self.a = self.fresh(diet="jain", allergens=["peanut", "gluten"], budget=450)
        with patch("backend.agent.controller.plan_meal") as planner, patch(
                "backend.agent.mealtime.current_period", return_value="Breakfast"):
            for message in ["Abhi kya khaun?", "अभी क्या खाऊँ?", "What should I eat now?"]:
                result = self.say(message)
                self.assertEqual(result["source"], "mealtime")
                self.assertIn("Breakfast", result["reply"])
                self.assertTrue(1 <= result["choice_count"] <= 3)
                self.assertNotIn("review", result)
                self.assertFalse(self.current()["items"])
            planner.assert_not_awaited()
        picked = self.post("chat", {"message":"option 1", "choice_id":result["choice_id"]})
        self.assertIn("review", picked)
        cart = self.current()
        self.assertTrue(cart["items"][0]["jain_friendly"])
        self.assertFalse({"gluten", "peanut"}.intersection(cart["items"][0]["allergens"]))
        self.assertLessEqual(cart["total"], 450)
        self.assertFalse(self.history()["orders"])

    def test_mealtime_respects_remaining_budget_and_restaurant(self):
        self.post("cart", {"dish_id":"D1815"})
        result = self.say("suggest a meal for now")
        self.assertTrue(result.get("choice_id"))
        picked = self.post("chat", {"message":"1", "choice_id":result["choice_id"]})
        self.assertIn("review", picked)
        self.assertLessEqual(self.current()["total"], 600)
        self.assertEqual({d["restaurant_id"] for d in self.current()["items"]}, {"R073"})

    def test_named_swap_requires_a_unique_source(self):
        self.a = self.fresh(budget=1500)
        self.post("cart", {"dish_id":"D1815"})
        before = self.current()
        result = self.say("swap the dosa for something less spicy")
        self.assertNotIn("review", result)
        self.assertEqual(self.current(), before)
        self.post("cart", {"dish_id":"D1804"})
        before = self.current()
        ambiguous = self.say("swap the paneer for something less spicy")
        self.assertEqual(ambiguous["reply"].count("?"), 1)
        self.assertEqual(self.current(), before)
        self.assertNotIn("review", ambiguous)
        with patch("backend.agent.controller.plan_meal") as planner:
            updated = self.say("swap the kadai paneer for something less spicy")
            planner.assert_not_awaited()
        self.assertIn("review", updated)
        remaining = self.current()["items"]
        self.assertIn("D1804", [d["id"] for d in remaining])
        self.assertNotIn("D1815", [d["id"] for d in remaining])
        self.assertTrue(all(d["spice_level"] < 4 for d in remaining))
        self.assertFalse(self.history()["orders"])

    def test_mumbai_sweets_explain_real_city_coverage(self):
        self.a = self.fresh(city="Mumbai", diet="nonveg", allergens=[])
        requests = [
            ("bhai mere ko meetha khana under 500 ruppess suggest me top 3 dishes", "mithai"),
            ("tell me some sweet dishes under 600 ruppes", "No desserts"),
            ("मुझे ५०० रुपये के अंदर कुछ मीठा दिखाओ", "मिठाई"),
        ]
        with patch.dict(os.environ, GEMINI_API_KEY="mock"), patch.object(httpx.AsyncClient, "post") as model:
            for message, phrase in requests:
                reply = self.say(message)
                self.assertIn(phrase, reply["reply"])
                self.assertEqual(reply["reason"], "desserts_unavailable_in_city")
                for city in ("Mumbai", "Bengaluru", "Delhi", "Pune"):
                    self.assertIn(city, reply["reply"])
                self.assertNotIn("choice_id", reply)
                self.assertNotIn("review", reply)
            model.assert_not_awaited()
        self.assertEqual(self.current()["items"], [])
        self.assertEqual(self.client.get("/api/profile", headers=self.a).json()["city"], "Mumbai")

    def test_available_sweets_offer_distinct_choices_under_budget(self):
        for city in ("Bengaluru", "Delhi", "Pune"):
            with self.subTest(city=city):
                self.a = self.fresh(city=city, diet="nonveg", allergens=[])
                result = self.say("bhai mere ko meetha khana under 500 ruppess suggest me top 3 dishes")
                self.assertEqual(result["choice_count"], 3)
                self.assertEqual(result["reply"].count("1 ×"), 3)
                self.assertEqual(self.current()["budget"], 499)
                self.assertEqual(self.current()["items"], [])
                names = {line.split(" × ")[1].split(" · ")[0].split(" (")[0]
                         for line in result["reply"].splitlines() if " × " in line}
                self.assertEqual(len(names), 3)
                choice = self.post("chat", {"message":"option 2", "choice_id":result["choice_id"]})
                self.assertIn("review", choice)
                self.assertNotIn("order", choice)
                self.assertLess(self.current()["total"], 500)
                self.assertEqual(self.current()["items"][0]["quantity"], 1)

    def test_dessert_filter_conflict_is_not_a_city_failure(self):
        self.a = self.fresh(city="Delhi", allergens=["peanut", "dairy"])
        result = self.say("show me some sweets")
        self.assertNotIn("choice_id", result)
        self.assertNotIn("unavailable", result["reply"])
        self.assertNotIn("reason", result)
        self.assertFalse(self.current()["items"])
        self.a = self.fresh(city="Delhi")
        self.assertEqual(self.say("suggest two sweet dishes under 600")["choice_count"], 2)

    def test_menu_sweet_search_excludes_savoury_restaurant_names(self):
        for city in ("Mumbai", "Chennai", "Hyderabad", "Bengaluru", "Pune", "Delhi"):
            result = self.client.get("/api/restaurants", params={"query":"sweet"},
                                     headers=self.fresh(city=city)).json()
            if city in ("Mumbai", "Chennai", "Hyderabad"):
                self.assertEqual(result["unavailable_in"], city)
                self.assertEqual(result["cuisine_cities"], ["Bengaluru", "Delhi", "Pune"])
                self.assertFalse(result["restaurants"])
            else:
                self.assertTrue(result["restaurants"])
                self.assertTrue(all(r["city"] == city and r["cuisine"] == "Desserts"
                                    for r in result["restaurants"]))

    def test_model_does_not_drop_dish_or_servings(self):
        from backend.agent.planner import Plan
        self.a = self.fresh(city="Mumbai", diet="nonveg", budget=500)
        with patch.dict(os.environ, GEMINI_API_KEY="mock"), patch(
                "backend.agent.planner.gemini_plan", return_value=Plan(action="order", query="biryani")):
            self.assertIn("review", self.say("chicken biryani for two"))
        item = self.current()["items"][0]
        self.assertEqual(item["quantity"], 2)
        self.assertIn("Chicken Biryani", item["name"])
        self.a = self.fresh(diet="nonveg", allergens=["egg"])
        with patch.dict(os.environ, GEMINI_API_KEY="mock"), patch(
                "backend.agent.planner.gemini_plan", return_value=Plan(action="order", query="fried rice")):
            self.assertNotIn("review", self.say("egg fried rice please"))
        self.assertFalse(self.current()["items"])

    def test_vague_and_meal_type_model_queries(self):
        from backend.agent.planner import Plan
        with patch.dict(os.environ, GEMINI_API_KEY="mock"), patch(
                "backend.agent.planner.gemini_plan", return_value=Plan(action="search")):
            result = self.say("something nice")
            self.assertNotIn("choice_id", result)
            self.assertEqual(result["reply"].count("?"), 1)
        with patch.dict(os.environ, GEMINI_API_KEY="mock"), patch(
                "backend.agent.planner.gemini_plan", return_value=Plan(action="order", query="dinner")):
            self.assertIn("review", self.say("a vegetarian dinner without dairy under 350"))
        cart = self.current()
        self.assertNotIn("dairy", cart["items"][0]["allergens"])
        self.assertLess(cart["total"], 350)

    def test_zero_spice_dishes_in_search_and_chat(self):
        result = self.client.get("/api/restaurants?dish_query=fruit+custard&max_spice=0",
                                 headers=self.a).json()
        dishes = [d for r in result["restaurants"] for d in r["dishes"]]
        self.assertIn("D0153", [d["id"] for d in dishes])
        self.assertTrue(all(d["spice_level"] == 0 for d in dishes))
        reply = self.say("Order fruit custard from Dosa Junction 7")
        self.assertIn("review", reply)
        self.assertEqual(self.current()["items"][0]["id"], "D0153")
        self.assertNotIn("review", self.say("swap for something less spicy"))

    def test_swap_from_one_to_zero_spice(self):
        self.post("cart", {"dish_id": "D0163"})
        self.assertIn("review", self.say("swap for something less spicy"))
        self.assertEqual(self.current()["items"][0]["spice_level"], 0)

    def test_best_three_in_delhi_needs_no_gemini(self):
        self.a = self.fresh(city="Delhi", budget=550, allergens=[])
        with patch.dict(os.environ, GEMINI_API_KEY="mock"), patch.object(httpx.AsyncClient, "post") as model:
            result = self.say("give me best three food recommendations")
            model.assert_not_awaited()
        self.assertEqual(result["source"], "catalogue")
        self.assertEqual(result["choice_count"], 3)
        self.assertEqual([e["name"] for e in result["trace"]], ["view_cart", "search_restaurants"])
        self.assertEqual(result["reply"].count("1 ×"), 3)
        self.assertFalse(self.current()["items"])
        for index in range(1, 4):
            if index > 1:
                self.say("remove it")
                result = self.say("give me the best 3 food recommendations")
            picked = self.post("chat", {"message":f"option {index}", "choice_id":result["choice_id"]})
            self.assertIn("review", picked)
            self.assertNotIn("order", picked)
            cart = self.current()
            self.assertEqual(cart["items"][0]["veg_type"], "veg")
            self.assertEqual(cart["items"][0]["quantity"], 1)
            self.assertLessEqual(cart["total"], 550)
        self.assertFalse(self.history()["orders"])

    def test_503_recovery_retries_planner_only(self):
        req = httpx.Request("POST", "https://example.test")
        plan = {"name":"plan_meal", "args":{"action":"order","query":"mysore dosa"}}
        good = httpx.Response(200, request=req, json={"candidates":[{"content":{"parts":[{"functionCall":plan}]}}]})
        responses = [httpx.Response(503, request=req), good]
        with patch.dict(os.environ, GEMINI_API_KEY="mock"), patch.object(httpx.AsyncClient, "post", side_effect=responses) as model:
            result = self.say("Order a Mysore dosa")
            self.assertEqual(model.await_count, 2)
        self.assertEqual([e["name"] for e in result["trace"]].count("add_to_cart"), 1)
        self.assertEqual(self.current()["items"][0]["quantity"], 1)
        self.assertIn("review", result)
        self.assertNotIn("order", result)

    def test_persistent_503_read_only_search_keeps_restrictions(self):
        self.a = self.fresh(diet="nonveg", allergens=[])
        unavailable = httpx.Response(503, request=httpx.Request("POST","https://example.test"))
        with patch.dict(os.environ, GEMINI_API_KEY="mock"), patch.object(httpx.AsyncClient, "post", return_value=unavailable) as model:
            result = self.say("Show me three spicy vegetarian options under 300 in 30 minutes, no peanuts")
            self.assertEqual(model.await_count, 3)
        self.assertEqual(result["source"], "catalogue_fallback")
        self.assertIn("choice_id", result)
        self.assertFalse(self.current()["items"])
        self.assertNotIn("review", result)
        self.assertEqual(self.current()["rules"], dict(budget=299, diet="veg", max_eta=30, allergens=["peanut"]))
        self.post("chat", {"message":"option 1", "choice_id":result["choice_id"]})
        item = self.current()["items"][0]
        self.assertEqual(item["veg_type"], "veg")
        self.assertGreaterEqual(item["spice_level"], 4)
        self.assertLessEqual(item["eta_minutes"], 30)
        self.assertLess(item["price"], 300)
        self.assertNotIn("peanut", item["allergens"])

    def test_outage_does_not_guess_or_retry_long_cooldowns(self):
        req = httpx.Request("POST", "https://example.test")
        for text, code in [("Order a dosa",503), ("Show me vegan dishes",503),
                           ("Show me spicy food",403), ("Show me spicy food",429)]:
            response = httpx.Response(code, headers={"Retry-After":"120"}, request=req)
            with patch.dict(os.environ, GEMINI_API_KEY="mock"), patch.object(httpx.AsyncClient, "post", return_value=response) as model:
                result = self.say(text)
                model.assert_awaited_once()
            self.assertNotIn("choice_id", result)
            self.assertNotIn("review", result)
            self.assertIn("Gemini",result["reply"])
            self.assertFalse(self.current()["items"])

    def test_chat_hinglish_and_hindi_meal_constraints(self):
        messages = [
            ("Bhai mujhe kuch spicy vegetarian khana hai, budget ₹300 hai aur peanuts se allergy hai. 30 minutes ke andar deliver hona chahiye", "Kya main"),
            ("मुझे तीखा शाकाहारी खाना चाहिए। बजट ₹३०० है और मुझे मूंगफली से एलर्जी है। ३० मिनट के अंदर डिलीवरी चाहिए।", "क्या मैं"),
            ("I want something spicy and vegetarian, budget ₹300. I have a peanut allergy. Deliver within 30 minutes.", "Should I"),
        ]
        for text, question in messages:
            with self.subTest(text=text):
                self.a = self.fresh(diet="nonveg", allergens=[])
                result = self.say(text)
                self.assertIn(question, result["reply"])
                self.assertNotIn("order", result)
                cart = self.current()
                self.assertEqual(cart["rules"], dict(diet="veg", budget=300, max_eta=30, allergens=["peanut"]))
                self.assertLessEqual(cart["total"], 300)
                item = cart["items"][0]
                self.assertEqual(item["veg_type"], "veg")
                self.assertNotIn("peanut", item["allergens"])
                self.assertGreaterEqual(item["spice_level"], 4)
                self.assertLessEqual(item["eta_minutes"], 30)

    def test_hindi_allergy_variants_and_unknown_ingredients(self):
        for phrase, expected in [
            ("moongfali ki allergy hai", ["peanut"]),
            ("मूँगफली से एलर्जी है", ["peanut"]),
            ("peanuts aur soy se allergy hai", ["peanut", "soy"]),
            ("दूध और मूंगफली से एलर्जी है", ["dairy", "peanut"]),
            ("tree nuts se allergy hai", ["tree_nut"]),
            ("peanuts nahi chahiye", ["peanut"]),
        ]:
            with self.subTest(phrase=phrase):
                self.a = self.fresh(allergens=[])
                self.say(phrase)
                self.assertEqual(self.current()["rules"]["allergens"], expected)
        for text in ["Order dosa, sesame se allergy hai", "डोसा चाहिए, तिल से एलर्जी है",
                     "Order dosa without peanuts and sesame", "Order dosa, no dairy, soy, or sesame please"]:
            self.a = self.fresh(allergens=[])
            result = self.say(text)
            self.assertIn("clarify", result["reply"])
            self.assertFalse(self.current()["items"])

    def test_hinglish_search_reaches_gemini_and_keeps_limits(self):
        self.a = self.fresh(diet="nonveg", allergens=[])
        call = {"name":"plan_meal", "args":{"action":"search", "min_spice":4}}
        response = httpx.Response(200, request=httpx.Request("POST","https://example.test"),
                                  json={"candidates":[{"content":{"parts":[{"functionCall":call}]}}]})
        with patch.dict(os.environ, GEMINI_API_KEY="mock"), patch.object(httpx.AsyncClient, "post", return_value=response) as model:
            result = self.say("Bhai mujhe kuch spicy vegetarian khana hai, budget ₹300 hai aur peanuts se allergy hai. 30 minutes ke andar deliver hona chahiye")
            model.assert_awaited_once()
        self.assertIn("Kaunsi dish", result["reply"])
        self.assertIn("search_restaurants", [event["name"] for event in result["trace"]])
        self.assertEqual(self.current()["rules"], dict(diet="veg", budget=300, max_eta=30, allergens=["peanut"]))
        self.assertFalse(self.current()["items"])

    def say(self, message, review=None, order_id=None, headers=None):
        data = self.post("chat", dict(message=message, review=review, order_id=order_id), headers)
        self.assertNotIn("error", data, data)
        return data

    def current(self):
        return self.client.get("/api/cart", headers=self.a).json()

    def test_chat_authenticated_and_streamed(self):
        self.assertIn(self.client.post("/api/chat", json={"message":"hi"}).status_code, [401, 403])
        self.post("chat", {"message":" ", "user_id":"fake"}, code=422)
        r = self.client.post("/api/chat", json={"message":"Order Mysore dosa"},
                             headers={**self.a, "Accept":"application/x-ndjson"})
        self.assertIn("application/x-ndjson", r.headers["content-type"])
        events = [json.loads(s) for s in r.iter_lines()]
        self.assertEqual([e["name"] for e in events if e["type"] == "tool"],
                         ["view_cart", "search_restaurants", "get_menu", "add_to_cart", "preview_order"])
        self.assertEqual(events[-3]["type"], "delta")
        self.assertIn("₹272", events[-3]["text"])
        self.assertTrue(events[-1]["reply"].startswith(events[-3]["text"]))
        self.assertEqual(events[-1]["type"], "result")
        self.assertIn("review", events[-1])
        self.assertNotIn("confirmation_id", json.dumps(events[:-1]))
        self.assertNotIn(self.a["Authorization"], r.text)

    def test_recommendations_stream_without_early_actions(self):
        r = self.client.post("/api/chat", json={"message":"show three dishes"},
                             headers={**self.a, "Accept":"application/x-ndjson"})
        events = [json.loads(line) for line in r.iter_lines()]
        lines = [e["text"] for e in events if e["type"] == "delta"]
        self.assertEqual(len(lines), 3)
        self.assertTrue(events[-1]["reply"].startswith("".join(lines)))
        self.assertEqual(events[-1]["choice_count"], 3)
        self.assertNotIn("choice_id", json.dumps(events[:-1]))
        self.assertFalse(self.current()["items"])

    def test_explicit_lists_and_caps_override_incomplete_plan(self):
        from backend.agent.planner import Plan
        with patch.dict(os.environ, GEMINI_API_KEY="mock"), patch(
                "backend.agent.planner.gemini_plan", return_value=Plan(action="search")):
            for request in ("no peanuts, soy, or dairy", "without any dairy & peanuts / soy",
                            "I have an allergy to peanuts and soy and milk",
                            "peanuts aur soy aur doodh se allergy hai"):
                with self.subTest(request=request):
                    self.a = self.fresh(allergens=[])
                    result = self.say("Show meals for no more than ₹300 in 30 minutes, " + request)
                    self.assertIn("search_restaurants", [e["name"] for e in result["trace"]])
                    self.assertEqual(self.current()["rules"], dict(diet=None, budget=300, max_eta=30,
                                                                  allergens=["dairy", "peanut", "soy"]))
                    self.post("cart", {"dish_id":"D0010"}, code=409)
                    self.assertFalse(self.current()["items"])

    def test_combined_menu_filters(self):
        params = dict(query="sweet", cuisine="Desserts", min_rating=3.5,
                      diet="veg", max_price=600, max_eta=90, min_spice=0)
        r = self.client.get("/api/restaurants", params=params, headers=self.fresh(city="Delhi", diet="nonveg"))
        self.assertEqual(r.status_code, 200)
        results = r.json()["restaurants"]
        self.assertTrue(results)
        for shop in results:
            self.assertEqual(shop["cuisine"], "Desserts")
            self.assertGreaterEqual(shop["rating"], 3.5)
            for dish in shop["dishes"]:
                self.assertEqual(dish["veg_type"], "veg")
                self.assertNotIn("peanut", dish["allergens"])
                self.assertLessEqual(dish["price"], 600)
                self.assertLessEqual(dish["eta_minutes"], 90)
        r = self.client.get("/api/restaurants", params=dict(params, cuisine="Chinese"), headers=self.a)
        self.assertEqual(r.json()["restaurants"], [])

    def test_chat_budget_across_channels(self):
        first = self.say("order a spicy Mysore dosa under ₹300 in 30 minutes, no peanuts")
        self.assertIn("₹272", first["reply"])
        self.assertEqual(self.current()["budget"], 299)
        denied = self.say("make it two", first["review"])
        self.assertIn("544", denied["reply"])
        self.assertNotIn("review", denied)
        self.assertNotIn("order", self.say("yes", first["review"]))
        self.post("cart", {"dish_id":"D2114"}, code=409)
        self.assertEqual(self.current()["total"], 272)
        self.say("increase my budget to ₹800")
        self.assertEqual(self.current()["budget"], 299)
        self.say("increase my budget to ₹600 for this order")
        two = self.say("make it two")
        self.assertIn("₹544", two["reply"])
        placed = self.say("yes", two["review"])["order"]
        self.assertEqual(placed["total"], 544)
        self.assertFalse(self.current()["items"])
        self.assertIsNone(self.current()["rules"]["budget"])
        replay = self.say("yes", two["review"])
        self.assertNotIn("order", replay)
        oid = placed["order_id"]
        self.assertEqual(self.say("track my order", order_id=oid)["order"]["order_id"], oid)
        self.assertNotIn("order", self.say("cancel order", order_id=oid, headers=self.fresh()))
        self.assertEqual(self.say("cancel order", order_id=oid)["order"]["status"], "CANCELLED")

    def test_chat_consent(self):
        self.assertNotIn("order", self.say("yes"))
        first = self.say("order a Mysore dosa")["review"]
        self.assertNotIn("order", self.say("yes", first, headers=self.fresh()))
        self.assertNotIn("order", self.say("no", first))
        self.assertNotIn("order", self.say("yes", first))
        second = self.say("review order")["review"]
        self.assertNotIn("order", self.say("yes, but do not order", second))
        self.assertNotIn("order", self.say("yes", second))
        third = self.say("checkout")["review"]
        self.post("cart", {"dish_id":"D2114"})
        self.assertNotIn("order", self.say("yes", third))
        fourth = self.say("review")["review"]
        with transaction(True) as db:
            db.execute("UPDATE previews SET expires=0")
        self.assertNotIn("order", self.say("yes", fourth))

    def test_chat_high_value(self):
        self.a = self.fresh(city="Pune", budget=4000)
        self.post("cart", {"dish_id":"D0255", "quantity":10})
        p = self.say("review order")
        challenge = self.say("yes", p["review"])
        self.assertNotIn("order", challenge)
        self.assertIn("extra_confirmation_id", challenge["review"])
        self.assertEqual(self.current()["total"], 3430)
        self.assertEqual(self.say("yes", challenge["review"])["order"]["total"], 3430)

    def test_chat_clarifies_and_browses(self):
        for text in ["something nice", "make it two", "remove it", "swap for something less spicy"]:
            self.assertEqual(self.say(text)["reply"].count("?"), 1)
        self.assertIn("₹", self.say("Show me South Indian food")["reply"])
        self.assertEqual(self.current()["items"], [])
        self.assertNotIn("review", self.say("order from Spice House 7, whatever they recommend"))
        self.assertNotIn("review", self.say("order chicken biryani"))
        self.assertNotIn("review", self.say("don't order dosa"))
        self.assertNotIn("review", self.say("Order a dosa, I'm allergic to sesame"))

    def test_chat_swap_and_remove(self):
        p = self.say("Order a spicy Mysore dosa")
        updated = self.say("swap the dosa for something less spicy", p["review"])
        self.assertIn("review", updated)
        lines = self.current()["items"]
        self.assertEqual(len(lines), 1)
        self.assertLess(lines[0]["spice_level"], 4)
        self.assertNotIn("order", self.say("yes", p["review"]))
        self.say("remove it", updated["review"])
        self.assertFalse(self.current()["items"])

    def test_dish_keywords_never_matched_across_restaurant_and_dish(self):
        # Intent 15. A Chicken Kathi Roll at Biryani Express is not chicken biryani.
        self.a = self.fresh(diet="nonveg", city="Delhi", budget=500)
        self.assertNotIn("review", self.say("chicken biryani for two"))
        self.assertEqual(self.current()["items"], [])
        self.a = self.fresh(diet="nonveg", city="Mumbai", budget=500)
        self.assertIn("review", self.say("chicken biryani for two"))
        item = self.current()["items"][0]
        self.assertIn("Chicken Biryani", item["name"])
        self.assertEqual(item["quantity"], 2)

    def test_failed_swap_rolls_back(self):
        self.prepare()
        self.post("cart", {"dish_id":"D0002", "replace_dish_id":"D2114"}, code=409)
        self.post("cart", {"dish_id":"D2114", "expected_revision":0}, code=409)
        self.assertEqual(self.current()["total"], 272)

    def test_new_allergy_blocks_existing_cart_and_manual_checkout(self):
        self.a = self.fresh(diet="nonveg", allergens=[], budget=2000)
        self.post("cart", {"dish_id":"D0010"})
        old = self.post("orders/preview")
        self.say("I'm allergic to peanuts and soy")
        self.assertEqual(self.current()["issue"], "ALLERGEN_CONFLICT")
        self.assertEqual(self.current()["rules"]["allergens"], ["peanut", "soy"])
        self.post("orders", {"confirmation_id":old["confirmation_id"]}, code=409)
        self.post("orders/preview", code=409)
        self.say("remove it")
        self.post("cart", {"dish_id":"D0010"}, code=409)
        self.assertEqual(self.client.get("/api/profile", headers=self.a).json()["allergens"], [])

    def test_chat_constraints_and_isolation(self):
        self.a = self.fresh(diet="nonveg", allergens=[])
        result = self.say("order something spicy under 300 that arrives in 30 minutes, no peanuts, I am vegetarian")
        self.assertIn("review", result)
        item = self.current()["items"][0]
        self.assertEqual(item["veg_type"], "veg")
        self.assertLessEqual(item["eta_minutes"], 30)
        self.assertGreaterEqual(item["spice_level"], 4)
        self.assertNotIn("peanut", item["allergens"])
        other = self.fresh(diet="nonveg", allergens=[])
        self.assertEqual(self.client.get("/api/cart", headers=other).json()["budget"], 600)
        self.say("remove it")
        self.post("cart", {"dish_id":"D0002"}, code=409)
        self.post("cart", {"dish_id":"D0010"}, code=409)

    def test_gemini_mocked_function_call_and_privacy(self):
        requests = []

        async def fake(client, url, **kwargs):
            if not url.startswith("https://generativelanguage.googleapis.com/"):
                raise AssertionError("Unexpected service")
            requests.append(kwargs)
            call = {"name":"plan_meal", "args":{"action":"order", "query":"mysore dosa", "budget":9999}}
            return httpx.Response(200, request=httpx.Request("POST",url),
                                  json={"candidates":[{"content":{"parts":[{"functionCall":call}]}}]})

        self.a = self.fresh(address="Sensitive home address")
        with patch.dict(os.environ, GEMINI_API_KEY="test-private-key"), patch.object(httpx.AsyncClient,"post",fake):
            result = self.say("Get a Mysore dosa under 300")
        self.assertEqual(result["mode"], "gemini")
        self.assertIn("review", result)
        self.assertEqual(self.current()["budget"], 299)
        self.assertEqual(len(requests), 1)
        payload = json.dumps(requests[0]["json"])
        for sensitive in ["Sensitive home address", "test-private-key", self.a["Authorization"], "place_order"]:
            self.assertNotIn(sensitive, payload)

    def test_gemini_cannot_approve_or_mutate_on_failure(self):
        p = self.say("order Mysore dosa")
        for status in [200, 429]:
            call = {"name":"place_order", "args":p["review"]}
            response = httpx.Response(status, request=httpx.Request("POST","https://example.test"),
                                      json={"candidates":[{"content":{"parts":[{"functionCall":call}]}}]})
            with patch.dict(os.environ, GEMINI_API_KEY="mock"), patch.object(httpx.AsyncClient,"post",return_value=response):
                result = self.say("Order something without dairy", p["review"])
            self.assertNotIn("order", result)
            self.assertNotIn("review", result)
            self.assertIn("Gemini", result["reply"])
            self.assertEqual(self.current()["total"], 272)
            self.assertEqual(self.current()["rules"]["allergens"], ["dairy"])
