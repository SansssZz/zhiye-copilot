"""Offline, document-level retrieval ablation. Defaults to the development set."""

import argparse
import hashlib
import json
import math
import os
import statistics
import tempfile
import time
from contextlib import closing
from pathlib import Path

from backend.rag.kb import Encoder, Store

ROOT = Path(__file__).resolve().parents[1]
QUESTIONS = ROOT / "benchmarks" / "retrieval.jsonl"


def document_names(hits):
    return list(dict.fromkeys(h["name"] for h in hits))[:5]


def measure(names, gold):
    if not gold or len(names) != len(set(names)) or len(names) > 5:
        raise ValueError("请按文档去重后评估前五名，并提供有效标准答案")
    wanted = set(gold)
    ranks = [i for i, name in enumerate(names, 1) if name in wanted]
    ideal = sum(1 / math.log2(i + 1) for i in range(1, min(5, len(wanted)) + 1))
    return {
        "hit@1": int(1 in ranks),
        "recall@5": len(ranks) / len(wanted),
        "mrr@5": 1 / ranks[0] if ranks else 0.0,
        "ndcg@5": sum(1 / math.log2(i + 1) for i in ranks) / ideal,
    }


def summarize(rows):
    values = sorted(row["ms"] for row in rows)
    return {
        "n": len(rows),
        "top1_correct": sum(row["hit@1"] for row in rows),
        **{
            metric: round(statistics.mean(item[metric] for item in rows), 6)
            for metric in ("hit@1", "recall@5", "mrr@5", "ndcg@5")
        },
        "p50_ms": round(statistics.median(values), 3),
        "p95_ms": values[math.ceil(0.95 * len(values)) - 1],
    }


def verify_model(folder):
    paths = [folder / "config.json", folder / "tokenizer.json"]
    weights = next(
        (
            folder / file
            for file in ("model.safetensors", "pytorch_model.bin")
            if (folder / file).is_file()
        ),
        None,
    )
    if (
        not weights
        or not weights.stat().st_size
        or not all(p.is_file() and p.stat().st_size for p in paths)
    ):
        raise RuntimeError(f"缺少完整本地权重 {folder.name}，实验中止，不切换模型。")
    return {
        "config_sha256": hashlib.sha256(paths[0].read_bytes()).hexdigest(),
        "weights": weights.name,
        "weight_bytes": weights.stat().st_size,
    }


def run(args):
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ.pop("KB_RERANK", None)
    os.environ.pop("KB_REWRITE", None)
    key = "m3" if args.m3 else "bge"
    models = {key: verify_model(ROOT / "data" / key)}
    if args.m3:
        models["cross"] = verify_model(ROOT / "data/cross")
        os.environ["KB_RERANK"] = str(ROOT / "data/cross")
    policies = sorted((ROOT / "policies").glob("*.md"))
    known = {p.name for p in policies}
    records = [
        json.loads(l) for l in QUESTIONS.read_text(encoding="utf-8").splitlines()
    ]
    groups = {}
    sources = {}
    if len({x["id"] for x in records}) != len(records):
        raise ValueError("题号重复")
    for x in records:
        if not x["gold"] or not set(x["gold"]) <= known:
            raise ValueError("缺少标准答案文档")
        if groups.setdefault(x["group"], x["split"]) != x["split"] or any(
            sources.setdefault(f, x["split"]) != x["split"] for f in x["gold"]
        ):
            raise ValueError("同一文档或主题存在跨集合泄漏")
    questions = [x for x in records if x["split"] == args.split]
    if args.limit:
        # Stable sample, independent of scores and of input file order.
        questions = sorted(
            questions, key=lambda x: hashlib.sha256(x["id"].encode()).digest()
        )[: args.limit]
    if not questions:
        raise ValueError("评测子集为空")
    methods = (
        ["dense", "hybrid", "rerank", "rewrite"]
        if args.m3
        else ["bm25", "dense", "hybrid"]
    )
    tag = "m3" if args.m3 else "small"
    suffix = f"-sample{len(questions)}" if args.limit else ""
    out = args.output or ROOT / f"versions/v2/retrieval-{tag}-{args.split}{suffix}.json"
    snapshot = hashlib.sha256()
    summary = {
        "split": args.split,
        "sample_limit": args.limit,
        "documents": len(policies),
        "review": "AI draft. No independent human annotation.",
        "embedding": "BAAI/bge-m3" if args.m3 else "BAAI/bge-small-zh-v1.5",
        "reranker": "BAAI/bge-reranker-v2-m3" if args.m3 else None,
        "models": models,
        "queries_sha256": hashlib.sha256(QUESTIONS.read_bytes()).hexdigest(),
        "timing": "warm CPU, search only, ms, median and nearest-rank p95",
        "candidate_k": 20,
        "rerank_k": 10,
        "document_k": 5,
        "methods": {},
    }
    with (
        tempfile.TemporaryDirectory() as path,
        closing(
            Store(
                path,
                Encoder(str(ROOT / "data" / key)),
                collection="retrieval_evaluation",
            )
        ) as store,
    ):
        for p in policies:
            content = p.read_bytes()
            snapshot.update(p.name.encode() + b"\0" + content + b"\0")
            store.put(p.name, content)
        summary["corpus_sha256"] = snapshot.hexdigest()
        summary["chunks"] = len(store.visible("member"))
        for mode in methods:
            store.search("工作手册", "member", mode, 10)
            observations = []
            for item in questions:
                start = time.perf_counter()
                hits = store.search(item["q"], "member", mode, 10)
                elapsed = round((time.perf_counter() - start) * 1000, 3)
                if len({hit["id"] for hit in hits}) != len(hits):
                    raise RuntimeError("同一检索结果返回了重复的文本块")
                names = document_names(hits)
                observations.append(
                    {
                        "id": item["id"],
                        "top": names,
                        "ms": elapsed,
                        **measure(names, item["gold"]),
                    }
                )
            result = summarize(observations)
            print(tag, mode, result, flush=True)
            summary["methods"][mode] = {**result, "rows": observations}
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(out)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--m3", action="store_true", help="需要本地 M3 与 BGE 重排模型")
    parser.add_argument("--split", choices=["dev", "holdout"], default="dev")
    parser.add_argument("--limit", type=int, help="按题号哈希抽样，仅用于开发集")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.limit is not None and (args.limit < 1 or args.split != "dev"):
        parser.error("仅开发集可按正数抽样")
    run(args)
