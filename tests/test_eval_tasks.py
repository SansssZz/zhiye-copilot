import json
import sqlite3
from collections import Counter
from pathlib import Path

import pytest

from evaluations import eval_tasks as runner


def test_data_counts_and_dialogue_languages():
    suites = runner.check_data()
    assert Counter(d.get("lang", "zh") for d in suites["dialogues"]) == {
        "zh": 28,
        "en": 5,
        "zh-en": 4,
        "en-zh": 2,
        "mix": 1,
    }
    assert set(suites) == {"development", "dialogues", "holdout"}


@pytest.mark.parametrize(
    ("family", "prompt"), [("one", "unrelated"), ("two", "测 试？")]
)
def test_overlap_rejected(family, prompt):
    with pytest.raises(ValueError, match="Duplicate case|Cross-split"):
        runner.validate(
            {
                "train": [
                    {
                        "id": "a",
                        "group": "one",
                        "steps": [{"q": "测试!", "k": "clarify"}],
                    }
                ],
                "other": [
                    {
                        "id": "b",
                        "group": family,
                        "steps": [{"q": prompt, "k": "clarify"}],
                    }
                ],
            }
        )


def test_wrong_evidence_and_language():
    check = {"source": "a.md", "evidence": "alpha", "reply": "en", "tools": ["balance"]}
    bad = {
        "answer": "不相关",
        "card": {"sources": [{"name": "b.md", "quote": "alpha"}]},
    }
    assert set(runner.verify_reply(check, bad)) == {"citation", "language", "tool_path"}
    good = {
        "answer": "approved",
        "path": ["balance"],
        "card": {"sources": [{"name": "a.md", "quote": "alpha beta"}]},
    }
    assert not runner.verify_reply(check, good)


def test_oracle_fails_silent_duplicate_and_balance_errors(tmp_path):
    db = sqlite3.connect(tmp_path / "scratch.db")
    try:
        db.row_factory = sqlite3.Row
        db.execute("CREATE TABLE staff_demo(owner TEXT,balance INTEGER)")
        db.execute(
            "CREATE TABLE applications(id TEXT,owner TEXT,kind TEXT,state TEXT,body TEXT)"
        )
        db.execute("INSERT INTO staff_demo VALUES('E001',8)")
        db.execute(
            "INSERT INTO applications VALUES('x','E001','repair','pending','{}')"
        )
        oracle = runner.Oracle({"E001": 9})
        errors = oracle.check({"q": "just checking"}, {"answer": "ok"}, db, "E001")
        assert set(errors) == {"unexpected_write", "balance"}
        with pytest.raises(RuntimeError):
            runner.check_sqlite(db, tmp_path / "other")
    finally:
        db.close()


def test_summary_uses_only_observed_checks():
    rows = [
        {"ms": 1, "steps": [{"skill_ok": True}], "errors": [], "result": "pass"},
        {
            "ms": 2,
            "steps": [{"parameters_ok": False}],
            "errors": ["db_parameters"],
            "result": "fail",
        },
        {"ms": 999, "steps": [], "errors": [], "result": "needs_local"},
    ]
    result = runner.summary(rows)
    assert result["skill_selection"] == {"pass": 1, "checked": 1}
    assert result["arguments"] == {"pass": 0, "checked": 1}
    assert result["p95_ms"] == 2
    assert result["needs_local"] == 1


@pytest.mark.integration
def test_state_regression_and_poisoned_calendar(tmp_path, monkeypatch):
    # Deliberately poison a tool result. No external model/service is involved.
    cases = {c["id"]: c for c in runner.load("development")}
    with runner.isolated("fast") as env:
        db_root = Path(env[1].execute("PRAGMA database_list").fetchone()[2]).parent
        ok = runner.run_case(env, cases["A03"], "fast")
        assert ok["result"] == "pass" and ok["final_states"] == ["approved"]
        assert runner.run_case(env, cases["A08"], "fast")["result"] == "pass"
        monkeypatch.setattr(
            env[-1], "mcp", lambda *_: {"weekday": "周日", "day": "2027-01-03"}
        )
        poisoned = runner.run_case(env, cases["A03"], "local")
        assert "mcp_output" in poisoned["errors"]
        assert poisoned["result"] == "fail"
        runner.save_report("development", "fast", "small", [ok], tmp_path)
        report = (tmp_path / "development-fast-small.json").read_text()
        assert json.loads(report)["summary"]["pass"] == 1
        assert not any(
            value in report for cookies in env[2].values() for value in cookies.values()
        )
    assert not db_root.exists()


def test_payslip_boundary_language():
    from backend.memory.dialogue import route

    mode, answer = route("Where is my PAYSLIP?", "smart", "", None)
    assert mode == "unsupported" and "HR" in answer and "can't access" in answer
    assert "薪资" in route("我想查我的 payslip", "smart", "", None)[1]


def test_compare_rejects_replacing_local_results_with_partial_reruns():
    from evals.compare import compare

    base = {
        "suite": "dialogues",
        "mode": "local",
        "embedding": "small",
        "sha256": "a",
        "clock": "today",
        "generation": "model",
        "tools": "real",
        "cases": [{"id": "D01", "result": "fail"}, {"id": "D02", "result": "pass"}],
    }
    with pytest.raises(ValueError, match="Different mode"):
        compare(base, dict(base, mode="fast"))
    with pytest.raises(ValueError, match="Different task IDs"):
        compare(base, dict(base, cases=[base["cases"][1]]))
    assert compare(
        base, dict(base, cases=[{"id": "D01", "result": "pass"}, base["cases"][1]])
    ) == [("D01", "fail", "pass")]


def test_only_compare_prose_language_and_check_citation_index():
    en = {"reply": "en"}
    assert (
        runner.verify_reply(
            en, {"answer": "Details:\n> 原文在此\nPlease specify a date."}
        )
        == []
    )
    assert "language" in runner.verify_reply(en, {"answer": "请确认。\n> 模拟规则"})
    assert "language" in runner.verify_reply(en, {"answer": "> English quote alone"})
    refs = [{"name": "a.md", "quote": "fact"}, {"name": "b.md", "quote": "other"}]
    target = {"lib": "github", "source": "a.md", "evidence": "fact"}
    assert "citation_index" in runner.verify_reply(
        target, {"answer": "fact [2]", "card": {"sources": refs}}
    )
    assert (
        runner.verify_reply(target, {"answer": "fact [1]", "card": {"sources": refs}})
        == []
    )
