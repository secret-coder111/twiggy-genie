"""Read-only readiness check for command-line tests against a sleeping demo service."""
import time

import httpx


def wait_for_service(url, *, transport=None):
    deadline = time.monotonic() + 100
    with httpx.Client(base_url=url, transport=transport, trust_env=False) as client:
        while True:
            try:
                response = client.get("/health", timeout=max(1, deadline - time.monotonic()))
                if response.status_code not in (502, 503, 504):
                    response.raise_for_status()
                    if response.json().get("status") != "ok":
                        raise RuntimeError("The service failed its health check")
                    return
            except (httpx.TimeoutException, httpx.ConnectError):
                pass
            if time.monotonic() + 5 >= deadline:
                raise TimeoutError("Service did not become ready. No test account was created.")
            print("Waiting for /health before starting tests…", flush=True)
            time.sleep(5)
