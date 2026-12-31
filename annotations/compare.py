"""Compare a complete human first pass with historical intent/retrieval keys."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from annotations.adjudicate import differences, write_review
from annotations.schema import NAMES, dump, fingerprint, source_data
from annotations.validate import load, parser, run

CSV = "分歧复核.csv"
SNAP = "初标快照.json"


def snapshot(batch):
    batch.require()
    return {"manifest": batch.manifest, "rows": batch.data}


def get_path(folder, batch):
    return folder / "reviews" / fingerprint(snapshot(batch))[:16]


def check_snapshot(directory, batch):
    saved = directory / SNAP
    if (
        not saved.is_file()
        or saved.read_text(encoding="utf-8") != dump(snapshot(batch)) + "\n"
    ):
        raise ValueError(
            "当前初标没有匹配的复核记录。请先生成对比，初标有改动时请重新复核。"
        )


def overview(rows, diffs):
    body = [
        "# 初标与原有标签的差异",
        "",
        "按题号逐项比较。原标签也可能有误，复核时请回到用户问题或制度原文。",
        "",
        "| 内容 | 初标数 | 与原标不同（含无法判断） |",
        "|---|---:|---:|",
    ]
    changed = {r["id"] for r in diffs}
    for k, items in rows.items():
        count = (
            str(sum(i["id"] in changed for i in items))
            if k in ("intent", "retrieval")
            else "不对比"
        )
        body.append(f"| {NAMES[k]} | {len(items)} | {count} |")
    body += ["", "对话和任务是对本次回放的评价。历史自动验收没有使用同一套人工量表。"]
    if diffs:
        body += [
            "",
            f"请用 Excel 或 WPS 打开 {CSV}。保留前五列，逐行填写“复核结论”和“复核原因”。",
            "复核结论限填“保留人工”“采纳原标”或“剔除”。无法判断时请采纳有依据的原标、剔除，或改初标后重新对比。",
            "保存为 CSV UTF-8，保持原文件名。复核完成后导出结果。",
        ]
    else:
        body += ["", "没有需要裁决的分歧，可以直接导出。"]
    return "\n".join(body) + "\n"


def prepare(folder, batch):
    snap = snapshot(batch)
    where = get_path(folder, batch)
    diffs = differences(batch.data, source_data())
    if where.exists():
        check_snapshot(where, batch)
        if diffs and not (where / CSV).is_file():
            raise ValueError("记录中的复核表丢失，请从备份恢复，或在新目录中重新对比")
        return where, len(diffs)
    where.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=where.parent) as tmp:
        stage = Path(tmp) / "review"
        stage.mkdir()
        (stage / SNAP).write_text(dump(snap) + "\n", encoding="utf-8")
        (stage / "复核说明.md").write_text(
            overview(batch.data, diffs), encoding="utf-8"
        )
        if diffs:
            write_review(stage / CSV, diffs)
        stage.rename(where)
    return where, len(diffs)


def main():
    args = parser("只有完成全部所选题目的初标才会生成分歧记录。").parse_args()
    where, n = prepare(args.folder, load(args.folder, args.suite))
    print("复核目录", where)
    if n:
        print(f"共 {n} 条分歧。请填写「{CSV}」最后两列，保存为 CSV UTF-8。")
        print("复核结论可填 保留人工、采纳原标、剔除。每一条均需填写复核原因。")
    else:
        print("没有待裁决的分歧，可以导出。")
    if os.environ.get("ZHIYE_REVEAL") == "1" and sys.platform == "darwin":
        import subprocess

        subprocess.run(["open", str(where)], check=False)


if __name__ == "__main__":
    run(main)
