import importlib.util
import pytest
from fastapi.testclient import TestClient
from app import create_app


@pytest.mark.skipif(
    not importlib.util.find_spec("prometheus_client"), reason="optional monitoring"
)
def test_metrics(tmp_path, monkeypatch):
    monkeypatch.setenv("ZHIYE_METRICS", "1")
    with TestClient(create_app(tmp_path)) as c:
        c.post("/api/chat", json={"text": "我的申请"})
        body = c.get("/metrics").text
        assert 'zhiye_requests_total{status="200"} 1.0' in body
        assert "我的申请" not in body


@pytest.mark.skipif(not importlib.util.find_spec("celery"), reason="optional worker")
def test_worker(monkeypatch):
    from extensions import worker

    got = []
    monkeypatch.setattr(worker, "run", lambda path, split: got.append(split))
    worker.evaluate.apply(args=("dev",), throw=True)
    assert got == ["dev"]
    with pytest.raises(ValueError):
        worker.evaluate.run("../bad")
