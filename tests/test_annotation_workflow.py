"""Use only synthetic decisions in temporary directories. Never edit the user's Excel files."""

import csv
import json
from copy import deepcopy

import pytest

from annotations import compare, gold, validate
from annotations.export import export
from annotations.schema import (
    COLUMNS,
    DOCS,
    HEADER,
    SIZE,
    SOURCES,
    package,
    source_data,
)
from annotations.xlsx_read import Formula


def test_blind_records_cover_each_source():
    payload, manifest = package()
    assert len(DOCS) == 30
    raw = source_data()
    assert set(manifest["source"]) == set(SOURCES)
    for key, expected in SIZE.items():
        table = payload["sheets"][key]
        assert len(table["rows"]) == expected
        assert all(len(row) == len(table["base"]) for row in table["rows"])
        if key == "new":
            assert all(len(row) == 1 for row in table["rows"])
        else:
            assert {row[0] for row in table["rows"]} == {r["id"] for r in raw[key]}
    for key, field in [("intent", "query"), ("retrieval", "q")]:
        assert dict(payload["sheets"][key]["rows"]) == {
            r["id"]: r[field] for r in raw[key]
        }


def test_review_requires_all_questions_in_scope(tmp_path):
    batch = validate.Batch({}, data={"intent": []}, missing={"intent": [(8, "dev-01")]})
    with pytest.raises(ValueError, match="还差"):
        compare.prepare(tmp_path, batch)
    assert not list(tmp_path.iterdir())


def test_blank_workbooks_roundtrip_without_answers(tmp_path):
    folder = tmp_path / "标注 样例"
    export(folder)
    batch = validate.load(folder)
    assert not batch.errors
    assert {p.stem for p in folder.glob("*.xlsx")} == set(SOURCES)
    assert sum(len(batch.missing[key]) for key in SOURCES) == 250
    with pytest.raises(ValueError, match="已有文件"):
        export(folder)


def test_existing_workbook_is_never_overwritten(tmp_path):
    path = tmp_path / "intent.xlsx"
    path.write_bytes(b"untouched")
    with pytest.raises(ValueError, match="已有文件"):
        export(tmp_path)
    assert path.read_bytes() == b"untouched"


def test_template_version_guard(tmp_path):
    (tmp_path / "manifest.json").write_text("{}")
    with pytest.raises(ValueError, match="版本"):
        validate.load(tmp_path)


@pytest.mark.parametrize(
    ("key", "cells", "error"),
    [
        ("intent", ["无此意图", ""], "下拉"),
        ("intent", [Formula("=1"), ""], "公式"),
        ("intent", ["无法判断", " "], "原因"),
        ("new", ["abc?", "其他", ""], "重复"),
        ("retrieval", ["能", "仓库访问", "", "", ""], "依据"),
        ("retrieval", ["能", "仓库访问", "仓库访问", "", "文档"], "不同"),
        ("retrieval", ["不能", "仓库访问", "", "", "无"], "清空"),
        ("retrieval", ["能", "仓库访问", "", "访客登记", "依据"], "连续"),
        ("dialogues", [0, 1, 2, 1, 2, "否", "否", "否", ""], "原因"),
        ("dialogues", [2, 1, 2, 1, 2, "是", "否", "否", ""], "原因"),
        ("dialogues", [3, 1, 2, 1, 2, "否", "否", "否", ""], "下拉"),
        (
            "agent_tasks",
            ["通过", "不适用", "通过", "未通过", "通过", "成功", ""],
            "矛盾",
        ),
        (
            "agent_tasks",
            ["通过", "不适用", "通过", "不适用", "不适用", "成功", ""],
            "最终状态",
        ),
        (
            "agent_tasks",
            ["通过", "不适用", "通过", "通过", "无法判断", "无法判断", ""],
            "原因",
        ),
    ],
)
def test_validation_errors(key, cells, error):
    with pytest.raises(ValueError, match=error):
        validate.parse(
            key,
            {"id": "test", "query": "q", "q": "q", "language": "zh", "split": "dev"},
            cells,
            {"abc"},
        )


def test_real_zero_and_unknown():
    row = validate.parse(
        "dialogues",
        {"id": "D"},
        [0, 1.0, "2", 2, "无法判断", "否", "否", "否", "第一步"],
        set(),
    )
    assert list(row["scores"].values()) == [0, 1, 2, 2, None]
    assert validate.parse("dialogues", {"id": "X"}, [None] * 9, set()) is None
    assert (
        validate.parse("new", {"id": "N"}, ["新问题", "其他", None], set())["split"]
        == "new"
    )


def test_sorting_row_integrity_and_progress():
    tab = package()[0]["sheets"]["intent"]
    original = {r["id"]: r for r in source_data()["intent"]}
    labels = tab["base"] + [v[0] for v in COLUMNS["intent"]] + ["填写状态"]
    rows = {HEADER: dict(enumerate(labels, 2))}
    for i, row in enumerate(reversed(tab["rows"]), HEADER + 1):
        rows[i] = dict(enumerate(row, 2))
    rows[8].update({4: "其他", 6: Formula("=0")})
    valid = validate.Batch({})
    validate.inspect_sheet(valid, "intent", tab, original, rows, set())
    assert not valid.errors and len(valid.missing["intent"]) == 79
    assert valid.data["intent"][0]["id"] == rows[8][2]
    rows[8][3] = "被改写"
    rows[10][2] = rows[9][2]
    bad = validate.Batch({})
    validate.inspect_sheet(bad, "intent", tab, original, rows, set())
    assert len(bad.errors) == 3


def test_review_and_gold_are_separate_and_reproducible(tmp_path):
    raw = source_data()
    case = deepcopy(raw["intent"][0])
    before = case["expected"]
    case["expected"] = None
    batch = validate.Batch({"version": "test"}, data={"intent": [case]})
    where, n = compare.prepare(tmp_path, batch)
    assert n == 1
    with pytest.raises(ValueError, match="复核结论"):
        gold.finalize(tmp_path, batch)
    with (where / compare.CSV).open(encoding="utf-8-sig") as f:
        title, row = list(csv.reader(f))
    with (where / compare.CSV).open("w", encoding="utf-8-sig", newline="") as f:
        csv.writer(f).writerows([title, [*row[:5], "采纳原标", "核实边界"]])
    assert compare.prepare(tmp_path, batch) == (where, 1)
    out = gold.finalize(tmp_path, batch)
    restored = json.loads((out / "intent.jsonl").read_text(encoding="utf-8"))
    assert restored["expected"] == before and case["expected"] is None
    assert out != gold.finalize(tmp_path, batch)
    case["note"] = "已更改"
    with pytest.raises(ValueError, match="复核记录"):
        gold.finalize(tmp_path, batch)


def test_observation_statistics_do_not_assume_unknown_is_success(tmp_path):
    decisions = {"agent_tasks": [{"outcome": "无法判断"}]}
    batch = validate.Batch({"version": "test"}, data=decisions)
    _, n = compare.prepare(tmp_path, batch)
    assert n == 0
    out = gold.finalize(tmp_path, batch)
    assert "无可判断任务" in (out / "评测报告.md").read_text(encoding="utf-8")
