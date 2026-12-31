from backend.agents.agents import supervisor


def test_gate_and_retry():
    seen = []

    def call(q):
        seen.append(q)
        if len(seen) == 1:
            raise TimeoutError
        return {"answer": q}

    graph = supervisor(lambda *_: "bad", call, call, call)
    state = graph.invoke({"question": "IT-101？请求量？仓库访问", "gate": True})
    assert state["pending"] and not seen
    out = graph.invoke(dict(state, approved=True))
    assert len(seen) == 4 and "Retry" in out["path"] and "Analysis" in out["path"]
    assert len(out["results"]) == 3


def test_no_evidence():
    def call(q):
        return {"sources": [], "answer": "not verified"}

    out = supervisor(lambda *_: "bad", call, call, call).invoke({"question": "上线"})
    assert "Replan" in out["path"] and "缺少" in out["answer"]
    assert "生产发布" in out["plan"][0]["question"]


def test_rate_limit_and_trace(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from redis import RedisError

    from backend.api.monitoring import buckets, install, request_id

    monkeypatch.setenv("KB_RPM", "1")
    demo = FastAPI()
    install(demo)

    @demo.post("/sample")
    def sample():
        return {"id": request_id.get()}

    @demo.get("/disabled")
    def disabled():
        raise RedisError

    buckets.clear()
    with TestClient(demo) as c:
        r = c.post("/sample")
        assert r.json()["id"] == r.headers["X-Request-ID"]
        assert c.post("/sample").status_code == 429
        assert c.get("/disabled").status_code == 503
    buckets.clear()


def test_approval_scope(monkeypatch):
    import pytest
    from fastapi import HTTPException

    from backend.api import app
    from backend.agents.agents import pending
    from backend.api.app import Collaboration, assistant

    monkeypatch.setattr(app, "generate", lambda *_: "bad")
    first = Collaboration(q="IT-101？IT-102？IT-103", session="example")
    a = assistant(first, "member")
    assert not a["results"]
    confirmed = first.model_copy(update={"approval": a["approval"]})
    with pytest.raises(HTTPException):
        assistant(confirmed, "admin")
    result = assistant(confirmed, "member")
    assert (
        len(result["results"]) == 3
        and result["results"][1]["output"]["status"] == "denied"
    )
    assert a["approval"] not in pending
    with pytest.raises(HTTPException):
        assistant(confirmed, "member")
