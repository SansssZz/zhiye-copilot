"""同一人间隔复标。只输出抽样编号或两轮一致性报告，不合并标签。"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from annotations import validate
from annotations.schema import NAMES, UNSURE, fingerprint, package, source_data

SEED = "zhiye-recheck-1"
QUOTAS = {
    "intent": {"dev": 11, "holdout": 5},
    "retrieval": {"dev": 14, "holdout": 6},
    "dialogues": {None: 8},
    "agent_tasks": {None: 6},
}


def sample():
    raw = source_data()
    sheets = package()[0]["sheets"]
    selected = {}
    for k, strata in QUOTAS.items():
        keep = set()
        for split, n in strata.items():
            ids = [r["id"] for r in raw[k] if r.get("split") == split]
            if len(ids) < n:
                raise ValueError(f"{NAMES[k]} 分层题量不足")
            keep.update(sorted(ids, key=lambda i: fingerprint([SEED, k, split, i]))[:n])
        selected[k] = [r[0] for r in sheets[k]["rows"] if r[0] in keep]
    return selected


def selected_rows(folder, ids):
    batch = validate.load(folder)
    if batch.errors:
        batch.require()
    rows = {}
    for k, wanted in ids.items():
        items = {r["id"]: r for r in batch.data[k]}
        missing = [i for i in wanted if i not in items]
        if missing:
            raise ValueError(f"{folder} 的{NAMES[k]}缺少复标题目 " + "、".join(missing))
        rows[k] = {i: items[i] for i in wanted}
    return rows


def measures(k, row):
    if k == "intent":
        return {"意图类别": row["expected"]}
    if k == "retrieval":
        return {"检索文档集合": None if row["gold"] is None else set(row["gold"])}
    if k == "agent_tasks":
        return {"任务总体结果": row["outcome"]}
    return {
        "对话 · " + name: val
        for field in ("scores", "risks")
        for name, val in row[field].items()
    }


def agreement(name, pairs):
    first, second, both, different = [], [], [], []
    same = 0
    for i, left, right in pairs:
        if left in (None, UNSURE):
            (both if right in (None, UNSURE) else first).append(i)
        elif right in (None, UNSURE):
            second.append(i)
        elif left != right:
            different.append(i)
        else:
            same += 1
    n = same + len(different)
    rate = f"{same / n:.1%}" if n else "—"
    cases = " | ".join("、".join(x) or "—" for x in (first, second, both, different))
    return f"| {name} | {same}/{n} | {rate} | {cases} |"


def report(first, second, ids):
    if first.resolve() == second.resolve():
        raise ValueError("请使用两个不同目录，第二轮应从空白工作簿开始")
    lines = [
        "# 知页人工复标一致性",
        "",
        f"同一人两轮复标，分层抽取 50 题，种子 `{SEED}`。不能作为独立双人标注或模型准确率。",
        "仅比较两轮均能判断的题目。文档集合忽略顺序，两轮都选“不能”视为一致。分数须完全相同。",
        "",
        "| 维度 | 一致 / 可比 | 一致率 | 仅首轮无法判断 | 仅次轮无法判断 | 两轮均无法判断 | 不一致编号 |",
        "|---|---:|---:|---|---|---|---|",
    ]
    a, b = selected_rows(first, ids), selected_rows(second, ids)
    for k, wanted in ids.items():
        groups = {}
        for i in wanted:
            left, right = measures(k, a[k][i]), measures(k, b[k][i])
            for name, v in left.items():
                groups.setdefault(name, []).append((i, v, right[name]))
        lines.extend(agreement(name, pairs) for name, pairs in groups.items())
    return "\n".join(lines) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--first", type=Path, help="第一轮初标目录")
    parser.add_argument("--second", type=Path, help="第二轮复标目录")
    parser.add_argument("--output", type=Path, help="另存为新文件，默认直接显示")
    args = parser.parse_args(argv)
    if bool(args.first) != bool(args.second):
        parser.error("请同时指定 --first 和 --second，或都不指定以获取编号")
    ids = sample()
    text = (
        report(args.first, args.second, ids)
        if args.first
        else "".join(i + "\n" for items in ids.values() for i in items)
    )
    if args.output:
        try:
            with args.output.open("x", encoding="utf-8") as stream:
                stream.write(text)
        except FileExistsError as exc:
            raise ValueError("目标文件已存在，请换一个文件名") from exc
    else:
        print(text, end="")


if __name__ == "__main__":
    validate.run(main)
