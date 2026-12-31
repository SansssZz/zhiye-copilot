"""V25 collection boundaries through /chat. Real local SQLite + Qdrant, fake models."""

import json
from collections import OrderedDict
from functools import lru_cache
from unittest.mock import Mock

import numpy as np
import pytest
from fastapi.testclient import TestClient

from backend.api import app as service
from backend.tools import connectors
from backend.memory import dialogue
from backend.rag import libraries
from backend.api import monitoring
from backend.business import office
from backend.api import workspace_api

DEVICE = "c" * 32
NAME = "handbook.md"
DOCS = {"gitlab": "Amber", "github": "Violet", "tidb": "Cyan"}


def encode(texts):
    # Deliberately tie every score. Isolation cannot rely on text similarity.
    return np.ones((len(texts), 4), dtype=np.float32) / 2


def forbidden(*args, **kwargs):
    pytest.fail("Unexpected office dispatch, tool execution or cloud call")


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    root = tmp_path_factory.mktemp("v25-isolation")
    with pytest.MonkeyPatch.context() as env:
        for var in (
            "KB_MYSQL_ROOT",
            "KB_DB_HOST",
            "KB_QDRANT_URL",
            "KB_WARMUP",
            "KB_M3",
            "KB_REDIS",
            "KB_RERANK",
            "KB_REWRITE",
            "ZHIYE_LANGFUSE_URL",
        ):
            env.delenv(var, raising=False)
        env.setenv("KB_PATH", str(root / "office"))
        env.setenv("KB_PUBLIC_ROOT", str(root / "public"))
        env.setenv("KB_ACCOUNTS", str(root / "accounts"))
        env.setenv("KB_RPM", "120")
        env.setattr(monitoring, "buckets", OrderedDict())
        env.setattr(service, "Encoder", lambda path: encode)
        env.setattr(service, "install_policies", lambda store: None)
        env.setattr(service, "generate", forbidden)
        env.setattr(service.observability, "emit", lambda *args: None)
        env.setattr(workspace_api, "cache_turn", lambda *args: None)
        env.setattr(office, "mcp", forbidden)
        env.setattr(connectors, "mcp", forbidden)
        env.setattr(connectors, "cloud", forbidden)
        env.setattr(connectors, "available", lambda: ["openai", "deepseek"])
        with TestClient(service.app, headers={"X-Zhiye": "1"}) as c:
            # Exercise a real employee cookie without touching any existing account.
            credentials = (root / "accounts" / "初始账号.txt").read_text().splitlines()
            pwd = next(line.split()[-1] for line in credentials if " E001 " in line)
            assert (
                c.post("/login", json={"employee": "E001", "password": pwd}).status_code
                == 200
            )
            service.store.put(NAME, b"# Theme\nThe office theme is PRIVATE-OFFICE.")
            for library, color in DOCS.items():
                store = service.get_library(library)
                store.put(NAME, f"# Theme\nThe theme is {color}.".encode())
                store.put("restricted.md", b"PRIVATE-ADMIN", scope="admin")
            yield c


def ask(client, lib, q, **params):
    return client.post(
        "/chat",
        json={"q": q, "library": lib, "session": "same", "device": DEVICE, **params},
    )


def test_same_name_sources_and_access_scope(client, tmp_path, monkeypatch):
    # Resolve the real manifest format against a fixture, including its process cache.
    monkeypatch.chdir(tmp_path)
    manifest = tmp_path / "benchmarks" / "sources.json"
    manifest.parent.mkdir()
    manifest.write_text(
        json.dumps(
            [
                {
                    "library": lib,
                    "name": NAME,
                    "url": f"https://example.org/{lib}/handbook",
                }
                for lib in DOCS
            ]
        )
    )
    monkeypatch.setattr(
        libraries, "sources", lru_cache(maxsize=1)(libraries.sources.__wrapped__)
    )
    generate = Mock(return_value="See theme [1].")
    monkeypatch.setattr(service, "generate", generate)
    for lib, color in DOCS.items():
        response = ask(client, lib, "What is the theme?")
        assert response.status_code == 200
        card = response.json()["card"]
        assert card["library"] == lib
        assert len(card["sources"]) == 1
        source = card["sources"][0]
        assert source["name"] == NAME and source["version"] == 1
        assert source["section"] == "Theme" and source["page"] == 1
        assert source["quote"] == source["text"] == f"The theme is {color}."
        assert source["url"] == f"https://example.org/{lib}/handbook"
        prompt = generate.call_args.args[0]
        assert color in prompt
        assert "PRIVATE-" not in prompt + response.text
        assert not any(other in prompt for other in set(DOCS.values()) - {color})
    # A privileged office token must not elevate reads in a public collection.
    admin = {"Authorization": "Bearer " + service.keys["admin"]}
    response = client.post(
        "/chat",
        headers=admin,
        json={
            "library": "github",
            "q": "PRIVATE-ADMIN",
            "device": DEVICE,
            "session": "same",
        },
    )
    assert response.status_code == 200
    assert "PRIVATE-ADMIN" not in response.text
    assert len(response.json()["card"]["docs"]) == 1


def test_no_public_writes_or_office_history(client, monkeypatch):
    monkeypatch.setattr(office, "dispatch", forbidden)
    monkeypatch.setattr(workspace_api, "cache_turn", forbidden)
    monkeypatch.setattr(workspace_api, "save", forbidden)
    monkeypatch.setattr(service, "generate", Mock(return_value="NO_EVIDENCE"))
    before = client.get("/office").json()
    assert before["drafts"] == []
    for query in ("帮我申请补卡，原因是忘记打卡", "请记住详细回答", "查看我的年假余额"):
        response = ask(client, "tidb", query, save_history=True, cloud_plan=True)
        assert response.status_code == 200
        assert response.json()["kind"] == "clarify"
        assert "approval" not in response.json()
    after = client.get("/office").json()
    for key in ("drafts", "applications", "history", "notes"):
        assert before[key] == after[key]


@pytest.mark.parametrize(
    "params",
    [
        {"provider": "openai", "cloud_plan": True, "public_text": True},
        {"provider": "deepseek", "public_text": True},
        {"approval": "pending-approval"},
    ],
)
def test_rejects_remote_provider_and_approval(client, monkeypatch, params):
    monkeypatch.setattr(office, "dispatch", forbidden)
    monkeypatch.setattr(service.get_library("github"), "search", forbidden)
    response = ask(client, "github", "提交申请", **params)
    assert response.status_code == 422


def test_same_session_does_not_mix_history_and_clear_is_scoped(client, monkeypatch):
    generate = Mock(return_value="Read the guide [1].")
    monkeypatch.setattr(service, "generate", generate)
    assert ask(client, "office", "记住简洁回答").json()["kind"] == "memory"
    assert "9 天" in ask(client, "office", "查询年假余额").json()["answer"]
    assert "年假余额" in str(dialogue.threads)
    office_state = repr(dialogue.threads)
    for lib, q in (
        ("gitlab", "first-private-topic"),
        ("github", "What about this?"),
        ("tidb", "清除记忆"),
    ):
        assert ask(client, lib, q).status_code == 200
        prompt = generate.call_args.args[0]
        assert "简洁回答" not in prompt and "年假余额" not in prompt
        if lib != "gitlab":
            assert "first-private-topic" not in prompt
        assert repr(dialogue.threads) == office_state
    assert ask(client, "office", "查看记忆").json()["answer"] == "简洁回答"
    assert ask(client, "office", "清除记忆").json()["kind"] == "memory"
    assert "年假余额" not in str(dialogue.threads)
    assert "简洁回答" not in ask(client, "office", "查看记忆").json()["answer"]


def test_unknown_library_does_not_fall_back_to_office(client, monkeypatch):
    monkeypatch.setattr(office, "dispatch", forbidden)
    assert ask(client, "../office", "提交补卡").status_code == 422
    assert ask(client, "tidb", "  ").status_code == 422


def test_empty_collection_never_falls_back(client, tmp_path, monkeypatch):
    monkeypatch.setenv("KB_PUBLIC_ROOT", str(tmp_path / "empty"))
    isolated = libraries.Libraries(service.store)
    monkeypatch.setattr(service, "libraries_state", isolated)
    try:
        response = ask(client, "gitlab", "What is the theme?")
        assert response.status_code == 200
        assert response.json()["kind"] == "clarify"
        assert "empty" in response.json()["answer"].lower()
        assert "PRIVATE-" not in response.text
    finally:
        isolated.close()


@pytest.mark.parametrize("bad", ["[0]", "[99]", "[1] [99999]"])
def test_unsupported_citation_is_not_published(client, monkeypatch, bad):
    service.get_library("tidb").put(NAME, b"## Handbook\nThis is a test.")
    monkeypatch.setattr(service, "generate", Mock(return_value="Invented " + bad))
    r = ask(client, "tidb", "What is this test?").json()
    assert r["kind"] == "clarify"
    assert "Invented" not in r["answer"]


def test_public_fallback_uses_separate_encoder(monkeypatch, tmp_path):
    from types import SimpleNamespace

    monkeypatch.setenv("KB_M3", "1")
    monkeypatch.setenv("KB_PUBLIC_MODEL", "bge")
    monkeypatch.setenv("KB_PUBLIC_ROOT", str(tmp_path / "public"))
    monkeypatch.delenv("KB_QDRANT_URL", raising=False)
    build = Mock(return_value=encode)
    monkeypatch.setattr(libraries, "Encoder", build)
    state = libraries.Libraries(SimpleNamespace(encode=forbidden))
    try:
        assert state.get("github").collection == "github_bge"
        assert state.get("tidb").collection == "tidb_bge"
        build.assert_called_once_with("data/bge")
    finally:
        state.close()
