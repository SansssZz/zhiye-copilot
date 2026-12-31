"""Static checks only. Do not evaluate or tune models on the reserved questions."""

import json
import re
from collections import Counter
from pathlib import Path

from backend.rag.corpus import cases
from backend.rag.kb import parse

ROOT = Path(__file__).resolve().parents[1]
POLICIES = ROOT / "policies"


def test_policies_preserve_seed_facts():
    files = list(POLICIES.glob("*.md"))
    assert len(files) == 30
    ids = set()
    for path in files:
        text = path.read_text(encoding="utf-8")
        assert 300 <= len(text.strip()) <= 600
        assert text.startswith("## " + path.stem + "\n")
        assert "仅供演示" in text
        code = re.search(r"ZY-\d\d", text).group()
        assert code not in ids
        ids.add(code)
        chunks = list(parse(path.name, path.read_bytes()))
        assert chunks
        for c in chunks:
            assert text[c["start"] : c["end"]] == c["text"]
    for title, fact, *_ in cases:
        assert fact in (POLICIES / (title + ".md")).read_text(encoding="utf-8")


def test_retrieval_records_separate_documents_and_groups():
    raw = (ROOT / "benchmarks/retrieval.jsonl").read_text(encoding="utf-8")
    rows = [json.loads(line) for line in raw.splitlines()]
    assert Counter(r["split"] for r in rows) == {"dev": 70, "holdout": 30}
    assert [r["id"] for r in rows] == [f"R{i:02}" for i in range(1, 101)]
    questions = set()
    sources = {}
    topics = {}
    for row in rows:
        q = re.sub(r"\W+", "", row["q"].casefold())
        assert q and q not in questions
        questions.add(q)
        assert row["group"] and row["gold"]
        assert len(row["gold"]) == len(set(row["gold"]))
        assert topics.setdefault(row["group"], row["split"]) == row["split"]
        for f in row["gold"]:
            assert sources.setdefault(f, row["split"]) == row["split"]
    assert set(sources) == {p.name for p in POLICIES.glob("*.md")}
    assert Counter(sources.values()) == {"dev": 20, "holdout": 10}


def test_multisource_document_metrics():
    from evaluations.eval_retrieval_v2 import document_names, measure, summarize

    names = document_names(
        [{"name": name} for name in ("x", "a", "a", "c", "d", "e", "f")]
    )
    assert names == ["x", "a", "c", "d", "e"]
    partial = measure(names, ["a", "b"])
    assert partial["hit@1"] == 0
    assert partial["recall@5"] == partial["mrr@5"] == 0.5
    assert 0 < partial["ndcg@5"] < 0.5
    complete = measure(["a", "b"], ["a", "b"])
    assert complete["hit@1"] == complete["recall@5"] == complete["ndcg@5"] == 1
    assert measure([], ["a"])["mrr@5"] == 0
    report = summarize([{**partial, "ms": 1.0}, {**complete, "ms": 3.0}])
    assert report["n"] == 2 and report["top1_correct"] == 1
    assert report["p50_ms"] == 2 and report["p95_ms"] == 3


def test_retrieval_experiment_fails_without_model(tmp_path):
    import pytest

    from evaluations.eval_retrieval_v2 import verify_model

    with pytest.raises(RuntimeError, match="不切换模型"):
        verify_model(tmp_path)
