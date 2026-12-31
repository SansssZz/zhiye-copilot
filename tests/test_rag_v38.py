from contextlib import closing
import json
import os
from pathlib import Path

import numpy as np
import pytest

from backend.rag import kb_parents
from backend.rag.kb import Store
from scripts.eval_rag_v38 import load, check


def encode(texts):
    return np.ones((len(texts), 4), dtype=np.float32)


@pytest.fixture
def store(tmp_path):
    with closing(Store(tmp_path, encode)) as store:
        yield store


def corpus():
    return "".join(f"办理第{i}项时应核对材料和凭证。" for i in range(54))


def test_frozen():
    docs, qs = load()
    assert len(docs) == 38
    assert [sum(q["split"] == s for q in qs) for s in ("dev", "holdout")] == [25, 100]
    root = Path("benchmarks")
    old = {
        json.loads(line)["q"].strip().casefold()
        for line in (root / "retrieval.jsonl").read_text().splitlines()
    }
    old.update(
        line.split("\t")[1].strip().casefold()
        for line in (root / "rag_v37.tsv").read_text().splitlines()
    )
    assert not old.intersection(q["q"].strip().casefold() for q in qs)


def test_no_credit_for_stale_or_wrong_quote():
    q = dict(source="a", must=["abc"])
    doc = dict(id="A", version=1, name="a", text="abc")
    part = dict(
        answer="abc",
        sources=["A"],
        claims=[dict(quote="abc", source_id="A", version=1)],
    )
    result = dict(status="ok", parts=[part], docs=[doc], answer="abc")
    assert check(q, {"a": 1}, [doc], [doc], result)["passed"]
    assert not check(q, {"a": 2}, [doc], [doc], result)["passed"]
    doc["text"] = "other"
    assert not check(q, {"a": 1}, [doc], [doc], result)["passed"]


def test_child_recovers_complete_section(store):
    raw = corpus()
    store.put("x.md", ("# 上\n## 同名\n" + raw + "\n## 同名\n不能拼入").encode())
    children = store.visible("member")
    assert len(children) > 3
    docs = store.parent_context([children[0], children[2]], "member")
    assert len(docs) == 1 and docs[0]["text"] == raw
    assert docs[0]["child_ids"] == [r["id"] for r in children[:-1]]
    assert docs[0]["end"] - docs[0]["start"] == len(raw)
    assert (
        store.parent_context([children[2]], "member")[0]["hit_id"] == children[2]["id"]
    )


def test_limit(store):
    store.put("a.txt", (corpus() * 5).encode())
    docs = store.parent_context(store.visible("member"), "member")
    assert len(docs) > 1 and all(len(r["text"]) <= 1400 for r in docs)


def test_version_acl(store):
    store.put("a.md", corpus().encode())
    old = store.visible("member")
    store.put("a.md", b"secret", "admin")
    assert not store.parent_context(old, "admin")
    assert not store.parent_context(store.visible("admin"), "member")
    store.restore("a.md", 1)
    current = store.visible("member")
    assert store.parent_context(current, "member")[0]["text"] == corpus()
    assert not store.parent_context(old, "member")
    store.delete("a.md")
    assert not store.parent_context(current, "admin")


def test_backfill(tmp_path):
    with closing(Store(tmp_path, encode)) as s:
        s.put("legacy.md", corpus().encode())
        with s.db:
            s.db.execute("DELETE FROM kb_parent_links")
        ids = [r["id"] for r in s.visible("member")]
    for _ in range(2):
        with closing(Store(tmp_path, encode)) as s:
            assert (
                s.parent_context(s.visible("member"), "member")[0]["child_ids"] == ids
            )
            assert s.db.execute("SELECT COUNT(*) FROM kb_parent_links").fetchone()[
                0
            ] == len(ids)


def test_atomic(store, monkeypatch):
    store.put("a.md", b"before")

    def fail(*args):
        raise RuntimeError("simulated index failure")

    monkeypatch.setattr(kb_parents, "persist", fail)
    with pytest.raises(RuntimeError):
        store.put("a.md", b"after")
    assert (
        store.parent_context(store.visible("member"), "member")[0]["text"] == "before"
    )


@pytest.mark.integration
def test_mysql_parent(tmp_path):
    root = os.environ.get("TEST_MYSQL_ROOT")
    if (
        not root
        or Path(root).resolve().parent != Path("data").resolve()
        or not Path(root).name.startswith("tmp")
    ):
        pytest.skip("requires disposable check_mysql.py")
    with closing(Store(tmp_path, encode, root)) as store:
        test_child_recovers_complete_section(store)
        store.delete("x.md")
        test_version_acl(store)


def test_changed_during_model_call(store):
    from backend.agents.serving import Engine
    from backend.agents.workflow import build

    store.put("材料.md", "原件由业务代表签收。".encode())

    def replace(*args):
        store.put("材料.md", b"changed", "admin")
        return '{"ids":[1]}'

    result = Engine(store, build(store, replace), []).run(
        "原件由谁签收", "member", "grounded"
    )
    assert result["parts"][0]["reason"] == "changed" and not result["docs"]


def test_price_same_field(store):
    from backend.rag.rag_evidence import evidence_pool

    store.put("无人机.md", "无人机只用于教学，预约需提交安全说明。".encode())
    store.put("设备.md", "照相机押金为50元。".encode())
    assert not evidence_pool(store, "member", "无人机的押金多少钱")[0]


def test_conditional_price(store):
    from backend.rag.rag_evidence import evidence_pool

    store.put("仓储.md", "货架工作日的单价为15元。货架周末的单价为21元。".encode())
    opts, reason = evidence_pool(store, "member", "货架周末的单价多少元")
    assert reason == "ready" and len(opts) == 1 and "21元" in opts[0][1]
    assert not evidence_pool(store, "member", "货架节假日的单价是多少元")[0]
    assert evidence_pool(store, "member", "货架单价多少元")[1] == "conflict"


def test_conflict_paraphrase(store):
    from backend.rag.rag_evidence import evidence_pool

    store.put("工作证.md", "工作证押金为50元。".encode())
    store.put("工作证附录.md", "工作证须预缴押金80元。".encode())
    assert evidence_pool(store, "member", "工作证押金多少钱")[1] == "conflict"


def test_parent_long_range(store):
    from backend.rag.rag_evidence import evidence_pool

    store.put(
        "办理.md",
        ("特殊材料报备须本人到场。" + corpus() + "归档地点在桥西办事处。").encode(),
    )
    opts, _ = evidence_pool(store, "member", "特殊材料报备的归档地点在哪里")
    assert any("桥西" in line and "本人到场" in d["text"] for d, line in opts)


def test_no_english_label_leakage():
    base = Path("benchmarks/v38.2")
    _, qs = load()
    old = [
        json.loads(line)
        for line in Path("benchmarks/v38/questions.jsonl").read_text().splitlines()
    ]
    changed = {new["id"] for before, new in zip(old, qs, strict=True) if before != new}
    assert changed == set((base / "rerun.txt").read_text().splitlines())
    assert all("?" not in q["q"] or q["q"].endswith("?") for q in qs)
    assert (base / "documents.jsonl").read_bytes() == Path(
        "benchmarks/v38/documents.jsonl"
    ).read_bytes()
