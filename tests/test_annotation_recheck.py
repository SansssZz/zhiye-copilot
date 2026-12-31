"""除真实题号和分层外，仅在内存中使用模拟标注。"""

from collections import Counter
from copy import deepcopy

import pytest

from annotations import recheck, validate
from annotations.schema import COLUMNS, UNSURE, source_data


def test_id_list_blind_stable_and_stratified(capsys):
    recheck.main([])
    ids = capsys.readouterr().out.splitlines()
    assert len(ids) == len(set(ids)) == 50
    assert ids == [i for group in recheck.sample().values() for i in group]
    rows = source_data()
    for k, counts in {
        "intent": {"dev": 11, "holdout": 5},
        "retrieval": {"dev": 14, "holdout": 6},
        "dialogues": {None: 8},
        "agent_tasks": {None: 6},
    }.items():
        assert Counter(r.get("split") for r in rows[k] if r["id"] in ids) == counts


@pytest.fixture
def rounds(tmp_path, monkeypatch):
    ids = recheck.sample()
    a = validate.Batch({}, missing={"intent": [(19, "未抽中")]})
    example = {
        "intent": {"expected": "other"},
        "retrieval": {"gold": ["a.md", "b.md"]},
        "dialogues": {
            "scores": {col[0]: 2 for col in COLUMNS["dialogues"][:5]},
            "risks": {col[0]: "否" for col in COLUMNS["dialogues"][5:8]},
        },
        "agent_tasks": {"outcome": "成功"},
    }
    a.data = {
        k: [dict(id=i, **deepcopy(example[k])) for i in group]
        for k, group in ids.items()
    }
    b = deepcopy(a)
    folders = {tmp_path / "初标": a, tmp_path / "次标": b}
    monkeypatch.setattr(validate, "load", folders.__getitem__)
    return ["--first", str(tmp_path / "初标"), "--second", str(tmp_path / "次标")], a, b


def test_agreement_by_field_and_exclusions(rounds, capsys):
    argv, a, b = rounds
    a.data["intent"][0]["expected"] = None
    b.data["intent"][1]["expected"] = None
    a.data["intent"][2]["expected"] = b.data["intent"][2]["expected"] = None
    b.data["intent"][3]["expected"] = "leave"
    b.data["retrieval"][0]["gold"].reverse()
    a.data["retrieval"][1]["gold"] = b.data["retrieval"][1]["gold"] = []
    b.data["retrieval"][2]["gold"] = None
    b.data["dialogues"][0]["scores"]["准确性"] = 0
    b.data["dialogues"][0]["risks"]["编造"] = UNSURE
    for r in b.data["agent_tasks"]:
        r["outcome"] = UNSURE
    b.data["intent"].reverse()
    before = deepcopy((a, b))
    recheck.main(argv)
    report = capsys.readouterr().out
    cases = " | ".join(r["id"] for r in a.data["intent"][:4])
    assert f"意图类别 | 12/13 | 92.3% | {cases}" in report
    assert "检索文档集合 | 19/19 | 100.0%" in report
    assert report.count("| 对话 · ") == 8
    assert "准确性 | 7/8 | 87.5%" in report
    assert "编造 | 7/7 | 100.0%" in report
    assert "任务总体结果 | 0/0 | —" in report
    assert "同一人" in report and "a.md" not in report
    assert before == (a, b)


def test_missing_or_invalid_or_self(rounds):
    argv, a, b = rounds
    with pytest.raises(ValueError, match="不同目录"):
        recheck.main(argv[:3] + [argv[1]])
    a.errors.append("模拟错误")
    with pytest.raises(ValueError, match="模拟错误"):
        recheck.main(argv)
    a.errors.clear()
    missing = b.data["retrieval"].pop()["id"]
    with pytest.raises(ValueError, match=missing):
        recheck.main(argv)


def test_never_overwrite(rounds, tmp_path):
    argv, _, _ = rounds
    path = tmp_path / "复标.md"
    recheck.main(argv + ["--output", str(path)])
    before = path.read_text(encoding="utf-8")
    assert "意图类别 | 16/16" in before
    with pytest.raises(ValueError, match="文件已存在"):
        recheck.main(["--output", str(path)])
    assert before == path.read_text(encoding="utf-8")
