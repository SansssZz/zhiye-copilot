"""Local stdio adapter. A fixed operator-supplied credential determines the role."""

import os

import httpx
from mcp.server.fastmcp import FastMCP

mcp = FastMCP("zhiye")


def post(path, body):
    r = httpx.post(
        "http://127.0.0.1:" + str(int(os.getenv("KB_PORT", "8768"))) + path,
        json=body,
        headers={"Authorization": "Bearer " + os.environ["ZHIYE_TOKEN"]},
        timeout=120,
        trust_env=False,
    )
    r.raise_for_status()
    return r.json()


@mcp.tool()
def knowledge(question: str) -> dict:
    """问有权限的研发知识库或查询本人模拟工单。"""
    r = post("/ask", {"q": question, "mode": "auto", "session": "mcp"})
    return {"answer": r["answer"], "sources": [x["name"] for x in r["docs"]]}


@mcp.tool()
def metrics(question: str) -> dict:
    """用自然语言查询当前角色的问答指标。"""
    return post("/data/query", {"q": question})


if __name__ == "__main__":
    mcp.run(transport="stdio")
