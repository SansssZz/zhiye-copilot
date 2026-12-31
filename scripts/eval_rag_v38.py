"""Frozen synthetic test: questions and labels never enter indexing or prompts together."""

import json
import hashlib
import sys
import tempfile
from contextlib import closing
from functools import partial
from pathlib import Path
from time import perf_counter
from collections import Counter

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
BASE = ROOT / "benchmarks/v38.2"


def load():
    for item in (BASE / "freeze.sha256").read_text().splitlines():
        key, name = item.split("  ")
        if hashlib.sha256((BASE / name).read_bytes()).hexdigest() != key:
            raise ValueError("冻结集已变化，请建立新版本")
    docs, qs = (
        [json.loads(line) for line in (BASE / f"{name}.jsonl").read_text().splitlines()]
        for name in ("documents", "questions")
    )
    assert len({q["q"].casefold() for q in qs}) == len({q["id"] for q in qs}) == len(qs)
    assert not set(q["group"] for q in qs if q["split"] == "dev") & set(
        q["group"] for q in qs if q["split"] == "holdout"
    )
    for q in qs:
        if "? " in q["q"] or "&" in q["q"]:
            raise ValueError("英文问句带有疑似答案尾缀")
    active = {d["name"]: d for d in docs if d["scope"] == "public"}
    for q in qs:
        if q["must"]:
            d = active[q["source"]]
            assert d["group"] == q["group"] and all(k in d["text"] for k in q["must"])
    return docs, qs


def check(q, versions, hits, expanded, result):
    gold = q["source"]

    def cover(rows):
        text = "\n".join(
            d["text"]
            for d in rows
            if d["name"] == gold and d["version"] == versions[gold]
        )
        return all(x in text for x in q["must"])

    docs = {d["id"]: d for d in result["docs"]}
    claims = [c for p in result["parts"] for c in p["claims"]]
    exact = sum(
        c["source_id"] in docs
        and c["quote"]
        and c["quote"] in docs[c["source_id"]]["text"]
        and c["version"] == docs[c["source_id"]]["version"]
        for c in claims
    )
    valid = all(
        p["sources"]
        and set(p["sources"]) == {c["source_id"] for c in p["claims"]}
        and p["answer"] == "\n".join(c["quote"] for c in p["claims"])
        for p in result["parts"]
    )
    refs = bool(
        gold
        and docs
        and all(
            d["name"] == gold and d["version"] == versions[gold] for d in docs.values()
        )
    )
    refusal = result["status"] == "insufficient" and not docs and not claims
    passed = (
        (
            result["status"] == "ok"
            and valid
            and refs
            and bool(claims)
            and exact == len(claims)
            and all(k in result["answer"] for k in q["must"])
        )
        if gold
        else refusal
    )
    return dict(
        passed=passed,
        refused=refusal,
        source_match=refs,
        claims=len(claims),
        verbatim=exact,
        first=cover(hits[:1]) if gold else None,
        expanded_first=cover(expanded) if gold else None,
        recall5=cover(hits) if gold else None,
    )


def summary(rows):
    pos = [r for r in rows if r["source"]]
    neg = [r for r in rows if not r["source"]]

    def count(field, items):
        return [sum(bool(x[field]) for x in items), len(items)]

    return dict(
        passed=count("passed", rows),
        answer=count("passed", pos),
        refusal=count("passed", neg),
        false_refusal=count("refused", pos),
        source=count("source_match", pos),
        verbatim=[sum(r["verbatim"] for r in rows), sum(r["claims"] for r in rows)],
        first=count("first", pos),
        expanded_first=count("expanded_first", pos),
        recall5=count("recall5", pos),
        by_kind={
            k: count("passed", [r for r in rows if r["kind"] == k])
            for k in sorted({r["kind"] for r in rows})
        },
    )


def run(out, split):
    docs, qs = load()
    if split == "corrections":
        targets = set((BASE / "rerun.txt").read_text().splitlines())
        qs = [q for q in qs if q["id"] in targets]
        assert len(qs) == len(targets)
    elif split not in ("dev", "holdout"):
        raise ValueError(split)
    from backend.models import local_model
    from backend.rag.kb import Encoder, Store
    from backend.agents.workflow import build
    from backend.agents.serving import Engine
    import os

    assert not os.getenv("KB_PROVIDER") and not os.getenv("KB_RERANK")
    usage = []
    rows = []
    out.mkdir(exist_ok=False, parents=True)
    with (
        tempfile.TemporaryDirectory() as tmp,
        closing(Store(tmp, Encoder("data/bge"))) as store,
        (out / "cases.jsonl").open("x") as f,
    ):
        versions = Counter()
        for path in sorted((ROOT / "policies").glob("*.md")):
            store.put(path.name, path.read_bytes())
        for d in docs:
            versions[d["name"]] = store.put(d["name"], d["text"].encode(), d["scope"])
        print(local_model.device(), split)
        engine = Engine(
            store, build(store, partial(local_model.generate, usage=usage)), usage
        )
        for q in qs:
            if split != "corrections" and q["split"] != split:
                continue
            hits = store.search(q["q"], "member", "rerank", 5)
            expand = getattr(store, "parent_context", store.expand_context)
            expanded = expand(hits[:1], "member")
            start = perf_counter()
            result = engine.run(q["q"], "member", "grounded")
            row = dict(
                **q,
                **check(q, versions, hits, expanded, result),
                ms=round(1000 * (perf_counter() - start)),
                top=[x["name"] for x in hits],
                result=result,
            )
            rows.append(row)
            print(json.dumps(row, ensure_ascii=False), file=f, flush=True)
        report = summary(rows)
        (out / "metrics.json").write_text(
            json.dumps(report, indent=2, ensure_ascii=False) + "\n"
        )
        print(report)


if __name__ == "__main__":
    run(Path(sys.argv[1]), sys.argv[2])
