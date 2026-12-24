"""Exercise real authenticated streams, accelerating only the simulator clock between reads."""
import json
import time
from unittest.mock import patch

from backend import auth, commerce
from backend.db import transaction


class TrackingCases:
    def stream(self, oid, headers=None):
        result = self.client.get(f"/api/orders/{oid}/events", headers=headers or self.a)
        self.assertEqual(result.status_code, 200)
        self.assertTrue(result.headers["content-type"].startswith("text/event-stream"))
        self.assertIn("no-store", result.headers["cache-control"])
        self.assertEqual(result.headers["x-accel-buffering"], "no")
        self.assertTrue(result.text.endswith("\n\n"))
        return result.text

    def test_stream_auth_and_ownership(self):
        oid = self.delivered("D2114")
        url = f"/api/orders/{oid}/events"
        self.assertEqual(self.client.get(url).status_code, 401)
        self.assertEqual(self.client.get(url, headers=self.fresh()).status_code, 404)
        self.assertEqual(self.client.get("/api/orders/missing/events", headers=self.a).status_code, 404)
        self.assertIn("DELIVERED", self.stream(oid))

    def test_stream_lifecycle_deduplication_and_reconnect(self):
        oid = self.post("orders", self.prepare())["order_id"]
        ages = iter([0, 11, 15, 26, 51, 91])

        def advance(_delay):
            with transaction(write=True) as db:
                db.execute("UPDATE orders SET placed=? WHERE id=?", int(time.time()) - next(ages), oid)

        with patch("backend.tracking.sleep", side_effect=advance):
            stream = self.stream(oid)
        expected = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]
        records = [json.loads(line[6:]) for line in stream.splitlines() if line.startswith("data: ")]
        self.assertEqual(records, [{"order_id": oid, "status": status} for status in expected])
        self.assertEqual(stream.count("event: status"), 5)
        final = self.stream(oid)
        self.assertIn("DELIVERED", final)
        self.assertEqual(final.count("event: status"), 1)

    def test_stream_cancellation_from_another_request(self):
        oid = self.post("orders", self.prepare())["order_id"]

        def cancel(_delay):
            with transaction(write=True) as db:
                user = auth.identity(db, self.a["Authorization"], lock=True)
                commerce.track(db, user, oid, cancel=True)

        with patch("backend.tracking.sleep", side_effect=cancel):
            stream = self.stream(oid)
        self.assertIn("PLACED", stream)
        self.assertIn("CANCELLED", stream)
        self.assertEqual(stream.count("event: status"), 2)
        self.assertEqual(self.stream(oid).count("event: status"), 1)

    def test_stream_stops_after_revocation(self):
        oid = self.post("orders", self.prepare())["order_id"]

        def revoke(_delay):
            with transaction(write=True) as db:
                db.execute("DELETE FROM sessions WHERE digest=?", auth.digest(self.a["Authorization"].split()[1]))

        with patch("backend.tracking.sleep", side_effect=revoke):
            stream = self.stream(oid)
        self.assertEqual(stream.count("event: status"), 1)
        self.assertTrue(stream.endswith("event: unavailable\ndata: {}\n\n"))
        self.assertEqual(self.client.get(f"/api/orders/{oid}/events", headers=self.a).status_code, 401)
