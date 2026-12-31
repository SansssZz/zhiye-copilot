import json
from types import SimpleNamespace

import httpx
import pytest
from fastapi import HTTPException

from backend.tools import connectors
from backend.business import office
from backend.database.database import connect
from backend.memory.dialogue import Chat
from backend.business.office import run, transition


@pytest.fixture
def store(tmp_path):
    db = connect(tmp_path)
    office.init(db)
    yield SimpleNamespace(db=db, visible=lambda _: [], encode=None)
    db.close()


def test_approval(store, monkeypatch):
    monkeypatch.setattr(office, "mcp", lambda *args: {"weekday": "周一"})
    d = run(store, "E001", "申请明天一天年假，原因：休息", "leave", "test")["draft"][
        "id"
    ]
    for who, action in [("E002", "submit"), ("admin", "approve")]:
        with pytest.raises(HTTPException):
            transition(store.db, who, d, action)
    transition(store.db, "E001", d, "submit")
    with pytest.raises(HTTPException):
        transition(store.db, "E001", d, "approve")
    for _ in range(2):
        assert transition(store.db, "admin", d, "approve")["state"] == "approved"
    assert "8 天" in run(store, "E001", "年假余额", "balance", "test")["answer"]
    assert not office.applications(store.db, "E002")


def test_observe(store):
    answers = iter(["balance", "attendance"])
    output = run(store, "E001", "年假余额", "balance", "test", lambda *a: next(answers))
    assert "Observe" in output["path"] and "09:12" in output["answer"]


def test_timeout(store, monkeypatch):
    def down(*a):
        raise TimeoutError

    monkeypatch.setattr(office, "mcp", down)
    v = run(store, "E001", "申请明天年假，原因：个人事务", "leave", "test")
    assert not v["draft"] and v["path"].count("Retry") == 1


@pytest.mark.parametrize("name", ["deepseek", "openai"])
def test_cloud(store, monkeypatch, name):
    url, key, model = connectors.providers[name]
    monkeypatch.setenv(key, "fake")
    monkeypatch.setenv(model, "test-model")

    def mock(endpoint, **kw):
        assert endpoint == url
        assert "secret_note" not in json.dumps(kw)
        return httpx.Response(
            200,
            json={
                "usage": {"total_tokens": 40},
                "choices": [{"message": {"content": "balance"}}],
            },
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr(httpx, "post", mock)
    b = Chat(
        q="查询年假余额",
        provider=name,
        device="a" * 32,
        session="s",
        public_text=True,
        cloud_plan=True,
    )
    state = {"limit": 6000, "calls": 0, "used": 0}
    with pytest.raises(HTTPException):
        office.dispatch(store, "E001", b, {}, None, state)
    assert (
        office.dispatch(store, "admin", b, {"summary": "secret_note"}, None, state)[
            "skill"
        ]
        == "balance"
    )
    assert state["used"] == 40

    def fail(*a, **kw):
        raise httpx.ConnectError("offline")

    monkeypatch.setattr(httpx, "post", fail)
    assert (
        "回退"
        in office.dispatch(store, "admin", b, {}, lambda *a: "ok", state)["strategy"]
    )


def test_demo(store):
    assert run(store, "E001", "帮我申请补卡", "repair", "test")["draft"] is None
    r = run(store, "E002", "创建工单", "ticket", "test")
    transition(store.db, "E002", r["draft"]["id"], "cancel")
    with pytest.raises(HTTPException):
        transition(store.db, "E002", r["draft"]["id"], "submit")
