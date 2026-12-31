"""复核原题与人工初标的分歧。只从已校验的数据取标签，不信任 CSV 中的显示值。"""

from __future__ import annotations

import csv
from copy import deepcopy
from pathlib import Path

from .schema import INTENTS, UNSURE

HEADER = ("题号", "问题", "初标", "原标", "备注", "复核结论", "复核原因")
DISPLAY = ("id", "question", "initial", "original", "note")
CHOICES = ("保留人工", "采纳原标", "剔除")
FIELDS = {"intent": ("query", "expected"), "retrieval": ("q", "gold")}


def _label(suite, value):
    if value is None:
        return UNSURE
    if suite == "intent":
        if value not in INTENTS:
            raise ValueError("意图代码无效，请重新检查标注表")
        return INTENTS[value]
    return "、".join(sorted(value)) if value else "不能回答"


def differences(records: dict, raw: dict) -> list[dict]:
    """Compare only reviewed source questions. Document order is immaterial."""
    result = []
    seen = set()
    for suite, (question, field) in FIELDS.items():
        lookup = {r["id"]: r for r in raw.get(suite, [])}
        for row in records.get(suite, []):
            rid = row["id"]
            if (
                rid in seen
                or rid not in lookup
                or row[question] != lookup[rid][question]
            ):
                raise ValueError(f"{rid} 题号或题目与原题不符，或题号重复")
            seen.add(rid)
            initial = _label(suite, row[field])
            original = _label(suite, lookup[rid][field])
            if initial != original:
                result.append(
                    {
                        "id": rid,
                        "question": row[question],
                        "initial": initial,
                        "original": original,
                        "note": row.get("note") or "",
                    }
                )
    return result


def _formula(text):
    return text.lstrip().lstrip("\ufeff").lstrip().startswith(tuple("=+-@＝＋－＠"))


def _display(item):
    # A visible text prefix survives CSV re-saving in Excel, unlike a leading
    # apostrophe in some editor versions. The original note remains in JSON.
    fields = []
    for name in DISPLAY:
        text = item[name].replace("\r\n", "\n").replace("\r", "\n")
        fields.append("原文 " + text if _formula(text) else text)
    return fields


def write_review(path: Path, differences) -> None:
    if not differences:
        return
    with path.open("x", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(HEADER)
        writer.writerows(_display(row) + ["", ""] for row in differences)


def _decision(item, choice, reason):
    rid = item["id"]
    if choice not in CHOICES:
        raise ValueError(f"{rid} 的复核结论请选择保留人工、采纳原标或剔除")
    if choice == "保留人工" and item["initial"] == UNSURE:
        raise ValueError(f"{rid} 初标无法判断，请采纳原标、剔除或先回标注表修订")
    if not isinstance(reason, str) or not reason.strip():
        raise ValueError(f"{rid} 缺少复核原因，请写明依据")
    if _formula(reason) or "\x00" in reason:
        raise ValueError(f"{rid} 的复核原因请用普通文字，避免以公式符号开头")
    return {"decision": choice, "reason": reason.strip()}


def read_review(path: Path, differences) -> dict[str, dict]:
    """Allow complete-row reordering, but reject changed or incomplete records."""
    if not differences and not path.exists():
        return {}
    index = {r["id"]: r for r in differences}
    result = {}
    try:
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            rows = csv.reader(handle, strict=True)
            if next(rows, None) != list(HEADER):
                raise ValueError(
                    "复核表列名或顺序已变动，请使用原表头并保存为 CSV UTF-8"
                )
            for line, cells in enumerate(rows, 2):
                if len(cells) != len(HEADER):
                    raise ValueError(f"复核表第 {line} 行列数不正确")
                rid = cells[0]
                if rid not in index or rid in result:
                    raise ValueError(f"复核表第 {line} 行题号未知或重复")
                fixed = [s.replace("\r\n", "\n").replace("\r", "\n") for s in cells[:5]]
                if fixed != _display(index[rid]):
                    raise ValueError(f"{rid} 的前五列与初标记录不符，请检查错行或改动")
                result[rid] = _decision(index[rid], cells[5].strip(), cells[6])
    except (csv.Error, UnicodeError) as exc:
        raise ValueError("复核表格式错误，请另存为 CSV UTF-8") from exc
    except FileNotFoundError as exc:
        raise ValueError("找不到复核表，请先生成分歧记录") from exc
    missing = index.keys() - result.keys()
    if missing:
        raise ValueError("复核表缺少题号 " + "、".join(sorted(missing)))
    return result


def apply(records: dict, raw: dict, decisions: dict) -> dict:
    """Apply only explicit decisions to fresh copies; never overwrite input."""
    items = {d["id"]: d for d in differences(records, raw)}
    if items.keys() != decisions.keys():
        raise ValueError("复核结论缺少题号或包含多余题号，请重新核对分歧记录")
    result = deepcopy(records)
    for suite, (_, field) in FIELDS.items():
        if suite not in result:
            continue
        originals = {r["id"]: r[field] for r in raw.get(suite, [])}
        kept = []
        for row in result[suite]:
            rid = row["id"]
            if rid in items:
                decision = decisions[rid]
                action = _decision(
                    items[rid], decision.get("decision"), decision.get("reason")
                )
                if action["decision"] == "剔除":
                    continue
                old = deepcopy(originals[rid])
                row["review"] = {"initial": row[field], "original": old, **action}
                if action["decision"] == "采纳原标":
                    row[field] = deepcopy(old)
            kept.append(row)
        result[suite] = kept
    return result
