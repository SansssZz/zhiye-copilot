import pytest

from backend.agents.agents import supervisor
from backend.memory.dialogue import Chat, context, pack, remember, route
from backend.models.local_model import Exhausted, charge


@pytest.mark.parametrize(
    "q,expected",
    [
        ("我想看上个月的工资单", "unsupported"),
        ("帮我提交请假申请", "unsupported"),
        ("帮我分析一下", "clarify"),
        ("查一下工单", "clarify"),
        ("那进度呢", "tools"),
        ("查询 IT-102", "tools"),
        ("谁审批仓库访问？", "knowledge"),
        ("你能做什么？", "social"),
        ("你好", "social"),
        ("谢谢", "social"),
        ("讲个笑话", "talk"),
        ("各模式请求量", "tools"),
        ("上个月的请求量", "unsupported"),
        ("我想查工资条", "unsupported"),
    ],
)
def test_routing(q, expected):
    assert route(q, "smart", "IT-101", None)[0] == expected


def test_budget():
    b = {"limit": 40, "used": 0, "calls": 0}
    charge(b, 20, 10)
    with pytest.raises(Exhausted):
        charge(b, 20, 1)
    s = context(("member", "compact"))
    for i in range(30):
        remember(s, str(i), "a" * 99)
    assert len(s["recent"]) == 4 and len(s["summary"]) <= 128
    assert len(pack(s, len, 220)) <= 220 and "29" in pack(s, len, 220)


def test_memory(tmp_path, monkeypatch):
    from backend.api import app

    monkeypatch.setenv("KB_PATH", str(tmp_path))

    def run(q, role="member", session="one", device="a"):
        return app.chat(Chat(q=q, session=session, device=device * 32), role)["answer"]

    run("记住简洁回答")
    assert run("查看记忆", session="two") == "简洁回答"
    assert "简洁" not in run("查看记忆", "admin")
    assert "简洁" not in run("查看记忆", device="b")
    run("清除记忆")
    assert "简洁" not in run("查看记忆")


def test_observation():
    from backend.agents.workflow import ticket

    def lookup(q):
        status, text = ticket(q, "member")
        return {"status": status, "answer": text}

    g = supervisor(
        lambda *_: "bad",
        None,
        lambda q: {"sources": ["policy"], "answer": "审批"},
        lookup,
    )
    for id, n in [("IT-101", 2), ("IT-102", 1)]:
        result = g.invoke({"question": id + " 下一步怎么办"})
        assert len(result["results"]) == n


def test_timeout_bound():
    def down(_):
        raise TimeoutError

    g = supervisor(lambda *_: "bad", None, None, down)
    result = g.invoke({"question": "IT-101"})
    assert result["path"].count("Retry") == 1
    assert result["path"].count("Tool") == 2
    assert "暂不可用" in result["answer"]


def test_actual_accounting(monkeypatch):
    import torch

    from backend.models import local_model

    class Fake:
        device = "cpu"

        def apply_chat_template(self, *args, **kwargs):
            return "input"

        def __call__(self, *args, **kwargs):
            from transformers import BatchEncoding

            return BatchEncoding({"input_ids": torch.zeros(1, 8, dtype=torch.long)})

        def generate(self, **kwargs):
            return torch.zeros(1, 10, dtype=torch.long)

        def decode(self, *args, **kwargs):
            return "hi"

    monkeypatch.setattr(local_model, "load", lambda: (Fake(), Fake()))
    b = {"limit": 12, "used": 0, "calls": 0}
    t = local_model.budget.set(b)
    try:
        assert local_model.generate("input", 4) == "hi"
        assert b["used"] == 10
        with pytest.raises(Exhausted):
            local_model.generate("input", 4)
    finally:
        local_model.budget.reset(t)


def test_late_policy():
    from backend.memory.dialogue import attendance_gap

    q = "迟到了怎么办，会被扣工资吗"
    for question in (q, "帮我查一下迟到会不会扣工资", "上班晚到会罚款吗", "那会扣钱吗"):
        assert route(question, "smart", "IT-101", None)[0] == "knowledge"
    assert route("查询我的工资单", "smart", "", None)[0] == "unsupported"
    assert "向 HR 确认" in attendance_gap(q, [{"text": "请假须在考勤系统提交"}])
    assert not attendance_gap(q, [{"text": "迟到应向主管说明"}])
