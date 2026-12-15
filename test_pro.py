from agents import supervisor


def test_gate_and_retry():
    seen = []

    def call(q):
        seen.append(q)
        if len(seen) == 1:
            raise TimeoutError
        return {"answer": q}

    graph = supervisor(lambda *_: "bad", call, call, call)
    state = graph.invoke({"question": "IT-101？请求量？仓库访问", "gate": True})
    assert state["pending"] and not seen
    out = graph.invoke(dict(state, approved=True))
    assert len(seen) == 4 and "Retry" in out["path"] and "Analysis" in out["path"]
    assert len(out["results"]) == 3


def test_no_evidence():
    def call(q):
        return {"sources": [], "answer": "not verified"}

    out = supervisor(lambda *_: "bad", call, call, call).invoke({"question": "上线"})
    assert "Replan" in out["path"] and "缺少" in out["answer"]
    assert "生产发布" in out["plan"][0]["question"]
