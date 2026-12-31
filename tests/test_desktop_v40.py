"""Client tests operate on throwaway databases, never on personal state."""

import os
import secrets
import subprocess
import sys

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.business import accounts
from backend.rag.kb import Store
from desktop.server import protect
from launch import configure


@pytest.fixture
def preview(monkeypatch, tmp_path):
    from backend.api import app
    from backend.api.monitoring import buckets
    from backend.database import jobs

    for name in list(os.environ):
        if name.startswith(("KB_", "ZHIYE_", "LANGFUSE_")):
            monkeypatch.delenv(name)
    for k, v in {
        "KB_PROFILE": "preview",
        "KB_WARMUP": "0",
        "KB_GROUNDED": "1",
        "KB_PATH": str(tmp_path),
        "KB_ACCOUNTS": str(tmp_path / "accounts"),
        "KB_RPM": "400",
    }.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setattr(jobs, "client", None)
    monkeypatch.setattr(
        app, "generate", lambda *_a, **_k: pytest.fail("model called in preview")
    )
    buckets.clear()
    with TestClient(app.app, headers={"X-Zhiye": "1"}) as c:

        def login(user):
            lines = (
                (tmp_path / "accounts" / "初始账号.txt")
                .read_text(encoding="utf-8")
                .splitlines()[1:]
            )
            values = {line.split()[1]: line.split()[2] for line in lines}
            assert (
                c.post(
                    "/login", json={"employee": user, "password": values[user]}
                ).status_code
                == 200
            )

        login("E001")
        yield c, login
    buckets.clear()


def turn(c, q, **fields):
    data = {"device": "a" * 32, "q": q, "session": "work", **fields}
    res = c.post("/chat", json=data)
    assert res.status_code == 200, res.text
    return res.json()


def test_offline_evidence_and_unavailable(preview):
    c, _ = preview
    assert c.get("/ready").json()["inference"] == "off"
    assert c.get("/capabilities").json()["desktop"] is False
    assert c.post("/desktop/session/A001").status_code == 404
    a = turn(c, "新员工如何申请仓库权限？")
    assert "仓库负责人" in a["card"]["answer"]
    assert a["card"]["docs"][0]["name"] == "仓库访问.md"
    assert a["budget"]["calls"] == 0
    assert "薪资系统" in turn(c, "帮我查上个月的工资单")["answer"]
    assert turn(c, "讲个笑话")["kind"] == "unsupported"
    assert "今日模拟打卡记录" in turn(c, "我今天打卡了吗？")["answer"]
    assert (
        c.post(
            "/chat",
            json={
                "device": "a" * 32,
                "session": "work",
                "q": "test",
                "provider": "openai",
                "public_text": True,
            },
        ).status_code
        == 422
    )
    assert (
        c.post(
            "/chat",
            json={
                "device": "a" * 32,
                "session": "work",
                "q": "test",
                "library": "github",
            },
        ).status_code
        == 422
    )


def test_preview_profile_filters_and_versions(tmp_path):
    with pytest.raises(ValueError):
        Store(tmp_path / "blocked", None, qdrant_url="http://localhost:6333")
    store = Store(tmp_path / "db", None)
    try:
        store.put("手册.md", "仓库开放时间为上午十点。".encode())
        assert store.search("仓库开放时间", "member")[0]["version"] == 1
        store.put("手册.md", "仓库开放时间为下午两点。".encode(), "admin")
        assert store.search("仓库开放时间", "member") == []
        assert store.search("仓库开放时间", "admin")[0]["version"] == 2
        assert store.restore("手册.md", 1) == 3
        assert store.search("仓库开放时间", "member")[0]["version"] == 3
        store.delete("手册.md")
        assert store.search("仓库开放时间", "admin") == []
    finally:
        store.close()


def test_preview_restricted_query_and_memory(preview):
    c, login = preview
    turn(c, "新员工如何申请仓库权限？")
    r = c.post("/data/query", json={"q": "按模式统计请求量"})
    assert r.status_code == 200 and "请求量" in r.text
    r = c.post("/office/notes", json={"text": "岗位：测试"})
    assert r.status_code == 200
    assert "岗位：测试" in turn(c, "我的岗位是什么")["answer"]
    login("E002")
    assert "岗位：测试" not in turn(c, "查看记忆")["answer"]
    login("E001")
    turn(c, "清除记忆")
    assert c.get("/office").json()["notes"] == []


def test_preview_approval_is_idempotent(preview, monkeypatch):
    from backend.business import office

    c, login = preview
    monkeypatch.setattr(office, "mcp", lambda tool, kw: {**kw, "weekday": "模拟"})
    r = turn(c, "我想请明天的年假")
    assert not r.get("draft") and not c.get("/office").json()["applications"]
    d = turn(c, "参加家庭聚会")["draft"]
    url = "/office/applications/" + d["id"] + "/"
    assert c.get("/office").json()["applications"] == []
    for _ in range(2):
        assert c.post(url + "submit").json()["state"] == "pending"
    assert c.post(url + "approve").status_code == 403
    login("E002")
    assert c.get("/office").json()["applications"] == []
    login("A001")
    for _ in range(2):
        assert c.post(url + "approve").json()["state"] == "approved"
    login("E001")
    assert len(c.get("/office").json()["applications"]) == 1
    assert "8 天" in turn(c, "我的年假余额")["answer"]


def test_desktop_key_scopes_shortcuts(monkeypatch, tmp_path):
    monkeypatch.setenv("KB_ACCOUNTS", str(tmp_path / "示例 账号"))
    app = FastAPI()
    accounts.install(app)
    accounts.setup()
    key = secrets.token_hex(32)
    protect(app, key)
    with TestClient(app) as c:
        assert c.get("/me").status_code == 403
        c.headers["X-Zhiye-Desktop"] = key
        assert c.post("/desktop/session/E001").status_code == 403
        c.headers["X-Zhiye"] = "1"
        assert c.post("/desktop/session/E999").status_code == 404
        for actor in ["E001", "E002", "E003", "E004", "A001"]:
            assert c.post("/desktop/session/" + actor).json() == {"employee": actor}
            assert c.get("/me").json()["employee"] == actor
            assert c.post("/logout").status_code == 200
            assert c.get("/me").status_code == 401


def test_preview_process_does_not_load_models(tmp_path):
    command = """import sys,os,uuid
from desktop.server import prepare
prepare()
from backend.api.app import app
from fastapi.testclient import TestClient
with TestClient(app) as c:
    assert c.get('/ready').json()['database']=='SQLite'
    assert c.get('/capabilities').json()['public_libraries'] is False
    assert all(x not in sys.modules for x in ('torch','transformers','pyspark','chdb'))
    assert 'KB_REDIS' not in os.environ and 'OPENAI_API_KEY' not in os.environ
"""
    env = dict(
        os.environ,
        ZHIYE_DATA=str(tmp_path / "路径 有空格"),
        ZHIYE_LOCAL="0",
        KB_REDIS="redis://127.0.0.1:1",
        KB_DB_HOST="invalid",
        OPENAI_API_KEY="ignored",
    )
    subprocess.run(
        [sys.executable, "-X", "utf8", "-c", command], env=env, check=True, timeout=60
    )


def test_profiles_separate_model_indexes(monkeypatch):
    from unittest.mock import patch

    for mode in ("preview", "pro", "local", "suite"):
        with patch.dict(os.environ, {}, clear=True):
            configure(mode)
            assert os.environ["KB_GROUNDED"] == "1"
            assert os.getenv("KB_PATH", "").endswith("suite-m3") == (mode == "pro")
            assert bool(os.getenv("KB_RERANK")) == (mode == "pro")


def test_desktop_notes_sync_edits_and_deletes_across_modes(tmp_path):
    import numpy as np
    from contextlib import closing
    from backend.business import office

    def embed(texts):
        return np.array([[1.0, 0.0] if "设计" in x else [0.0, 1.0] for x in texts])

    with closing(Store(tmp_path, None)) as offline:
        office.init(offline.db)
        ident = office.note(offline, "E001", "岗位：设计")
        office.note(offline, "E002", "岗位：设计")
    with closing(Store(tmp_path, embed)) as local:
        office.sync_desktop_notes(local)
        assert office.recall(local, "E001", "设计") == ["岗位：设计"]
        assert office.recall(local, "E003", "设计") == []
    with closing(Store(tmp_path, None)) as offline:
        assert office.note(offline, "E001", "岗位：开发") == ident
        office.discard(offline, "E002")
    with closing(Store(tmp_path, embed)) as local:
        office.sync_desktop_notes(local)
        assert office.recall(local, "E001", "开发") == ["岗位：开发"]
        assert office.recall(local, "E001", "设计") == []
        assert office.recall(local, "E002", "设计") == []
        assert local.index.count("notes").count == 1
