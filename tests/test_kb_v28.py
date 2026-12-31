"""Local CPU fixtures. No model and no service calls."""

from contextlib import closing
from unittest.mock import patch

import numpy as np
import pytest
from qdrant_client import models as qm

from backend.rag.kb import Store, parse, tokens
from backend.rag.kb_rank import fuse


def encode(texts):
    return np.asarray(
        [[1.0, float("rare" in s), float("公开" in s)] for s in texts], dtype=np.float32
    )


@pytest.fixture
def store(tmp_path):
    with closing(Store(tmp_path, encode)) as db:
        yield db


def test_chunked_english_and_chinese():
    text = "## Access\n" + (
        "开通权限。Use a repository branch to submit a review.\n" * 18
    )
    rows = list(parse("x.md", text.encode()))
    assert all(text[r["start"] : r["end"]] == r["text"] for r in rows)
    assert rows[0]["text"].endswith((".", "。"))
    assert {"repository", "access", "it-101", "ci/cd", "权限", "c++"} <= set(
        tokens("CI/CD repository access IT-101 权限 C++")
    )
    assert "repo" not in tokens("repository")


def test_rewrite():
    from backend.rag.retrieval import rewrite

    assert "仓库" in rewrite("Repository access IT-102")
    assert "IT-102" in rewrite("Repository access IT-102")
    assert "repository" in rewrite("仓库访问")
    assert "备份" not in rewrite("backups")


def test_rrf():
    assert fuse(["a", "b", "c"], ["d", "b"]) == ["b", "a", "d", "c"]


def test_namespaces(tmp_path):
    with (
        closing(Store(tmp_path / "office", encode)) as first,
        closing(Store(tmp_path / "public", encode, collection="public")) as second,
    ):
        for st, text in ((first, "alpha"), (second, "beta")):
            st.put("guide.md", text.encode())
            assert st.search("guide", "member")[0]["text"] == text
        assert first.library != second.library
        assert not first.search("beta", "member", "bm25")
    with pytest.raises(ValueError, match="SQL"):
        Store(tmp_path / "public", encode, collection="kb")


def test_bounded_search_and_rerank(store, monkeypatch):
    store.put(
        "source.md",
        ("\n".join(f"## 主题 {i}\nrare entry {i}" for i in range(80))).encode(),
    )
    monkeypatch.setenv("KB_RERANK", "mock")
    with (
        patch.object(
            store.index, "query_points", wraps=store.index.query_points
        ) as search,
        patch("backend.rag.retrieval.rerank", return_value=np.arange(10)) as rerank,
    ):
        assert len(store.search("rare", "E001", "rerank")) == 5
        assert search.call_count == 1
        args = search.call_args.kwargs
        assert args["limit"] == 20 and len(args["query_filter"].must) == 3
        assert all(isinstance(c, qm.FieldCondition) for c in args["query_filter"].must)
        assert len(rerank.call_args.args[1]) == 10
    store.search("rare", "E002", "bm25")
    assert len(store.prepared) == 1
    store.search("rare", "admin", "bm25")
    assert len(store.prepared) == 2


def test_dense_does_not_prepare_lexical_index(store):
    store.put("a.md", b"alpha")
    with patch.object(store, "visible", side_effect=AssertionError):
        assert store.search("alpha", "member", "dense")


def test_payload_and_sql_acl(store):
    store.put("budget.md", b"restricted", "admin")
    assert not store.search("restricted", "member")
    key = store.visible("admin")[0]["id"]
    store.index.set_payload("kb", payload={"scope": "public"}, points=[key])
    assert not store.search("restricted", "member", "dense")
    assert store.search("restricted", "admin", "dense")[0]["id"] == key
    assert not store.search("restricted", "admin", "dense", media_only=True)


def test_versions_rollback_and_delete(store):
    store.put("a.md", b"alpha")
    assert store.search("alpha", "member", "bm25")
    store.put("a.md", b"beta", "admin")
    assert not store.search("alpha", "member")
    assert store.restore("a.md", 1) == 3
    assert [r["version"] for r in store.search("alpha", "member")] == [3]
    with store.db:
        store.delete("a.md")
    assert not store.search("alpha", "admin")


def test_legacy_backfill_and_missing_vector(tmp_path):
    with closing(Store(tmp_path, encode)) as st:
        st.put("a.md", b"alpha")
        st.put("b.md", b"secret", "admin")
        a, b = st.visible("admin")
        st.index.clear_payload("kb", points_selector=[a["id"]])
        st.index.delete("kb", [b["id"]])
    with closing(Store(tmp_path, encode)) as st:
        assert {r["name"] for r in st.search("x", "member", "dense")} == {"a.md"}
        assert len(st.search("x", "admin", "dense")) == 2


def test_partial_upload(store, monkeypatch):
    store.put("a.md", b"old")
    original = store._upsert

    def fail(batch, scope):
        original(batch, scope)
        assert [r["text"] for r in store.search("rare", "member", "dense")] == ["old"]
        raise RuntimeError("after vectors before activation")

    monkeypatch.setattr(store, "_upsert", fail)
    with pytest.raises(RuntimeError):
        store.put("a.md", b"rare")
    assert [r["text"] for r in store.search("rare", "member")] == ["old"]
