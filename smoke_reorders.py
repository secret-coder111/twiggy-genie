"""Exercise both repeat commands on a fresh guest with three simulated deliveries."""
import argparse
import time

import httpx

from deployment_health import wait_for_service


def verify(client):
    def request(method, path, **data):
        return client.request(method, "/api/" + path, json=data or None).raise_for_status().json()

    def place(dish_id):
        request("POST", "cart", dish_id=dish_id)
        preview = request("POST", "orders/preview")
        assert not preview["requires_extra_confirmation"]
        return request("POST", "orders", confirmation_id=preview["confirmation_id"])["order_id"]

    profile = dict(city="Bengaluru", budget=600, diet="veg", allergens=[])
    token = request("POST", "eval/token", **profile)["token"]
    client.headers["Authorization"] = "Bearer " + token
    place("D2114")
    old = place("D2114")
    profile["city"] = "Hyderabad"
    request("PUT", "profile", **profile)
    local = place("D0079")
    print("Waiting for two Bengaluru and one Hyderabad practice delivery", flush=True)
    deadline = time.monotonic() + 130
    while True:
        past = request("GET", "orders")
        if len(past["orders"]) == 3 and all(o["status"] == "DELIVERED" for o in past["orders"]):
            break
        if time.monotonic() >= deadline:
            raise TimeoutError("The simulated deliveries did not finish in time")
        time.sleep(5)
    assert past["usual_id"] == past["latest_delivered_id"] == local
    assert {o["city"] for o in past["orders"]} == {"Bengaluru", "Hyderabad"}
    for message in ("order as usual", "repeat my previous order"):
        # A stale tracking ID must not override either command.
        result = request("POST", "chat", message=message, order_id=old)
        assert [e["name"] for e in result["trace"]] == ["view_cart", "repeat_order", "preview_order"]
        assert "review" in result and "order" not in result
        cart = request("GET", "cart")
        assert cart["total"] == 286 and [(i["id"], i["quantity"]) for i in cart["items"]] == [("D0079", 1)]
        request("POST", "chat", message="no", review=result["review"])
        request("POST", "cart", dish_id="D0079", mode="remove")
        print(message, "OK · Hyderabad · Rs 286 · preview declined")
    explicit = request("POST", "chat", message="repeat this order", order_id=old)
    assert "review" not in explicit and not request("GET", "cart")["items"]
    assert len(request("GET", "orders")["orders"]) == 3
    print("Cross-city repeat rejected, no duplicate orders")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url")
    if not __debug__:
        parser.error("Run without -O so verification checks are enabled")
    base = parser.parse_args().url.rstrip("/")
    wait_for_service(base)
    with httpx.Client(base_url=base, timeout=60, trust_env=False) as client:
        verify(client)
