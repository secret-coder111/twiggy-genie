"""Verify a running Gemini deployment using fresh demo users and one simulated order."""
import argparse
import json
import time

import httpx

from deployment_health import wait_for_service


def guest(client, city):
    profile = dict(city=city, diet="nonveg", allergens=[], budget=600)
    if city == "Bengaluru":
        profile.update(diet="veg", allergens=["peanut"])
    token = client.post("/api/eval/token", json=profile).raise_for_status().json()["token"]
    return {"Authorization": "Bearer " + token}


def verify(client):
    def get(path, headers):
        return client.get(path, headers=headers).raise_for_status().json()

    def chat(headers, message, **extra):
        return client.post("/api/chat", headers=headers, json={"message": message, **extra}
                           ).raise_for_status().json()

    health = get("/health", {})
    assert [health[k] for k in ("status", "restaurants", "cities", "dishes")] == ["ok", 120, 6, 3000]
    assert get("/api/chat/mode", {})["mode"] == "gemini"
    assert client.get("/api/cart").status_code == 401
    print("Catalogue counts and anonymous access check OK")

    mumbai = guest(client, "Mumbai")
    sweets = "bhai mere ko meetha khana under 500 ruppess suggest me top 3 dishes"
    for query in (sweets, "tell me some sweet dishes under 600 ruppes", "मुझे कुछ मीठा दिखाओ"):
        result = chat(mumbai, query)
        assert result.get("reason") == "desserts_unavailable_in_city"
        assert "Mumbai" in result["reply"] and "choice_id" not in result
    assert not get("/api/cart", mumbai)["items"]
    delhi = guest(client, "Delhi")
    assert chat(delhi, sweets).get("choice_count") == 3
    assert not get("/api/cart", delhi)["items"]
    print("Mumbai dessert availability and Delhi suggestions OK")

    practice = guest(client, "Bengaluru")
    ideas = chat(practice, "Abhi kya khaun?")
    assert ideas.get("source") == "mealtime" and "IST" in ideas["reply"]
    assert 1 <= ideas["choice_count"] <= 3 and "review" not in ideas
    assert not get("/api/cart", practice)["items"]
    print("Hinglish time-based suggestions OK", ideas["reply"].splitlines()[0])

    client.post("/api/cart", headers=practice, json={"dish_id":"D1815"}).raise_for_status()
    two = chat(practice, "make it two")
    original = get("/api/cart", practice)
    assert original["total"] == 544 and "review" in two
    wrong = chat(practice, "swap the dosa for something less spicy", review=two["review"])
    assert "review" not in wrong and get("/api/cart", practice) == original
    swapped = chat(practice, "swap the paneer for something less spicy")
    cart = get("/api/cart", practice)
    assert "review" in swapped and len(cart["items"]) == 1
    assert cart["items"][0]["quantity"] == 2 and cart["items"][0]["spice_level"] < 4
    assert cart["total"] <= 600 and not get("/api/orders", practice)["orders"]
    chat(practice, "no", review=swapped["review"])
    print("Quantity, named swap, clarification and consent OK")

    user = guest(client, "Bengaluru")
    with client.stream("POST", "/api/chat", headers={**user, "Accept": "application/x-ndjson"},
                       json={"message": "Order a spicy Mysore dosa under ₹300 in 30 minutes"}) as response:
        response.raise_for_status()
        events = [json.loads(line) for line in response.iter_lines() if line]
    answer = events[-1]
    assert answer["type"] == "result" and answer["mode"] == "gemini"
    assert not answer.get("error") and not answer.get("source"), "Gemini unavailable or fallback used"
    assert any(e.get("name") == "search_restaurants" for e in events[:-1])
    parts = [e["text"] for e in events[:-1] if e["type"] == "delta"]
    assert parts and answer["reply"].startswith("".join(parts)), "Missing or inconsistent streamed reply"
    assert "confirmation_id" not in json.dumps(events[:-1])
    if answer.get("choice_id"):
        answer = chat(user, "option 1", choice_id=answer["choice_id"])
    cart = get("/api/cart", user)
    assert [(d["id"], d["quantity"]) for d in cart["items"]] == [("D2114", 1)]
    assert cart["total"] == 272 and answer.get("review")
    assert not get("/api/orders", user)["orders"]
    print("Gemini tool stream and Rs 272 preview without checkout OK")

    placed = chat(user, "yes", review=answer["review"])
    oid = placed["order"]["order_id"]
    path = f"/api/orders/{oid}"
    start = time.monotonic()
    statuses = []
    with client.stream("GET", path + "/events", headers=user) as response:
        response.raise_for_status()
        assert response.headers["content-type"].startswith("text/event-stream")
        for line in response.iter_lines():
            if time.monotonic() - start > 120:
                raise TimeoutError("Delivery took longer than two minutes")
            if line.startswith("data:"):
                event = json.loads(line[5:])
                assert event["order_id"] == oid
                statuses.append(event["status"])
                print(f"{time.monotonic() - start:.1f}s", statuses[-1])
    assert statuses == ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]
    assert client.get(path, headers=delhi).status_code == 404
    assert client.get(path + "/events", headers=delhi).status_code == 404
    history = get("/api/orders", user)
    assert len(history["orders"]) == 1 and history["usual_id"] == oid
    assert not get("/api/cart", user)["items"]
    print("Delivery, order history, cart reset and cross-user isolation OK")

    repeated = chat(user, "order as usual", order_id=oid)
    assert [e["name"] for e in repeated["trace"]] == ["view_cart", "repeat_order", "preview_order"]
    assert "order" not in repeated and repeated["review"] != answer["review"]
    restored = get("/api/cart", user)
    assert restored["total"] == 272 and restored["items"] == cart["items"]
    chat(user, "no", review=repeated["review"])
    assert len(get("/api/orders", user)["orders"]) == 1
    print("Order as usual restored the delivered meal for review without a second order")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url", help="Base URL of your running Twiggy service")
    if not __debug__:
        parser.error("Run without -O so verification checks are enabled")
    base = parser.parse_args().url.rstrip("/")
    wait_for_service(base)
    with httpx.Client(base_url=base, timeout=120, trust_env=False) as client:
        verify(client)
