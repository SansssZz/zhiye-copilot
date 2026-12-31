"""Contract tests with real temporary SQLite state and a stub calendar."""

import pytest

from backend.business import office
from tests.test_office_v24 import app_row, ask

pytest_plugins = ["tests.test_office_v24"]


@pytest.mark.parametrize(
    "first,second,reason",
    [
        ("明天我想请假，因为搬家", "年假", "搬家"),
        ("I need time off tomorrow. Reason: moving", "Annual leave", "moving"),
        ("帮我申请明天休假，原因：家访", "就用年假吧", "家访"),
    ],
)
def test_type(demo, first, second, reason):
    assert (ask(demo, first) or {}).get("kind") == "clarify"
    assert not office.drafts(demo.db, "E001")
    d = ask(demo, second)["draft"]
    assert d["day"] == "2026-10-02" and d["reason"] == reason


def test_partial(demo):
    ask(demo, "我要请假")
    ask(demo, "后天")
    ask(demo, "原因：考试")
    assert not office.drafts(demo.db, "E001")
    d = ask(demo, "年假")["draft"]
    assert d["reason"] == "考试" and d["day"] == "2026-10-03"


@pytest.mark.parametrize(
    "reply", ["改到昨天", "其实是前天的", "It was yesterday.", "日期换成昨天"]
)
def test_edit(demo, reply):
    d = ask(demo, "帮我补卡，原因：会议")["draft"]
    new = ask(demo, reply)["draft"]
    assert new["day"] == ("2026-09-29" if "前天" in reply else "2026-09-30")
    assert new["reason"] == "会议"
    assert app_row(demo, d["id"])["state"] == "cancelled"


@pytest.mark.parametrize(
    "reply",
    [
        "撤回这次办理",
        "放弃这张草稿吧",
        "Discard this application.",
        "Please cancel the current draft.",
    ],
)
def test_cancel(demo, reply):
    d = ask(demo, "创建工单，原因：电源")["draft"]
    ask(demo, reply)
    assert app_row(demo, d["id"])["state"] == "cancelled"


@pytest.mark.parametrize(
    "text",
    [
        "我要查年假申请的审批状态",
        "请帮我发邮件通知经理申请年假，原因：体检",
        "How can I apply for annual leave?",
        "申请明天休假，原因：搬家",
        "帮我查询昨天的补卡申请进度",
        "申请病假，原因：发烧",
        "Please email HR to request annual leave tomorrow. Reason: trip",
        "不用帮我提交补卡",
    ],
)
def test_no_write(demo, text):
    out = ask(demo, text) or {}
    assert not office.drafts(demo.db, "E001")
    assert out.get("skill") not in ("leave", "ticket", "repair", "notify")


@pytest.mark.parametrize(
    "text,needle",
    [
        ("我的合同何时结束", "合同"),
        ("最近发布了什么公告", "公告"),
        ("加班工资怎么算", "加班"),
        ("How can I contact a coworker?", "directory"),
        ("去年的打卡记录", "今天"),
        ("替我缴纳网费", "支付"),
    ],
)
def test_boundary(demo, text, needle):
    out = ask(demo, text) or {}
    assert needle in out.get("answer", "")
    assert not office.drafts(demo.db, "E001")


def test_switch(demo):
    ask(demo, "帮我申请补卡")
    ask(demo, "我的申请批了没")
    assert not office.drafts(demo.db, "E001")


def test_ambiguous_cancel(demo):
    d = ask(demo, "帮我补卡，原因：排队")["draft"]
    ask(demo, "取消年假申请")
    assert app_row(demo, d["id"])["state"] == "draft"


def test_negation(demo):
    d = ask(demo, "帮我补卡，原因：排队")["draft"]
    ask(demo, "不要取消")
    assert app_row(demo, d["id"])["state"] == "draft"
    ask(demo, "取消")
    assert app_row(demo, d["id"])["state"] == "cancelled"


def test_slots_with_type(demo):
    ask(demo, "明天我想请假")
    result = ask(demo, "年假，原因：搬家")
    assert (
        result["draft"]["day"] == "2026-10-02" and result["draft"]["reason"] == "搬家"
    )


def test_old_target(demo):
    d = ask(demo, "提交工单，原因：设备不能启动")["draft"]
    ask(demo, "取消上一张草稿")
    assert app_row(demo, d["id"])["state"] == "draft"


def test_failed_change_keeps_original(demo):
    d = ask(demo, "帮我申请年假，明天，原因：搬家")["draft"]
    assert not ask(demo, "改到昨天").get("draft")
    assert app_row(demo, d["id"])["state"] == "draft"
    ask(demo, "取消")
    assert app_row(demo, d["id"])["state"] == "cancelled"


@pytest.mark.parametrize(
    "query",
    [
        "年假还有多少天",
        "病假",
        "年假怎么申请",
        "怎么申请年假？",
        "不要年假",
        "有人可以给我解释这个流程吗？",
    ],
)
def test_type_is_not_consent(demo, query):
    ask(demo, "帮我请假明天，原因：搬家")
    ask(demo, query)
    assert not office.drafts(demo.db, "E001")


@pytest.mark.parametrize(
    "query",
    [
        "请勿创建工单",
        "能不能解释补卡申请的含义",
        "假如我要申请年假",
        "Remind me to submit a ticket",
        "Send a message to IT to open a ticket",
    ],
)
def test_indirect(demo, query):
    ask(demo, query + "，原因：出差")
    assert not office.drafts(demo.db, "E001")


@pytest.mark.parametrize(
    "query",
    [
        "请评审一下申请年假这个功能，原因：明天发布",
        "能不能讨论一下补卡申请的设计，原因：测试",
        "I'd like a translation of ‘open a ticket’. Reason: training",
        "Please explain how to file a correction. Reason: testing",
        "麻烦看下，只查申请进度，不提交补卡",
    ],
)
def test_meta_request(demo, query):
    result = ask(demo, query) or {}
    assert result.get("skill") not in {"leave", "ticket", "repair", "notify"}
    assert not office.drafts(demo.db, "E001")
