"""Checks for the unscored manual-review snapshot. No models required."""

import json
import re
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from annotations import capture


def test_observations_have_no_runner_verdicts_or_private_state():
    payload = json.loads(capture.DEFAULT.read_text(encoding="utf-8"))
    for name in capture.SUITES:
        source = capture.runner.DATA / f"{name}.jsonl"
        assert capture.runner.digest(source) == payload["meta"]["source_sha256"][name]
        cases = capture.runner.load(name)
        assert set(payload[name]) == {case["id"] for case in cases}
        for case in cases:
            row = payload[name][case["id"]]
            assert set(row) == {"prompt", "observed", "state"}
            assert not re.search(
                "zhiye15|password|Bearer |/Users/|skill_ok|parameters_ok", str(row)
            )
            for index in range(1, len(case["steps"]) + 1):
                assert re.search(rf"^{index}\. ", row["prompt"], re.MULTILINE)
                assert re.search(
                    rf"^{index}\. (?:\[\d{{3}}\]|未执行|未收到)",
                    row["observed"],
                    re.MULTILINE,
                )


def test_replay_stops_without_leaking_answers(monkeypatch):
    monkeypatch.setattr(capture.runner, "balances", lambda db: {"E001": 8})
    monkeypatch.setattr(capture.runner, "applications", lambda db: {})
    client = Mock()
    client.post.return_value = SimpleNamespace(
        status_code=403, json=lambda: {"detail": "无访问权限", "history": ["private"]}
    )
    observer = capture.Observer(client, None)
    observer.post("/chat")
    case = {
        "steps": [
            {"q": "查询", "contains": "gold"},
            {"action": "submit", "state": "pending"},
        ]
    }
    row = observer.render(case, [{"skill_ok": False}])
    assert row["observed"] == "1. [403] 无访问权限\n2. 未执行（回放提前结束）"
    assert not any(
        text in str(row) for text in ("gold", "pending", "private", "skill_ok")
    )
    client.post.assert_called_once()


def test_capture_refuses_overwrite(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["capture", "--out", str(capture.DEFAULT)])
    monkeypatch.setattr(capture, "capture", lambda: pytest.fail("Should not run model"))
    with pytest.raises(SystemExit) as error:
        capture.main()
    assert error.value.code == 2


def test_quote_condensing_preserves_prose_and_cross_language_sources():
    body = {
        "answer": "请核对\n> 流程.md · 先登记。次日办理。\n> 第二段。\n要提交吗？",
        "card": {"sources": [{"name": "desk.md", "quote": "Use form ABC-123."}]},
    }
    text = capture.describe_response(body, {"q": "测试"}, str)
    assert "流程.md · 先登记。…" in text and "要提交吗？" in text
    assert "[1] desk.md Use form ABC-123." in text
    assert "次日办理。第二段。" in capture.compact(
        body["answer"].split("要提交")[0].strip()
    )
