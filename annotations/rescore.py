"""Re-score frozen V29 outputs against adjudicated rows, without running models."""

import hashlib
import json
from pathlib import Path


def _index(rows):
    lookup = {r["id"]: r for r in rows}
    if len(lookup) != len(rows):
        raise ValueError("题号重复")
    return lookup


def _accuracy(n, correct):
    return f"{correct}/{n}（{correct / n:.2%}）"


def _intent(rows, history):
    counts = []
    for field in ("rules", "predicted"):
        hits = 0
        for r in rows:
            old = history[r["id"]]
            if (
                not old[field]
                or not r["expected"]
                or old["query"] != r["query"]
                or old["split"] != r["split"]
            ):
                raise ValueError("历史记录与题目不符")
            hits += old[field] == r["expected"]
        counts.append(_accuracy(len(rows), hits))
    return f"首阶段意图准确率，纯规则 {counts[0]}，规则加 BGE {counts[1]}。"


def _retrieval(rows, history, known):
    # Match eval_retrieval_v2.measure: compute document-level recall per
    # question before averaging. Do not credit a retrieval for an abstention.
    n = hits = 0
    recall = reciprocal = 0.0
    for r in rows:
        top = history[r["id"]]["top"]
        gold = r["gold"]
        if (
            any(
                not isinstance(docs, list)
                or len(set(docs)) != len(docs)
                or not set(docs) <= known
                for docs in (top, gold)
            )
            or len(top) > 5
        ):
            raise ValueError("文档或排名无效")
        if not gold:
            continue
        n += 1
        ranks = [k for k, doc in enumerate(top, 1) if doc in gold]
        hits += 1 in ranks
        recall += len(ranks) / len(gold)
        reciprocal += 1 / ranks[0] if ranks else 0.0
    scope = f"混合检索纳入 {n} 题，不可答 {len(rows) - n} 题不计入。"
    if not n:
        return scope + "无可计分样本。"
    return (
        f"{scope}首位命中 {_accuracy(n, hits)}，"
        f"Recall@5 {recall / n:.2%}，MRR@5 {reciprocal / n:.4f}。"
    )


def _score(project, suite, split, rows):
    is_intent = suite == "intent"
    stem = "intent" if is_intent else "retrieval-small"
    report = project / "versions/v2" / f"{stem}-{split}.json"
    archive = json.loads(report.read_text(encoding="utf-8"))
    source = project / "benchmarks" / f"{suite}.jsonl"
    data = source.read_bytes()
    digest = archive["sha256"][source.name] if is_intent else archive["queries_sha256"]
    if archive["split"] != split or hashlib.sha256(data).hexdigest() != digest:
        return "跳过重算，题库指纹或分组与历史报告不一致。"

    field = "query" if is_intent else "q"
    originals = _index([json.loads(line) for line in data.splitlines() if line.strip()])
    wanted = {rid for rid, row in originals.items() if row["split"] == split}
    items = archive["cases"] if is_intent else archive["methods"]["hybrid"]["rows"]
    history = _index(items)
    if (
        history.keys() != wanted
        or not _index(rows).keys() <= wanted
        or any(originals[r["id"]][field] != r[field] for r in rows)
    ):
        return "跳过重算，题号、题目或历史预测范围不匹配。"
    if is_intent:
        return _intent(rows, history)

    snapshot = hashlib.sha256()
    policies = sorted((project / "policies").glob("*.md"))
    for path in policies:
        snapshot.update(path.name.encode() + b"\0" + path.read_bytes() + b"\0")
    if not policies or snapshot.hexdigest() != archive["corpus_sha256"]:
        return "跳过重算，制度文档与历史语料指纹不一致。"
    return _retrieval(rows, history, {p.name for p in policies})


def summarize(project: Path, records: dict[str, list[dict]]) -> str:
    """Return aggregate Markdown only. Missing archives never block gold export."""
    lines = []
    for suite, title in (("intent", "意图"), ("retrieval", "检索")):
        for split, name in (("dev", "开发集"), ("holdout", "留出集")):
            rows = [r for r in records.get(suite, []) if r.get("split") == split]
            if not rows:
                continue
            try:
                result = _score(project, suite, split, rows)
            except OSError:
                result = "跳过重算，缺少题库、制度文档或历史报告，或文件无法读取。"
            except (ValueError, KeyError, TypeError):
                result = "跳过重算，题目或历史记录有缺失、重复或格式错误。"
            lines.append(f"- {title}{name}（{split}）　{result}")
    if not lines:
        return ""
    return (
        "## 按人工复核结果重算历史预测\n\n"
        "仅统计本次导出的原题，沿用 V29 的首阶段路由和 BGE-small 混合检索排名。"
        "此次未重新运行模型。留出集沿用原分组，复核后不能视为新的独立测试。\n\n"
        + "\n".join(lines)
        + "\n"
    )
