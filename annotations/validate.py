"""Import workbooks read-only, ignoring every Excel formula result."""

from __future__ import annotations

import argparse
import json
import sys
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from string import ascii_uppercase as ABC

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from annotations.schema import (
    COLUMNS,
    DEFAULT,
    DOCS,
    HEADER,
    LABELS,
    NAMES,
    SIZE,
    SOURCES,
    UNSURE,
    digest,
    package,
    source_data,
)
from annotations.xlsx_read import Formula, read_rows


@dataclass
class Batch:
    manifest: dict
    data: dict = field(default_factory=dict)
    errors: list = field(default_factory=list)
    missing: dict = field(default_factory=dict)

    def require(self):
        if self.errors:
            raise ValueError("请先修正下列问题。\n" + "\n".join(self.errors[:15]))
        gaps = [f"{NAMES[k]} 还差 {len(v)} 条" for k, v in self.missing.items() if v]
        if gaps:
            if "prelabel_sha256" in self.manifest:
                raise ValueError("，".join(gaps) + "。请逐条复核后在蓝色列选择“已审核”。")
            raise ValueError("，".join(gaps) + "。请先完成初标，再查看分歧。")


def normalize(question):
    return "".join(unicodedata.normalize("NFKC", question).casefold().split()).rstrip(
        "。.?!！？，,"
    )


def clean(v):
    if isinstance(v, (Formula, bool)):
        raise ValueError("请直接填写文字或分值，不能粘贴公式或布尔值")  # noqa: TRY004
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return str(v).strip() if v is not None else ""


def parse(k, origin, values, seen):
    cells = [clean(v) for v in values]
    if not any(cells):
        return None
    if len(cells) != len(COLUMNS[k]):
        raise ValueError("填写列数不正确")
    for val, (name, options, _) in zip(cells, COLUMNS[k]):
        if options and val and val not in options:
            raise ValueError(f"「{name}」请使用下拉选项")
        if len(val) > 2000:
            raise ValueError(f"「{name}」请限制在 2000 字内")
    note = cells[-1]
    item = {"id": origin["id"], "note": note}
    if k in ("intent", "new"):
        intent = cells[-2]
        if not intent:
            raise ValueError("还未选择人工意图")
        if k == "new":
            q = cells[0]
            if not normalize(q) or intent == UNSURE:
                raise ValueError("自拟问题需要题目和明确类别，不填写请清空该行黄色格")
            if normalize(q) in seen:
                raise ValueError("自拟问题与已有题目重复")
            seen.add(normalize(q))
            item.update(split="new", query=q)
        else:
            item.update(
                split=origin["split"],
                query=origin["query"],
                language=origin["language"],
            )
            if intent == UNSURE and not note:
                raise ValueError("无法判断时请写原因")
        item["expected"] = LABELS.get(intent)
    elif k == "retrieval":
        ans, first, second, third, _ = cells
        chosen = [n + ".md" for n in cells[1:4] if n]
        if not ans or not note:
            raise ValueError("请选择能否回答并写下依据或原因")
        if ans == "能" and (
            not first or (third and not second) or len(set(chosen)) != len(chosen)
        ):
            raise ValueError("请从第一栏起连续选择 1 至 3 篇不同的制度")
        if ans != "能" and chosen:
            raise ValueError("不能回答或无法判断时请清空文档栏")
        item.update(
            split=origin["split"], q=origin["q"], gold=None if ans == UNSURE else chosen
        )
    else:
        for v, (name, _, _) in zip(cells[:-1], COLUMNS[k][:-1]):
            if not v:
                raise ValueError(f"还缺「{name}」")
        if k == "dialogues":
            if not note and any(v in ("是", "0", UNSURE) for v in cells[:-1]):
                raise ValueError("出现 0 分、风险或无法判断，请在备注说明轮次和原因")
            item["scores"] = {
                col[0]: int(v) if v != UNSURE else None
                for col, v in zip(COLUMNS[k], cells[:5])
            }
            item["risks"] = {col[0]: v for col, v in zip(COLUMNS[k][5:8], cells[5:8])}
        else:
            status = cells[5]
            if cells[4] == "不适用":
                raise ValueError("最终状态须核查，缺证据可选无法判断")
            target = (
                "失败"
                if "未通过" in cells[:5]
                else UNSURE
                if UNSURE in cells[:5]
                else "成功"
            )
            if status != target:
                raise ValueError(
                    "总体结果与分项矛盾，请核查未通过项、缺失证据及最终状态"
                )
            if status != "成功" and not note:
                raise ValueError("失败或无法判断时，请写明步骤和原因")
            item["checks"] = {col[0]: v for col, v in zip(COLUMNS[k], cells[:5])}
            item["outcome"] = status
    return item


def inspect_sheet(batch, k, desc, origins, rows, seen, draft=None):
    label = NAMES[k]
    cols = desc["base"] + [x[0] for x in desc["inputs"]] + ["填写状态"]
    end = len(cols) + 1
    if draft is not None:
        cols.append("人工审核")
        if k == "intent":
            cols.extend(["原表意图", "原表依据"])
    start = 2 + len(desc["base"])
    if any(rows.get(HEADER, {}).get(i) != name for i, name in enumerate(cols, 2)):
        raise ValueError(f"{label} 第 {HEADER} 行的列名或顺序变了，请恢复表头")
    ref = {row[0]: row for row in desc["rows"]}
    found = set()
    entries = []
    batch.data[k] = entries
    batch.missing[k] = []
    for n, row in sorted(rows.items()):
        if n <= HEADER:
            continue
        ident = row.get(2)
        if n > HEADER + len(ref) or any(col < 2 or col > len(cols) + 1 for col in row):
            batch.errors.append(f"{label} 第 {n} 行超出范围，请勿自行添加行列")
            continue
        if ident not in ref or isinstance(ident, Formula) or ident in found:
            batch.errors.append(f"{label} B{n} 编号缺失、重复或不在原题库")
            continue
        found.add(ident)
        if any(
            isinstance(row.get(i), Formula) or row.get(i) != v
            for i, v in enumerate(ref[ident], 2)
        ):
            batch.errors.append(
                f"{label} 第 {n} 行 {ident} 的题目或回放已变动，请核对原文"
            )
            continue
        try:
            values = [row.get(c) for c in range(start, end)]
            entry = parse(k, origins[ident], values, seen)
            if draft is not None:
                status = clean(row.get(end + 1))
                if status not in ("待审核", "已审核", ""):
                    raise ValueError("请在人工审核列选择待审核或已审核")
                original = draft["before"].get(ident) if k == "intent" else None
                if k == "intent" and [clean(row.get(c)) for c in (8, 9)] != [
                    clean(v) for v in (original or [None, None])
                ]:
                    raise ValueError("原表对照列有变动，请只修改黄色标注列和蓝色审核列")
                if status != "已审核":
                    batch.missing[k].append((n, ident))
                    continue
                if entry is None:
                    raise ValueError("已审核行缺少标注")
                suggestion = draft["draft"][k][ident]
                entry["annotation"] = {
                    "method": "AI 预标注 + 人工复核",
                    "reviewed": True,
                    "original": original,
                    "suggestion": suggestion,
                    "modified": list(map(clean, values)) != list(map(clean, suggestion)),
                }
            if entry is None:
                if k != "new":
                    batch.missing[k].append((n, ident))
            else:
                entries.append(entry)
        except ValueError as exc:
            batch.errors.append(
                f"{label} {ABC[start - 1]}{n} 至 {ABC[end - 2]}{n}（{ident}）{exc}"
            )
    if found != set(ref):
        batch.errors.append(
            f"{label} 缺失编号 " + "、".join(sorted(set(ref) - found)[:6])
        )
    entries.sort(key=lambda x: x["id"])


def load(folder=DEFAULT, suite=None):
    payload, expected = package()
    if not (folder / "manifest.json").is_file():
        raise ValueError("找不到随表提供的 manifest.json，请保留标注表所在目录")
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    draft = None
    if "prelabel_sha256" in manifest:
        snapshot = folder / "预标注快照.json"
        if not snapshot.is_file() or digest(snapshot) != manifest["prelabel_sha256"]:
            raise ValueError("预标注快照缺失或已变更，请恢复原始快照")
        expected = dict(expected, prelabel_sha256=manifest["prelabel_sha256"])
        draft = json.loads(snapshot.read_text(encoding="utf-8"))
    if manifest != expected:
        raise ValueError(
            "题库、制度、回放或模板版本发生变化，请用对应版本检查，不能混用"
        )
    raw = source_data()
    questions = {normalize(row["query"]) for row in raw["intent"]}
    raw["new"] = [{"id": r[0]} for r in payload["sheets"]["new"]["rows"]]
    batch = Batch(manifest)
    keys = [suite] if suite else list(SOURCES)
    if "intent" in keys:
        keys.append("new")
    for k in keys:
        path = folder / (("intent" if k == "new" else k) + ".xlsx")
        if not path.is_file():
            raise ValueError(f"未找到 {path.name}，请使用原文件名")
        rows = read_rows(path, NAMES[k])
        if draft is not None and k != "new" and set(draft["draft"][k]) != {
            v["id"] for v in raw[k]
        }:
            raise ValueError("预标注编号与题库不匹配")
        inspect_sheet(
            batch,
            k,
            payload["sheets"][k],
            {v["id"]: v for v in raw[k]},
            rows,
            questions,
            draft if k != "new" else None,
        )
        if k == "retrieval":
            source = read_rows(path, "制度原文")
            actual = [(r.get(2), r.get(3)) for i, r in source.items() if i > HEADER]
            if (
                len(actual) != len(DOCS)
                or dict(actual) != DOCS
                or any(isinstance(v, Formula) for row in actual for v in row)
            ):
                raise ValueError("制度原文被修改，请恢复原文")
    return batch


def display(batch):
    total = done = 0
    for k, items in batch.data.items():
        if k == "new":
            print(f"自拟新题    {len(items)} 条，选填，不计入总数")
            continue
        total += SIZE[k]
        done += len(items)
        gaps = batch.missing[k]
        hint = f"    下次可从第 {gaps[0][0]} 行 {gaps[0][1]} 继续" if gaps else ""
        print(f"{NAMES[k]}    {len(items)} / {SIZE[k]}{hint}")
    stage = "已人工审核" if "prelabel_sha256" in batch.manifest else "有效初标"
    print(f"{stage}    {done} / {total}    需纠正 {len(batch.errors)} 处")


def parser(description):
    p = argparse.ArgumentParser(description=description)
    p.add_argument(
        "--folder",
        type=Path,
        default=DEFAULT,
        help="四份 Excel 表及 manifest.json 所在目录",
    )
    p.add_argument(
        "--suite", choices=list(SOURCES), help="只处理一类。默认处理全部四类。"
    )
    return p


def main():
    p = parser("检查初标数据和填写进度。脚本只读，不修改工作簿。")
    p.add_argument("--strict", action="store_true", help="要求必填题目全部完成")
    args = p.parse_args()
    batch = load(args.folder, args.suite)
    display(batch)
    if args.strict or batch.errors:
        batch.require()


def run(fn):
    try:
        fn()
    except (ValueError, OSError) as exc:
        print(str(exc), file=sys.stderr)
        raise SystemExit(1) from None


if __name__ == "__main__":
    run(main)
