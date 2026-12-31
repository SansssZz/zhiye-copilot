from backend.tools.report import describe


def test_report():
    assert "暂无" in describe({"rows": []})
    d = {
        "label": "请求量",
        "unit": "次",
        "plan": {"group": "mode", "metric": "requests"},
        "rows": [{"category": "dual", "amount": 4}, {"category": "rag", "amount": 2}],
    }
    assert "双角色核验 4 次" in describe(d) and "直接问答 2 次" in describe(d)


def test_supervisor():
    from backend.agents.agents import supervisor

    tools = lambda q: {"answer": q}
    model = lambda *_: (
        '{"calls":[{"name":"manual","question":"审批"},{"name":"analytics","question":"请求量"}]}'
    )
    r = supervisor(model, tools, tools, tools).invoke({"question": "审批？请求量"})
    assert [x["name"] for x in r["results"]] == ["manual", "analytics"]
    r = supervisor(lambda *_: "bad", tools, tools, tools).invoke(
        {"question": "工单 IT-101"}
    )
    assert r["strategy"] == "规则回退" and r["results"][0]["name"] == "ticket"


def test_preserve_tool_arguments():
    from backend.agents.agents import supervisor

    def fn(question):
        return {"seen": question}

    graph = supervisor(
        lambda *_: '{"calls":[{"name":"manual","question":"工单 IT-102"}]}', fn, fn, fn
    )
    item = graph.invoke({"question": "工单 IT-101"})["results"][0]
    assert item["name"] == "ticket" and item["output"]["seen"] == "工单 IT-101"


def test_tool_count_guard():
    from backend.agents.agents import supervisor

    def fn(question):
        return {"seen": question}

    graph = supervisor(
        lambda *_: (
            '{"calls":[{"name":"manual","question":"问题"},{"name":"analytics","question":"请求量"}]}'
        ),
        fn,
        fn,
        fn,
    )
    assert len(graph.invoke({"question": "请假流程"})["results"]) == 1
