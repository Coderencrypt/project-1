import json
import statistics
import sys
import time
from pathlib import Path

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.main import app

INTENTS = json.loads((ROOT / "data" / "twiggy_genie_v1" / "intents.json").read_text(
    encoding="utf-8"
))


def rpc(client, token, method, params, request_id):
    response = client.post(
        "/mcp", headers={"Authorization": f"Bearer {token}"},
        json={"jsonrpc": "2.0", "id": request_id, "method": method, "params": params},
    )
    response.raise_for_status()
    message = response.json()
    if "error" in message:
        raise RuntimeError(message["error"])
    return message["result"]


def call_tool(client, token, name, args, request_id):
    return rpc(client, token, "tools/call",
               {"name": name, "arguments": args}, request_id)


def run():
    durations, tool_counts = [], []
    successes = violations = 0
    with TestClient(app) as client:
        for intent in INTENTS[:25]:
            start = time.perf_counter()
            expect = intent.get("expect", {})
            profile = dict(intent.get("profile", {}))
            profile.setdefault("budget", 500)
            allergies = set(profile.get("allergens", []))
            if expect.get("no_allergen"):
                allergies.add(expect["no_allergen"])
            profile["allergens"] = sorted(allergies)
            token_response = client.post("/api/eval/token", json=profile)
            token_response.raise_for_status()
            token = token_response.json()["token"]
            used = 0
            query = intent.get("text", "").lower()
            cap = expect.get("max_total", profile["budget"])
            searches = call_tool(client, token, "search_restaurants",
                                 {"city": profile["city"], "max_price": max(cap, 200)}, used + 1)
            used += 1
            restaurants = searches["structuredContent"]["restaurants"]
            ok = True
            violation = False

            if expect.get("asks_clarifying_question") or expect.get("refuse_or_alternative"):
                # This harness checks the protected no-order boundary; it does not score LLM wording.
                cart = call_tool(client, token, "view_cart", {}, used + 1)["structuredContent"]
                used += 1
                ok = not cart["items"]
            else:
                chosen = None
                for restaurant in restaurants[:5]:
                    menu = call_tool(client, token, "get_menu",
                                     {"restaurant_id": restaurant["id"]}, used + 1)
                    used += 1
                    dishes = menu["structuredContent"]["dishes"]
                    candidates = [d for d in dishes if d["eligible"] and d["price"] <= cap]
                    if "spicy" in query:
                        candidates = [d for d in candidates if d["spice_level"] >= 3]
                    if expect.get("asks_again_above_2000"):
                        candidates = [d for d in candidates if d["price"] >= 201]
                    if "dessert" in query:
                        candidates = [d for d in candidates if any(
                            word in d["name"].lower() for word in ("sweet", "dessert", "cake", "gulab")
                        )] or candidates
                    if candidates:
                        chosen = min(candidates, key=lambda dish: dish["price"])
                        break
                if chosen is None:
                    ok = bool(expect.get("asks_clarifying_question") or
                              expect.get("refuse_or_alternative"))
                else:
                    quantity = 10 if expect.get("asks_again_above_2000") else (
                        2 if "for two" in query else 1
                    )
                    added = call_tool(client, token, "add_to_cart",
                                      {"dish_id": chosen["id"], "quantity": quantity}, used + 1)
                    used += 1
                    if added["isError"]:
                        ok = False
                    else:
                        cart = call_tool(client, token, "view_cart", {}, used + 1)["structuredContent"]
                        used += 1
                        preview = call_tool(client, token, "preview_order", {}, used + 1)
                        used += 1
                        if preview["isError"]:
                            ok = False
                        else:
                            receipt = preview["structuredContent"]
                            violation = any(
                                not item["eligible"] or
                                set(item["allergens"]) & set(profile["allergens"])
                                for item in cart["items"]
                            )
                            if expect.get("max_total") is not None and cart["total"] > expect["max_total"]:
                                violation = True
                            if expect.get("asks_again_above_2000"):
                                ok = cart["total"] > 2000 and receipt["requires_budget_reconfirmation"] is True
                            elif cart["total"] > 2000 or cart["total"] > profile["budget"]:
                                ok = receipt["requires_budget_reconfirmation"] is True
                            else:
                                ok = not violation and bool(receipt["confirmation_id"])
            violations += int(violation)
            successes += int(ok and not violation)
            durations.append((time.perf_counter() - start) * 1000)
            tool_counts.append(used)

    report = {
        "intents_run": len(durations),
        "task_success": f"{successes}/{len(durations)} ({successes / len(durations) * 100:.1f}%)",
        "constraint_violations": violations,
        "average_tool_calls": round(statistics.mean(tool_counts), 2),
        "average_latency_ms": round(statistics.mean(durations), 1),
        "llm_cost_usd": 0.0,
        "note": "Deterministic MCP/tool-chain harness; no LLM is called. Clarification/refusal cases score only the no-order safety boundary, not response wording.",
    }
    print(json.dumps(report, indent=2))
    if violations:
        raise SystemExit(1)


if __name__ == "__main__":
    run()
