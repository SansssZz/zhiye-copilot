"""Offline office regression: application fields, permission checks and SQL effects."""

import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from threading import Barrier
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from backend.business import office
from backend.database.database import connect
from backend.memory.dialogue import Chat


class DemoDate(date):
    @classmethod
    def today(cls):
        return cls(2026, 10, 1)


@pytest.fixture
def demo(tmp_path, monkeypatch):
    monkeypatch.setattr(office, "date", DemoDate)
    monkeypatch.setattr(
        office, "mcp", lambda name, data: {"weekday": "周五", "day": data["day"]}
    )
    db = connect(tmp_path)
    office.init(db)
    yield SimpleNamespace(db=db, visible=lambda _: [], encode=None, thread={})
    db.close()


def ask(demo, text, user="E001"):
    body = Chat(device="a" * 32, session="test", q=text)
    return office.dispatch(demo, user, body, demo.thread, None, {})


def app_row(demo, ident):
    return demo.db.execute("SELECT * FROM applications WHERE id=?", (ident,)).fetchone()


def test_repair_free_text_and_refresh(demo):
    first = ask(demo, "帮我申请昨天补卡")
    assert "请补充原因" in first["answer"] and first["draft"] is None
    assert not office.drafts(demo.db, "E001")
    d = ask(demo, "地铁延误")["draft"]
    assert d["day"] == "2026-09-30" and d["reason"] == "地铁延误"
    demo.thread.clear()
    assert office.drafts(demo.db, "E001") == [d]
    assert not office.drafts(demo.db, "E002")
    assert not office.drafts(demo.db, "admin")
    assert not office.applications(demo.db, "admin")
    office.transition(demo.db, "E001", d["id"], "submit")
    assert not office.drafts(demo.db, "E001")
    saved = app_row(demo, d["id"])
    assert saved["state"] == "pending"
    assert json.loads(saved["body"]) == {"day": "2026-09-30", "reason": "地铁延误"}


@pytest.mark.parametrize(
    ("q", "expected"),
    [
        ("帮我申请昨天补卡，原因：忘打卡", "2026-09-30"),
        ("帮我申请 2026-09-22 补卡，原因：忘打卡", "2026-09-22"),
        ("帮我补9月25日的卡，原因：忘打卡", "2026-09-25"),
        ("帮我申请补卡，原因：忘打卡", "2026-10-01"),
        ("帮我申请明天一天年假，原因：体检", "2026-10-02"),
        ("帮我申请后天一天年假，原因：体检", "2026-10-03"),
    ],
)
def test_explicit_day(demo, q, expected):
    assert ask(demo, q)["draft"]["day"] == expected


@pytest.mark.parametrize(
    "q",
    [
        "帮我申请明天补卡，原因：忘打卡",
        "帮我申请上周五补卡，原因：忘打卡",
        "帮我申请补卡 2026-02-31，原因：忘打卡",
        "帮我申请昨天年假，原因：休息",
        "帮我申请明天两天年假，原因：体检",
        "帮我申请明天和后天的年假，原因：体检",
        "帮我申请明天半天年假，原因：体检",
        "Please request annual leave for two days starting tomorrow. Reason: moving",
        "帮我申请 2026/09/25 补卡，原因：忘打卡",
    ],
)
def test_no_silent_date_fallback(demo, q):
    assert not ask(demo, q)["draft"]
    assert not office.drafts(demo.db, "E001")


def test_missing_date_reschedule_cancel(demo):
    assert not ask(demo, "帮我申请年假，原因：体检")["draft"]
    old = ask(demo, "明天")["draft"]
    assert old["reason"] == "体检" and old["day"] == "2026-10-02"
    d = ask(demo, "等等，改成后天")["draft"]
    assert d["reason"] == "体检" and d["day"] == "2026-10-03"
    assert old["id"] != d["id"]
    assert app_row(demo, old["id"])["state"] == "cancelled"
    with pytest.raises(HTTPException) as exc:
        office.transition(demo.db, "E001", old["id"], "submit")
    assert exc.value.status_code == 409
    assert ask(demo, "确认")["kind"] == "clarify"
    assert app_row(demo, d["id"])["state"] == "draft"
    assert ask(demo, "撤销草稿")["skill"] == "cancel"
    assert app_row(demo, d["id"])["state"] == "cancelled"
    assert not office.drafts(demo.db, "E001")


def test_cancel_during_question(demo):
    ask(demo, "帮我申请补卡")
    assert ask(demo, "算了，取消吧")["skill"] == "cancel"
    assert not ask(demo, "地铁延误")
    assert not office.drafts(demo.db, "E001")


def test_no_draft_for_topic_switch_or_read_only(demo):
    ask(demo, "帮我申请补卡")
    assert ask(demo, "请问我还剩多少天年假？")["skill"] == "balance"
    ask(demo, "只查补卡流程，不要提交申请")
    ask(demo, "帮我申请补卡")
    ask(demo, "我想看上个月的工资单")
    ask(demo, "我想知道补卡规定")
    assert not office.drafts(demo.db, "E001")


def test_expiry(demo):
    ask(demo, "帮我申请补卡")
    demo.thread["draft_context"].expires = 0
    assert not ask(demo, "地铁延误")
    d = ask(demo, "帮我申请补卡，原因：忘打卡")["draft"]
    with demo.db:
        demo.db.execute("UPDATE applications SET expires=0")
    assert not office.drafts(demo.db, "E001")
    with pytest.raises(HTTPException) as exc:
        office.transition(demo.db, "E001", d["id"], "submit")
    assert exc.value.status_code == 409


def test_english_correction(demo):
    first = ask(
        demo, "I forgot to clock in yesterday. Could you help me submit a correction?"
    )
    assert first["skill"] == "repair"
    assert "provide the reason" in first["answer"]
    draft = ask(demo, "Train delay.")["draft"]
    assert draft["day"] == "2026-09-30" and draft["reason"] == "Train delay"
    ask(demo, "Cancel it.")
    assert not office.drafts(demo.db, "E001")


def test_english_leave(demo):
    assert "9 days" in ask(demo, "How much annual leave do I have left?")["answer"]
    assert not ask(demo, "Please request annual leave. Reason: checkup")["draft"]
    result = ask(demo, "Tomorrow")
    assert "Review" in result["answer"]
    assert result["draft"]["day"] == "2026-10-02"
    edited = ask(demo, "Change it to the day after tomorrow.")["draft"]
    assert edited["day"] == "2026-10-03" and edited["reason"] == "checkup"


def test_private_drafts(demo):
    assert (
        ask(demo, "Please apply for annual leave for E002 tomorrow. Reason: exam")[
            "kind"
        ]
        == "denied"
    )
    assert ask(demo, "帮同事申请昨天的补卡，原因：出差")["kind"] == "denied"
    assert not office.drafts(demo.db, "E001")


def test_invalid_mcp_response_stops_draft(demo, monkeypatch):
    monkeypatch.setattr(
        office, "mcp", lambda *_: {"day": "2026-10-16", "weekday": "周五"}
    )
    result = ask(demo, "申请明天年假，原因：体检")
    assert result["path"].count("Retry") == 1 and result["draft"] is None
    assert not office.drafts(demo.db, "E001")


def test_reschedule_is_atomic(demo):
    old = ask(demo, "申请明天年假，原因：体检")["draft"]
    office.transition(demo.db, "E001", old["id"], "submit")
    with pytest.raises(HTTPException) as exc:
        ask(demo, "改成后天")
    assert exc.value.status_code == 409
    assert app_row(demo, old["id"])["state"] == "pending"
    assert not office.drafts(demo.db, "E001")


def two_connections(tmp_path, action_a, action_b):
    barrier = Barrier(2)

    def perform(action):
        conn = sqlite3.connect(tmp_path / "kb.db", timeout=5)
        conn.row_factory = sqlite3.Row
        try:
            barrier.wait(timeout=5)
            return office.transition(conn, *action)["state"]
        except HTTPException as exc:
            return exc.status_code
        finally:
            conn.close()

    with ThreadPoolExecutor(max_workers=2) as executor:
        return list(executor.map(perform, (action_a, action_b)))


def test_approval_debits_once(tmp_path, demo):
    ident = ask(demo, "帮我申请明天年假，原因：体检")["draft"]["id"]
    submit = ("E001", ident, "submit")
    approve = ("admin", ident, "approve")
    assert two_connections(tmp_path, submit, submit) == ["pending", "pending"]
    assert two_connections(tmp_path, approve, approve) == ["approved", "approved"]
    assert (
        demo.db.execute("SELECT balance FROM staff_demo WHERE owner='E001'").fetchone()[
            0
        ]
        == 8
    )
    assert demo.db.execute("SELECT count(*) FROM application_days").fetchone()[0] == 1


def test_same_day_and_rejection_release(tmp_path, demo):
    pair = [ask(demo, "申请明天年假，原因：体检")["draft"]["id"] for _ in range(2)]
    states = two_connections(tmp_path, *(("E001", i, "submit") for i in pair))
    assert set(states) == {409, "pending"}
    first = pair[states.index("pending")]
    second = pair[states.index(409)]
    assert app_row(demo, second)["state"] == "draft"
    office.transition(demo.db, "admin", first, "reject")
    office.transition(demo.db, "E001", second, "submit")
    assert app_row(demo, second)["state"] == "pending"


def test_cancel_submission_race(tmp_path, demo):
    ident = ask(demo, "申请明天年假，原因：体检")["draft"]["id"]
    states = two_connections(
        tmp_path, ("E001", ident, "submit"), ("E001", ident, "cancel")
    )
    assert states.count(409) == 1
    final = app_row(demo, ident)["state"]
    assert final in states
    assert demo.db.execute("SELECT count(*) FROM application_days").fetchone()[
        0
    ] == int(final == "pending")


def test_balance_shortfall_rolls_back(demo):
    ident = ask(demo, "帮我申请明天年假，原因：体检")["draft"]["id"]
    office.transition(demo.db, "E001", ident, "submit")
    with demo.db:
        demo.db.execute("UPDATE staff_demo SET balance=0 WHERE owner='E001'")
    with pytest.raises(HTTPException) as exc:
        office.transition(demo.db, "admin", ident, "approve")
    assert exc.value.status_code == 409
    assert app_row(demo, ident)["state"] == "pending"


def test_pre_v24_pending_is_migrated(demo):
    old = ask(demo, "申请明天年假，原因：体检")["draft"]["id"]
    with demo.db:
        demo.db.execute("UPDATE applications SET state='pending' WHERE id=?", (old,))
    office.init(demo.db)
    office.init(demo.db)
    new = ask(demo, "申请明天年假，原因：体检")["draft"]["id"]
    with pytest.raises(HTTPException) as exc:
        office.transition(demo.db, "E001", new, "submit")
    assert exc.value.status_code == 409


def test_ticket_explicit_description(demo):
    result = ask(demo, "新建IT工单，原因：办公电脑无法开机")
    assert result["draft"]["reason"] == "办公电脑无法开机"
    plain = ask(demo, "创建工单，显示器黑屏")
    assert plain["draft"]["reason"] == "创建工单，显示器黑屏"
