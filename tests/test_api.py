import json

from .conftest import ADMIN, auth, chat_body


def kill(client, name, fail=True):
    r = client.post(f"/admin/providers/{name}/fail", json={"fail": fail}, headers=ADMIN)
    assert r.status_code == 200


def test_requires_api_key(client):
    r = client.post("/v1/chat/completions", json=chat_body())
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "invalid_api_key"
    r = client.post("/v1/chat/completions", json=chat_body(), headers=auth("wrong"))
    assert r.status_code == 401


def test_chat_completion_ok(client):
    r = client.post("/v1/chat/completions", json=chat_body(text="ping"), headers=auth())
    assert r.status_code == 200
    assert "ping" in r.json()["choices"][0]["message"]["content"]
    assert r.json()["usage"]["total_tokens"] > 0
    assert r.headers["x-gateway-provider"] == "mock-a"
    assert r.headers["x-gateway-fallback"] == "false"


def test_unknown_model_is_404(client):
    r = client.post("/v1/chat/completions", json=chat_body(model="nope"), headers=auth())
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "model_not_found"


def test_failover_to_secondary_and_circuit_opens(client):
    kill(client, "mock-a")
    r = client.post("/v1/chat/completions", json=chat_body(), headers=auth())
    assert r.status_code == 200
    assert r.headers["x-gateway-provider"] == "mock-b"
    assert r.headers["x-gateway-fallback"] == "true"
    assert r.headers["x-gateway-attempts"] == "3"  # mock-a x2 (retry), then mock-b

    status = client.get("/admin/status", headers=ADMIN).json()
    assert status["providers"]["mock-a"]["circuit"] == "open"

    r = client.post("/v1/chat/completions", json=chat_body(), headers=auth())  # mock-a is skipped without a call
    assert r.headers["x-gateway-provider"] == "mock-b"
    assert r.headers["x-gateway-attempts"] == "2"


def test_all_providers_down_is_502(client):
    kill(client, "mock-a")
    kill(client, "mock-b")
    r = client.post("/v1/chat/completions", json=chat_body(), headers=auth())
    assert r.status_code == 502
    assert r.json()["error"]["code"] == "all_providers_failed"


def test_rate_limit_returns_429_with_retry_after(client):
    codes = [client.post("/v1/chat/completions", json=chat_body("solo"), headers=auth("sk-tiny")).status_code for _ in range(3)]
    assert codes == [200, 200, 429]
    r = client.post("/v1/chat/completions", json=chat_body("solo"), headers=auth("sk-tiny"))
    assert r.status_code == 429
    assert int(r.headers["retry-after"]) >= 1


def test_model_allow_list(client):
    r = client.post("/v1/chat/completions", json=chat_body("demo"), headers=auth("sk-tiny"))
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "model_not_allowed"


def test_budget_exhaustion_returns_402(client):
    first = client.post("/v1/chat/completions", json=chat_body("solo"), headers=auth("sk-broke"))
    assert first.status_code == 200  # the budget is checked before a request, charged after it
    second = client.post("/v1/chat/completions", json=chat_body("solo"), headers=auth("sk-broke"))
    assert second.status_code == 402
    assert second.json()["error"]["code"] == "budget_exceeded"


def _sse_text(body: str) -> str:
    out = []
    for line in body.splitlines():
        if line.startswith("data: ") and line != "data: [DONE]":
            for choice in json.loads(line[6:]).get("choices", []):
                out.append(choice["delta"].get("content") or "")
    return "".join(out)


def test_streaming(client):
    r = client.post("/v1/chat/completions", json=chat_body(stream=True, text="stream me"), headers=auth())
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/event-stream")
    assert r.text.rstrip().endswith("data: [DONE]")
    assert "stream me" in _sse_text(r.text)


def test_streaming_fails_over_before_first_chunk(client):
    kill(client, "mock-a")
    r = client.post("/v1/chat/completions", json=chat_body(stream=True), headers=auth())
    assert r.status_code == 200
    assert r.headers["x-gateway-provider"] == "mock-b"
    assert "mock-b" in _sse_text(r.text)


def test_models_endpoint_respects_allow_list(client):
    main = {m["id"] for m in client.get("/v1/models", headers=auth()).json()["data"]}
    tiny = {m["id"] for m in client.get("/v1/models", headers=auth("sk-tiny")).json()["data"]}
    assert main == {"demo", "solo"}
    assert tiny == {"solo"}


def test_metrics_and_health(client):
    client.post("/v1/chat/completions", json=chat_body(), headers=auth())
    text = client.get("/metrics").text
    assert "llm_gateway_requests_total" in text
    assert "llm_gateway_circuit_state" in text
    assert client.get("/health").json()["status"] == "ok"
    assert client.get("/ready").status_code == 200


def test_admin_requires_admin_key(client):
    assert client.get("/admin/status").status_code == 401
    assert client.get("/admin/status", headers=auth()).status_code == 401
    assert client.get("/admin/status", headers=ADMIN).status_code == 200
