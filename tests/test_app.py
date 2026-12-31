import pytest
from fastapi.testclient import TestClient

from backend.api import app as service
from backend.api.app import app, keys
from backend.rag.kb import parse

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    with pytest.MonkeyPatch.context() as env:
        root = str(tmp_path_factory.mktemp("test"))
        env.setenv("KB_PATH", root)
        env.setenv("KB_ACCOUNTS", root)
        for key in ("KB_MYSQL_ROOT", "KB_WARMUP", "KB_M3"):
            env.delenv(key, raising=False)
        with TestClient(app) as c:
            yield c


def headers(user="member"):
    return {"Authorization": "Bearer " + keys[user]}


def test_access(client):
    assert client.get("/documents").status_code == 401
    assert len(client.get("/documents", headers=headers()).json()) == 30
    assert (
        "雪松"
        not in client.post(
            "/search", headers=headers(), json={"q": "内部演练代号"}
        ).text
    )
    assert (
        "雪松"
        in client.post(
            "/search", headers=headers("admin"), json={"q": "内部演练代号"}
        ).text
    )
    assert client.delete("/documents/内部演练.md", headers=headers()).status_code == 403


def test_update(client):
    def put(text):
        return client.post(
            "/documents",
            headers=headers("admin"),
            files={"file": ("a.md", text.encode())},
        )

    assert put("第一版").json()["version"] == put("第一版").json()["version"] == 1
    assert put("").status_code == 422
    assert put("第二版").json()["version"] == 2
    assert "第一版" not in str(service.store.visible("member"))
    client.delete("/documents/a.md", headers=headers("admin"))
    assert "第二版" not in str(service.store.visible("member"))


def test_chunks():
    body = "## 标题\n" + "测试" * 420 + "\n## 标题\n第二段"
    chunks = list(parse("x.md", body.encode()))
    assert len(chunks) == 4
    assert all(body[c["start"] : c["end"]] == c["text"] for c in chunks)


def test_files():
    import io

    import docx
    import pymupdf

    doc = docx.Document()
    doc.add_paragraph("文件内容")
    buf = io.BytesIO()
    doc.save(buf)
    assert next(parse("a.docx", buf.getvalue()))["text"] == "文件内容"
    with pymupdf.open() as pdf:
        pdf.new_page().insert_text((20, 50), "policy")
        assert next(parse("a.pdf", pdf.tobytes()))["text"] == "policy"


@pytest.mark.parametrize(
    "user,q,status",
    [
        ("member", "工单", "clarify"),
        ("admin", "IT-102", "ok"),
        ("member", "IT-102", "denied"),
        ("member", "IT-101", "ok"),
        ("admin", "IT-101", "denied"),
        ("member", "IT-999", "denied"),
    ],
)
def test_tool(client, user, q, status):
    assert (
        client.post("/ask", headers=headers(user), json={"q": q}).json()["status"]
        == status
    )


def test_followup(client):
    def ask(q, user="member"):
        return client.post(
            "/ask", headers=headers(user), json={"q": q, "mode": "extract"}
        ).json()

    a = ask("仓库访问")
    assert "仓库访问" in ask("那审批呢")["q"]
    assert "仓库访问" not in ask("那审批呢", "admin")["q"]
    url = "/feedback?helpful=true&trace_id=" + a["trace_id"]
    assert client.post(url, headers=headers("admin")).status_code == 404
    assert client.post(url, headers=headers()).status_code == 200


def test_retry(client):
    from backend.agents.workflow import ask, build

    out = ask(build(service.store, lambda p, n=80: "0"), "未知")
    assert out["status"] == "insufficient" and out["attempt"] == 2


def test_source_trace(client):
    h = headers("admin")
    a = client.post(
        "/ask", headers=h, json={"q": "内部演练代号", "mode": "extract"}
    ).json()
    path = "/sources/" + a["docs"][0]["id"]
    trace = "/traces/" + a["trace_id"]
    for url in (path, trace):
        assert client.get(url, headers=h).status_code == 200
        assert client.get(url, headers=headers()).status_code == 404
    assert "雪松" not in client.get(trace, headers=h).text
    client.delete("/documents/内部演练.md", headers=h)
    assert client.get(path, headers=h).status_code == 404


def test_reopen_and_failure(client, tmp_path, monkeypatch):
    from backend.rag.kb import Store

    st = Store(tmp_path, service.store.encode)
    st.put("x.txt", "原文".encode())
    with monkeypatch.context() as m:

        def fail(*args, **kwargs):
            raise RuntimeError("index unavailable")

        m.setattr(st.index, "upsert", fail)
        with pytest.raises(RuntimeError):
            st.put("x.txt", "新版".encode())
    st.close()
    st = Store(tmp_path, service.store.encode)
    try:
        assert st.search("原文", "member")[0]["text"] == "原文"
    finally:
        st.close()


@pytest.mark.parametrize(
    "first,second,user,status,contains",
    [
        ("工单", "IT-101", "member", "ok", "等待"),
        ("工单", "IT-102", "member", "denied", "未找到"),
        ("IT-101", "状态怎么样", "member", "ok", "IT-101"),
        ("IT-101", "那 IT-102 呢", "member", "denied", "未找到"),
        ("IT-102", "那 IT-101 呢", "admin", "denied", "未找到"),
        ("IT-999", "it-102", "admin", "ok", "已完成"),
        ("IT-102", "进度呢", "admin", "ok", "已完成"),
        ("IT-101", "工单号忘了", "member", "clarify", "编号"),
        ("仓库访问", "工单 IT-101", "member", "ok", "等待"),
        ("IT-101", "谁审核生产发布", "member", "preview", "值班负责人"),
    ],
)
def test_dialog(client, first, second, user, status, contains):
    for q in (first, second):
        result = client.post(
            "/ask",
            headers=headers(user),
            json={"q": q, "mode": "extract", "session": first + second},
        ).json()
    assert result["status"] == status and contains in result["answer"]


def test_numpy(client):
    import numpy as np

    from backend.rag.corpus import cases

    rows = service.store.visible("member")
    vectors = service.store.encode([r["section"] + " " + r["text"] for r in rows])
    for _, _, question, _ in cases:
        v = service.store.encode([question])[0]
        reference = [rows[i]["id"] for i in np.argsort(-(vectors @ v))[:5]]
        assert reference == [
            r["id"] for r in service.store.search(question, "member", "dense", vector=v)
        ]


def test_republish(client):
    h = headers("admin")
    assert client.get("/versions", headers=headers()).status_code == 403

    def publish(text, scope):
        return client.post(
            "/documents?scope=" + scope,
            files={"file": ("versions.txt", text.encode())},
            headers=h,
        ).json()["version"]

    assert publish("文档内容甲", "public") == 1
    assert publish("文档内容乙", "admin") == 2
    assert "versions.txt" not in client.get("/documents", headers=headers()).text
    url = "/restore?name=versions.txt&version=1"
    assert client.post(url, headers=headers()).status_code == 403
    assert client.post(url, headers=h).json()["version"] == 3
    assert any(
        d["name"] == "versions.txt" and d["version"] == 3
        for d in client.get("/documents", headers=headers()).json()
    )
    client.delete("/documents/versions.txt", headers=h)


def test_stream(client):
    import json

    data = client.post(
        "/ask/stream", headers=headers(), json={"q": "工单 IT-101？工单 IT-102？"}
    ).text
    events = [json.loads(line) for line in data.splitlines()]
    assert "progress" in events[0]
    assert [p["status"] for p in events[-1]["result"]["parts"]] == ["ok", "denied"]
    assert client.get("/overview", headers=headers()).json()["count"] >= 1


def test_cache_invalidation(client, monkeypatch):
    from backend.agents.serving import Engine
    from backend.agents.workflow import build

    e = Engine(service.store, build(service.store, lambda prompt: "原文"), [])
    monkeypatch.setattr(service, "engine", e)

    def answer(user):
        return client.post("/ask", headers=headers(user), json={"q": "仓库访问"}).json()

    first = answer("member")
    second = answer("member")
    assert not first["cached"] and second["cached"]
    assert second["trace_id"] != first["trace_id"] and second["usage"] == []
    assert not answer("admin")["cached"]
    client.post(
        "/documents",
        files={"file": ("fresh.md", "文档更新".encode())},
        headers=headers("admin"),
    )
    assert not answer("member")["cached"]
    client.delete("/documents/fresh.md", headers=headers("admin"))
    assert not answer("member")["cached"]


def test_trim():
    from backend.agents.serving import trim_sources

    result = {
        "answer": "仓库负责人审批",
        "status": "ok",
        "docs": [{"text": "由仓库负责人审批"}, {"text": "新人培训"}],
    }
    trim_sources(result)
    assert len(result["docs"]) == 1
    result["docs"].append({"text": "新人培训"})
    result["answer"] += "，新人培训"
    trim_sources(result)
    assert len(result["docs"]) == 2
    result["status"] = "insufficient"
    trim_sources(result)
    assert not result["docs"]


def test_task_limit(client):
    assert (
        client.post(
            "/ask", headers=headers(), json={"q": "甲？乙？丙？丁？戊？"}
        ).json()["status"]
        == "clarify"
    )
