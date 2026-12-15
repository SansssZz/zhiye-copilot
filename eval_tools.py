import json
from pathlib import Path

from agents import supervisor
from local_model import generate


def stub(q):
    return {"input": q}


if __name__ == "__main__":
    graph = supervisor(generate, stub, stub, stub)
    rows = []
    for q, expected in [
        ("查询工单 IT-101？各模式请求量？", ["ticket", "analytics"]),
        ("新员工怎么申请仓库权限？", ["manual"]),
        ("按模式统计缓存命中率", ["analytics"]),
        ("查询工单 IT-102", ["ticket"]),
        ("谁审核生产发布？哪份文档被引用最多？", ["manual", "analytics"]),
    ]:
        r = graph.invoke({"question": q})
        labels = [t["name"] for t in r["results"]]
        rows.append(
            {
                "q": q,
                "expected": expected,
                "actual": labels,
                "method": r["strategy"],
                "passed": expected == labels,
            }
        )
        print(rows[-1], flush=True)
    Path("versions/agent-eval.json").write_text(
        json.dumps(rows, ensure_ascii=False, indent=2)
    )
