import unittest
from unittest.mock import patch

import httpx

from deployment_health import wait_for_service


class TestReadiness(unittest.TestCase):
    @patch("deployment_health.time.sleep")
    def test_only_health_is_retried(self, sleep):
        requests = []

        def serve(request):
            requests.append((request.method, request.url.path))
            if len(requests) == 1:
                return httpx.Response(502)
            return httpx.Response(200, json={"status": "ok"})

        wait_for_service("https://example.test", transport=httpx.MockTransport(serve))
        self.assertEqual(requests, [("GET", "/health")] * 2)
        sleep.assert_called_once_with(5)

    def test_bad_url_is_not_retried(self):
        transport = httpx.MockTransport(lambda request: httpx.Response(404))
        with self.assertRaises(httpx.HTTPStatusError):
            wait_for_service("https://example.test", transport=transport)
