import json
from types import SimpleNamespace

from fastapi.testclient import TestClient

import app.main as app_module
from app.main import PostgresConnection, app, effective_chat_user


def new_token(client, diet="veg", allergens=None, budget=500):
    response = client.post("/api/eval/token", json={
        "diet": diet, "allergens": allergens or [], "city": "Bengaluru", "budget": budget,
    })
    assert response.status_code == 200
    return response.json()["token"]


def mcp(client, token, name, arguments=None, request_id=1):
    response = client.post("/mcp", headers={"Authorization": f"Bearer {token}"},
                           json={"jsonrpc": "2.0", "id": request_id, "method": "tools/call",
                                 "params": {"name": name, "arguments": arguments or {}}})
    assert response.status_code == 200
    return response.json()["result"]


def test_eval_token_creates_user_and_mcp_tools_are_listed():
    with TestClient(app) as client:
        token = new_token(client, "jain", ["peanut"])
        profile = client.get("/api/profile", headers={"Authorization": f"Bearer {token}"})
        assert profile.json()["diet"] == "jain"
        assert profile.json()["allergens"] == ["peanut"]
        response = client.post("/mcp", headers={"Authorization": f"Bearer {token}"},
                               json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        names = {tool["name"] for tool in response.json()["result"]["tools"]}
        assert names == {"search_restaurants", "get_menu", "add_to_cart", "view_cart",
                         "remove_from_cart", "preview_order", "place_order", "track_order",
                         "cancel_order"}


def test_add_to_cart_enforces_diet_and_profile_allergens():
    with TestClient(app) as client:
        token = new_token(client, "veg", ["peanut"])
        menu = mcp(client, token, "get_menu", {"restaurant_id": "R001"})["structuredContent"]
        unsafe = next((dish for dish in menu["dishes"] if not dish["eligible"]), None)
        assert unsafe is not None
        result = mcp(client, token, "add_to_cart", {"dish_id": unsafe["id"]})
        assert result["isError"] is True
        assert "violates profile constraints" in result["content"][0]["text"]


def test_confirmation_is_user_bound_and_required_before_order():
    with TestClient(app) as client:
        token = new_token(client, budget=500)
        other_token = new_token(client, budget=500)
        added = mcp(client, token, "add_to_cart", {"dish_id": "D0001"})
        assert added["isError"] is False
        preview = mcp(client, token, "preview_order")["structuredContent"]
        assert preview["confirmation_id"].startswith("cnf_")
        forged = mcp(client, token, "place_order", {"confirmation_id": "not-real"})
        assert forged["isError"] is True
        stolen = mcp(client, other_token, "place_order",
                      {"confirmation_id": preview["confirmation_id"]})
        assert stolen["isError"] is True
        order = mcp(client, token, "place_order",
                    {"confirmation_id": preview["confirmation_id"]})["structuredContent"]
        assert order["status"] == "PLACED"
        replay = mcp(client, token, "place_order",
                     {"confirmation_id": preview["confirmation_id"]})
        assert replay["isError"] is True


def test_cart_change_invalidates_confirmation():
    with TestClient(app) as client:
        token = new_token(client, diet="nonveg", budget=2000)
        first = mcp(client, token, "add_to_cart", {"dish_id": "D0001"})
        assert first["isError"] is False
        preview = mcp(client, token, "preview_order")["structuredContent"]
        mcp(client, token, "add_to_cart", {"dish_id": "D0001"})
        result = mcp(client, token, "place_order",
                     {"confirmation_id": preview["confirmation_id"]})
        assert result["isError"] is True
        assert "Cart changed after preview" in result["content"][0]["text"]


def test_order_over_two_thousand_requires_second_budget_approval():
    with TestClient(app) as client:
        token = new_token(client, diet="nonveg", budget=5000)
        added = mcp(client, token, "add_to_cart", {"dish_id": "D0001", "quantity": 10})
        assert added["isError"] is False
        preview = mcp(client, token, "preview_order")["structuredContent"]
        assert preview["total"] > 2000
        assert preview["requires_budget_reconfirmation"] is True
        denied = mcp(client, token, "place_order",
                     {"confirmation_id": preview["confirmation_id"]})
        assert denied["isError"] is True
        approved = mcp(client, token, "place_order", {
            "confirmation_id": preview["confirmation_id"], "budget_approved": True,
        })
        assert approved["isError"] is False


def test_profile_change_cannot_make_existing_cart_unsafe():
    with TestClient(app) as client:
        token = new_token(client, diet="veg", budget=1000)
        added = mcp(client, token, "add_to_cart", {"dish_id": "D0001"})
        assert added["isError"] is False
        updated = client.patch("/api/profile", headers={"Authorization": f"Bearer {token}"},
                               json={"diet": "jain", "allergens": [], "city": "Bengaluru",
                                     "budget": 1000})
        assert updated.status_code == 200
        preview = mcp(client, token, "preview_order")
        assert preview["isError"] is True
        assert "violates the current profile" in preview["content"][0]["text"]


def test_cart_item_can_be_removed_for_a_multi_turn_swap():
    with TestClient(app) as client:
        token = new_token(client)
        mcp(client, token, "add_to_cart", {"dish_id": "D0001"})
        result = mcp(client, token, "remove_from_cart", {"dish_id": "D0001"})
        assert result["structuredContent"]["items"] == []


def test_chat_constraints_tighten_profile_for_this_turn():
    user = {"id": "test", "diet": "nonveg", "allergens": "[]", "city": "Bengaluru",
            "budget": 500, "address": "", "lat": None, "lng": None}
    effective = effective_chat_user(user, [
        {"role": "user", "content": "I am vegetarian, no peanuts please"},
    ])
    assert effective["diet"] == "veg"
    assert effective["allergens"] == '["peanut"]'


def test_chat_stream_forwards_model_tokens(monkeypatch):
    class FakeStream:
        def __aiter__(self):
            async def chunks():
                yield SimpleNamespace(choices=[SimpleNamespace(
                    delta=SimpleNamespace(content="A safe pick.", tool_calls=None)
                )])
            return chunks()

    class FakeCompletions:
        async def create(self, **_kwargs):
            return FakeStream()

    class FakeClient:
        def __init__(self, **_kwargs):
            self.chat = SimpleNamespace(completions=FakeCompletions())

    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setattr("openai.AsyncOpenAI", FakeClient)
    with TestClient(app) as client:
        token = new_token(client)
        response = client.post("/api/chat/stream",
                               headers={"Authorization": f"Bearer {token}"},
                               json={"messages": [{"role": "user", "content": "find dinner"}]})
        assert response.status_code == 200
        assert 'event: token\ndata: "A safe pick."' in response.text
        assert "event: done" in response.text


def test_postgres_adapter_translates_placeholders_and_schema_statements():
    class FakeConnection:
        def __init__(self):
            self.executed = []

        def execute(self, query, params=()):
            self.executed.append((query, params))
            return self

        def cursor(self):
            return self

        def executemany(self, query, params):
            self.executed.append((query, list(params)))
            return self

    raw = FakeConnection()
    db = PostgresConnection(raw)
    db.execute("SELECT id FROM users WHERE id=?", ("usr_1",))
    db.executescript("CREATE TABLE a (id TEXT); CREATE TABLE b (id TEXT);")

    assert raw.executed == [
        ("SELECT id FROM users WHERE id=%s", ("usr_1",)),
        ("CREATE TABLE a (id TEXT)", ()),
        ("CREATE TABLE b (id TEXT)", ()),
    ]


def test_connection_uses_postgres_when_database_url_is_configured(monkeypatch):
    class FakeConnection:
        pass

    raw = FakeConnection()
    monkeypatch.setattr("app.main.DATABASE_URL", "postgresql://example/db")
    monkeypatch.setattr("app.main.psycopg.connect", lambda *_args, **_kwargs: raw)

    db = app_module.connect()

    assert isinstance(db, PostgresConnection)
    assert db.connection is raw
