"""Export a new, immutable-by-convention adjudication snapshot."""

from __future__ import annotations

import datetime as dt
import json
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from annotations.adjudicate import apply, differences, read_review
from annotations.compare import CSV, check_snapshot, get_path
from annotations.rescore import summarize
from annotations.schema import NAMES, ROOT, UNSURE, digest, dump, source_data
from annotations.validate import load, parser, run


def report(original, final, decisions):
    lines = [
        "# 知页人工复核结果",
        "",
        "意图与检索采用复核后的标签。对话与任务分开统计本次本地回放的人工评价。自拟题没有历史预测。",
        "本次结果不改变历史分数。已公开的题目不能当作全新的独立测试。",
        "",
        "| 内容 | 初标 | 剔除 | 导出 |",
        "|---|---:|---:|---:|",
    ]
    for key, rows in final.items():
        lines.append(
            f"| {NAMES[key]} | {len(original[key])} | {len(original[key]) - len(rows)} | {len(rows)} |"
        )
    if any("annotation" in item for group in original.values() for item in group):
        lines[2:2] = ["标注方式为 AI 预标注 + 人工逐条复核，未进行双人独立标注。", ""]
    if decisions:
        lines += [
            "",
            "分歧裁决  "
            + "，".join(
                f"{k} {sum(v['decision'] == k for v in decisions.values())} 条"
                for k in ("保留人工", "采纳原标", "剔除")
            ),
        ]
    if dialog := final.get("dialogues"):
        lines += ["", "## 对话评分", "", "各项满分 2 分，各自排除无法判断项。"]
        for metric in dialog[0]["scores"]:
            vals = [
                r["scores"][metric] for r in dialog if r["scores"][metric] is not None
            ]
            score = f"{sum(vals) / len(vals):.2f}" if vals else "无有效评分"
            lines.append(f"- {metric}　{score}（{len(vals)} 条可评）")
        for metric in dialog[0]["risks"]:
            vals = [r["risks"][metric] for r in dialog]
            lines.append(
                f"- {metric}　是 {vals.count('是')} 条，否 {vals.count('否')} 条，无法判断 {vals.count(UNSURE)} 条"
            )
    if tasks := final.get("agent_tasks"):
        vals = [r["outcome"] for r in tasks]
        n = len(tasks) - vals.count(UNSURE)
        success = vals.count("成功")
        rate = f"{success}/{n}（{success / n:.1%}）" if n else "无可判断任务"
        lines += [
            "",
            "## 任务结果",
            "",
            f"成功 {success} 条，失败 {vals.count('失败')} 条，无法判断 {vals.count(UNSURE)} 条。可判断任务中的完成率为 {rate}。",
        ]
    lines += ["", summarize(ROOT, final)]
    return "\n".join(lines) + "\n"


def finalize(folder, batch):
    batch.require()
    review = get_path(folder, batch)
    check_snapshot(review, batch)
    raw = source_data()
    diffs = differences(batch.data, raw)
    decisions = read_review(review / CSV, diffs)
    final = apply(batch.data, raw, decisions)
    now = dt.datetime.now(dt.timezone.utc)  # noqa: UP017
    where = folder / "gold" / (now.strftime("%Y%m%dT%H%M%S%fZ") + "-" + review.name)
    where.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=where.parent) as tmp:
        stage = Path(tmp) / "output"
        stage.mkdir()
        for key, items in final.items():
            if not items and key == "new":
                continue
            with (stage / f"{key}.jsonl").open("x", encoding="utf-8") as f:
                for row in items:
                    print(dump(row), file=f)
        (stage / "评测报告.md").write_text(
            report(batch.data, final, decisions), encoding="utf-8"
        )
        (stage / "裁决记录.json").write_text(dump(decisions) + "\n", encoding="utf-8")
        result = {
            "created_utc": now.isoformat(),
            "batch": review.name,
            "source": batch.manifest,
            "counts": {key: len(items) for key, items in final.items()},
            "files": {f.name: digest(f) for f in sorted(stage.iterdir())},
        }
        (stage / "manifest.json").write_text(
            json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        stage.rename(where)
    return where


def main():
    args = parser("按题号验证全部分歧裁决，保留原文件并新建结果目录。").parse_args()
    target = finalize(args.folder, load(args.folder, args.suite))
    print("已生成复核数据与评测报告", target)
    if os.environ.get("ZHIYE_REVEAL") == "1" and sys.platform == "darwin":
        import subprocess

        subprocess.run(["open", str(target)], check=False)


if __name__ == "__main__":
    run(main)
