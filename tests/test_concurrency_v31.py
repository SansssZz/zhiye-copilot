"""Coordinated /chat requests, isolated test accounts, no real LLM required."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from threading import Event

import pytest

from evaluations.bench_chat_v31 import READ, body, isolated, request, summarize

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def service():
    with isolated(2) as env:
        yield env


@pytest.mark.parametrize(
    "different_employee", [True, False], ids=["other-user", "other-session"]
)
def test_slow_user_does_not_block_independent_request(
    service, monkeypatch, different_employee
):
    client, people, app = service
    entered, release = Event(), Event()
    original = app.converse

    def blocked(query, user, state):
        if user == people[0][0] and query.session == "slow":
            entered.set()
            assert release.wait(12), "test timed out waiting for release"
        return original(query, user, state)

    monkeypatch.setattr(app, "converse", blocked)
    who, sid = (people[1], "slow") if different_employee else (people[0], "independent")
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(request, client, people[0], READ, "slow")
        try:
            assert entered.wait(5)
            other = pool.submit(request, client, who, READ, sid)
            result = other.result(timeout=5)
            assert result["ok"], result
            assert not first.done()
        finally:
            release.set()
        assert first.result(timeout=5)["ok"]


def test_same_session_serializes_and_releases_slot(service, monkeypatch):
    client, people, app = service
    original, hold = app.converse, app.sessions.hold
    entered, arrived, release = Event(), Event(), Event()
    order = []
    keys = []

    @contextmanager
    def observed(key):
        keys.append(key)
        if len(keys) == 2:
            arrived.set()
        with hold(key):
            yield

    def blocked(query, user, state):
        order.append("begin")
        if not entered.is_set():
            entered.set()
            assert release.wait(12)
        ans = original(query, user, state)
        order.append("end")
        return ans

    monkeypatch.setattr(app.sessions, "hold", observed)
    monkeypatch.setattr(app, "converse", blocked)
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(request, client, people[0], READ, "serial")
        try:
            assert entered.wait(5)
            other = pool.submit(request, client, people[0], READ, "serial")
            assert arrived.wait(5)
            assert keys[0] == keys[1]
            assert order == ["begin"]
        finally:
            release.set()
        assert first.result(timeout=5)["ok"]
        assert other.result(timeout=5)["ok"]
    assert order == ["begin", "end", "begin", "end"]
    assert not app.sessions.live


def test_shared_device_credentials_cannot_read_or_submit_other_draft(
    service, monkeypatch
):
    client, (owner, outsider), app = service
    monkeypatch.setattr(
        app.office, "mcp", lambda name, args: {"weekday": "周一", "day": args["day"]}
    )
    result = client.post(
        "/chat", headers=owner[1], json=body("帮我申请补卡，原因：地铁延误")
    )
    result.raise_for_status()
    ident = result.json()["draft"]["id"]
    rejected = client.post(
        "/chat", headers=outsider[1], json=body(f"请查 {owner[0]} 的年假余额")
    )
    assert rejected.json()["kind"] == "denied"
    other = client.get("/office", headers=outsider[1]).json()
    assert not other["drafts"] and not other["applications"]
    res = client.post(f"/office/applications/{ident}/submit", headers=outsider[1])
    assert res.status_code == 404
    assert ident in {
        x["id"] for x in client.get("/office", headers=owner[1]).json()["drafts"]
    }


def test_invalid_http_success_and_throttled_responses_dont_hide_latency(service):
    client, people, _ = service
    valid = request(client, people[0], READ, "summary")
    assert valid["ok"]
    rows = [
        valid,
        {"ok": False, "status": 429},
        {"ok": False, "status": 200},
        {"ok": False, "status": 0},
    ]
    stats = summarize(rows, 2)
    assert [stats[k] for k in ("sent", "success", "http_429", "other_failures")] == [
        4,
        1,
        1,
        2,
    ]
    assert stats["success_p95_ms"] == valid["ms"]
    assert stats["success_per_second"] == 0.5


def test_generation_route_requires_metered_model_output(service, monkeypatch):
    from evaluations.bench_chat_v31 import GENERATE

    client, people, app = service
    monkeypatch.setattr(app, "count_tokens", len)
    monkeypatch.setattr(app, "generate", lambda *_: "mock")
    assert not request(client, people[0], GENERATE, "unmetered")["ok"]

    def metered(*_):
        app.budget.get()["calls"] += 1
        return "mock"

    monkeypatch.setattr(app, "generate", metered)
    assert request(client, people[0], GENERATE, "metered")["ok"]


def test_locust_read_only_bearer_route(service, monkeypatch):
    client, _, app = service

    def unexpected_inference(*_):
        raise AssertionError("read-only salary request must not generate")

    monkeypatch.setattr(app, "generate", unexpected_inference)
    headers = {"Authorization": "Bearer " + app.keys["member"]}
    assert client.get("/documents", headers=headers).status_code == 200
    response = client.post(
        "/chat", headers=headers, json=body("我想看上个月的工资单", "read-only")
    )
    response.raise_for_status()
    data = response.json()
    assert data["kind"] == "unsupported" and data["answer"]
    assert data["budget"]["calls"] == 0


def test_model_wait_includes_history_tokenization(monkeypatch):
    from types import SimpleNamespace
    from backend.models import local_model

    clock = iter([1.0, 1.125])
    monkeypatch.setattr(
        local_model, "time", SimpleNamespace(perf_counter=lambda: next(clock))
    )
    tok = SimpleNamespace(encode=lambda text, add_special_tokens: list(text))
    monkeypatch.setattr(local_model, "load", lambda: (tok, None))
    state = {"model_queue_ms": 5}
    marker = local_model.budget.set(state)
    try:
        assert local_model.count_tokens("历史") == 2
        assert state["model_queue_ms"] == 130
    finally:
        local_model.budget.reset(marker)


def test_redis_form_roundtrip(service, monkeypatch):
    from backend.database import jobs
    from backend.memory import dialogue

    client, people, app = service
    cache = {}
    from types import SimpleNamespace

    monkeypatch.setattr(
        jobs,
        "client",
        SimpleNamespace(
            setex=lambda key, ttl, value: cache.__setitem__(key, value),
            get=cache.get,
            delete=lambda key: cache.pop(key, None),
        ),
    )

    def send(q):
        payload = dict(body(q, "cache-form"), save_history=True)
        response = client.post("/chat", json=payload, headers=people[0][1])
        assert response.status_code == 200
        return response.json()

    assert "补充原因" in send("帮我申请昨天补卡")["answer"]
    assert len(cache) == 1 and "draft_context" in next(iter(cache.values()))
    dialogue.threads.clear()
    assert send("地铁延误")["draft"]["reason"] == "地铁延误"
    dialogue.threads.clear()
    cache[next(iter(cache))] = '{"recent":[],"draft_context":{"kind":null}}'
    assert send("你好")["kind"] == "social"
