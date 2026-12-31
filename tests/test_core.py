from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import pytest
from fastapi.testclient import TestClient
from app import create_app
from kb import Store
from kb_rank import fuse
from serving import answer
from office import route
from tools_mcp import mcp


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(tmp_path)) as c:
        c.app.state.office.calendar = lambda _, data: dict(**data, weekday="模拟工作日")
        yield c


def send(client, q, confirm=""):
    response = client.post("/api/chat", json={"text": q, "confirm": confirm})
    assert response.status_code == 200
    return response.json()


def test_grounded_preview(client):
    got = send(client, "仓库访问由谁审批？")
    assert "仓库负责人" in got["text"] and "仓库访问.md · v1" in got["sources"]


def test_real_mcp():
    assert mcp("calendar", dict(day="2026-12-30"))["weekday"] == "周三"


def test_explicit_confirm(client):
    assert "假别" in send(client, "帮我申请明天请假")["text"]
    assert "原因" in send(client, "年假")["text"]
    draft = send(client, "家庭事务")
    assert "尚无" in send(client, "我的申请")["text"]
    assert send(client, "确认提交", draft["confirm"])["route"] == "submit"
    assert send(client, "确认提交", draft["confirm"])["status"] == "stale"
    assert send(client, "我的申请")["text"].count("待审批") == 1


def test_duplicate(client):
    db = client.app.state.office
    first = db.run("A", "帮我申请昨天补卡，原因地铁晚点")
    with ThreadPoolExecutor(4) as pool:
        responses = list(
            pool.map(lambda _: db.run("A", "确认", first["confirm"]), range(4))
        )
    assert sum("已提交模拟" in x["text"] for x in responses) == 1
    again = db.run("A", "帮我申请昨天补卡，原因地铁晚点")
    assert "已有" in db.run("A", "确认", again["confirm"])["text"]


def test_replacement(client):
    draft = send(client, "帮我申请昨天补卡，原因地铁晚点")
    edited = send(client, "改成前天")
    assert "地铁晚点" in edited["text"]
    assert send(client, "确认", draft["confirm"])["status"] == "stale"
    send(client, "取消")
    assert send(client, "确认", edited["confirm"])["status"] == "stale"


def test_user_scope(client):
    draft = send(client, "申请昨天补卡，原因地铁晚点")
    client.cookies.clear()
    assert send(client, "确认", draft["confirm"])["status"] == "stale"
    assert "晚点" not in send(client, "我的申请")["text"]


def test_tool_failure(client):
    def fail(*args):
        raise TimeoutError

    client.app.state.office.calendar = fail
    assert send(client, "申请明天年假，原因家庭事务")["status"] == "blocked"
    assert "尚无" in send(client, "我的申请")["text"]


@pytest.mark.parametrize(
    "q", ["如何申请补卡？", "不想请假", "翻译申请年假", "补卡规定", "谁审批年假"]
)
def test_policy_not_write(q):
    assert route({"q": q}) == "knowledge"


def test_expiry(client):
    d = send(client, "申请昨天补卡，原因设备故障")
    db = client.app.state.office.db
    with db:
        db.execute("UPDATE drafts SET expires=0")
    assert send(client, "确认", d["confirm"])["status"] == "stale"


def test_invalid_date(client):
    assert "不能" in send(client, "申请明天补卡，原因外出")["text"]


def test_origin(client):
    assert (
        client.post(
            "/api/chat",
            json={"text": "我的申请"},
            headers={"Origin": "https://example.org"},
        ).status_code
        == 403
    )


def test_multi_and_conflict(tmp_path):
    with closing(Store(tmp_path)) as db:
        db.put("培训费.md", "培训费单价为80元。".encode())
        db.put("培训费附录.md", "培训费单价为50元。".encode())
        db.put("门卡.md", "门卡由前台回收。".encode())
        out = answer(db, "培训费单价多少钱？门卡谁回收？")
        assert out["status"] == "partial" and out["parts"][0]["reason"] == "conflict"


def test_parent_and_acl(tmp_path):
    with closing(Store(tmp_path)) as db:
        text = "".join(f"办理流程的第{i}个步骤。" for i in range(80))
        assert db.put("A.md", text.encode()) == db.put("A.md", text.encode()) == 1
        old = db.visible("member")
        assert len(old) > 2 and db.parent_context(old[:1], "member")[0]["text"] == text
        db.put("A.md", b"new", "admin")
        assert db.parent_context(old, "member") == [] and not db.search("new", "member")


@pytest.mark.parametrize(
    "reply", ['{"ids":[0]}', '{"ids":[1,1]}', '{"ids":[1],"extra":"abc"}', "not json"]
)
def test_bad_generation(tmp_path, reply):
    with closing(Store(tmp_path)) as db:
        db.put("设备.md", "设备由前台回收。".encode())
        assert answer(db, "设备谁回收", lambda *_: reply)["status"] == "insufficient"


def test_revoked_during_generation(tmp_path):
    with closing(Store(tmp_path)) as db:
        db.put("设备.md", "设备由前台回收。".encode())

        def generate(*_):
            db.put("设备.md", b"private", "admin")
            return '{"ids":[1]}'

        assert answer(db, "设备谁回收", generate)["parts"][0]["reason"] == "changed"


def test_fusion():
    assert fuse(["a", "b"], ["b", "c"])[0] == "b"
