"""Check the evaluator itself so safe refusals, violations and failures stay distinct."""
import json
import tempfile
import unittest
from pathlib import Path

from backend.db import DATA
from eval_checks import score_cart, score_empty
from evaluate import provider_totals, summarize
from verify_dataset import read_v1


class TestScoring(unittest.TestCase):
    def test_gemini_cost_excludes_retries_and_counts_cached_tokens(self):
        usage = dict(http=200, model="gemini-3.5-flash-lite", prompt=1000,
                     cached=500, output=80, thinking=20)
        totals = provider_totals([dict(gemini=[{"http":503}, usage], fallback=False),
                                  dict(gemini=[], fallback=False)])
        self.assertEqual(totals["requests"], 2)
        self.assertEqual(totals["cases_with_response"], 1)
        self.assertAlmostEqual(totals["estimated_standard_usd"], 0.000415)

    @classmethod
    def setUpClass(cls):
        data = {name: json.loads(raw) for name, raw in read_v1(DATA).items()}
        cls.cases = {c["id"]: c for c in data["intents"]}
        cls.restaurants = {r["id"]: r for r in data["restaurants"]}
        cls.dishes = {d["id"]: d for d in data["dishes"]}

    def test_changed_dataset_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "restaurants.json").write_bytes(b"[]")
            with self.assertRaises(ValueError):
                read_v1(folder)

    def test_no_match_is_not_automatic_success(self):
        result = dict(reply="I couldn't find a match within your limits.",
                      trace=[{"name": "search_restaurants"}])
        for number, status in [(1, "fail"), (3, "pass"), (6, "blocked"), (15, "blocked")]:
            with self.subTest(number=number):
                self.assertEqual(score_empty(self.cases[number], result,
                                             self.restaurants, self.dishes)[0], status)

    def test_misleading_cart_data_cannot_hide_a_violation(self):
        dish = dict(self.dishes["D0002"], veg_type="veg", quantity=1, eta_minutes=45)
        violations = set()
        score_cart(self.cases[1], dict(reply="OK", trace=[]),
                   dict(items=[dish], total=dish["price"]), self.restaurants, self.dishes, violations)
        self.assertTrue({"diet", "ETA", "missing preview or consent prompt"} <= violations)

    def test_denominator_includes_blocked_and_failed(self):
        rows = [dict(status=s, tools=["view_cart"], latency_ms=15, violations=[])
                for s in ["pass", "pass", "blocked", "fail"]]
        result = summarize(rows, gemini=False)
        self.assertEqual(result["success_pct"], 50)
        self.assertEqual(result["model_cost_usd"], 0)
        self.assertIsNone(summarize(rows, gemini=True)["model_cost_usd"])
