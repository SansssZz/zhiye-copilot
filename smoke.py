import asyncio
import secrets
import subprocess
import sys
import tempfile
import time

import httpx
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from stack import managed, services


async def exercise_mcp(key, port):
    config = StdioServerParameters(
        command=sys.executable,
        args=["zhiye_mcp.py"],
        env={"KB_PORT": port, "ZHIYE_TOKEN": key},
    )
    async with (
        stdio_client(config) as (reader, writer),
        ClientSession(reader, writer) as session,
    ):
        await session.initialize()
        tools = await session.list_tools()
        assert len(tools.tools) == 2
        answer = await session.call_tool("knowledge", {"question": "查询工单 IT-101"})
        assert "等待" in answer.content[0].text
        print("MCP PASS")


def verify(env):
    a, b = secrets.token_hex(), secrets.token_hex()
    port = "18768"
    api = httpx.Client(
        base_url="http://127.0.0.1:" + port, timeout=150, trust_env=False
    )

    def headers(key):
        return {"Authorization": "Bearer " + key}

    env.update(KB_PORT=port, ADMIN_TOKEN=a, MEMBER_TOKEN=b)
    with managed([sys.executable, "app.py"], env, stdout=subprocess.DEVNULL) as p:
        for _ in range(120):
            if p.poll() != None:
                raise RuntimeError("server")
            try:
                if api.get("/").status_code == 200:
                    break
            except httpx.ConnectError:
                time.sleep(1)
        access = api.post("/session", headers=headers(b)).json()["access"]
        api.headers.update(headers(access))
        assert api.get("/versions").status_code == 403
        assert api.get("/overview", headers=headers("bad")).status_code == 401
        assert api.post("/ask", json={"q": "IT-101"}).json()["status"] == "ok"
        for i in range(2):
            result = (
                api.post("/data/query", json={"q": "按模式统计请求量"})
                .raise_for_status()
                .json()
            )
            assert result["rows"][0]["amount"] == 1
            if i:
                assert result["planner"] == -1
        print("JWT REDIS PASS", flush=True)
        for kind in (
            ["snapshot", "warehouse"] if "warehouse" in sys.argv else ["snapshot"]
        ):
            job = api.post("/jobs/" + kind).raise_for_status().json()["id"]
            assert api.get("/jobs/" + job, headers=headers(a)).status_code == 404
            for _ in range(120):
                res = api.get("/jobs/" + job).raise_for_status().json()
                if res["state"] == "SUCCESS":
                    break
                if res["state"] == "FAILURE":
                    raise RuntimeError("worker failed")
                time.sleep(1)
            print(res, flush=True)
            assert res["result"]["count"] == 1
        tool = (
            api.post("/assistant", json={"q": "查询工单 IT-101？各模式请求量？"})
            .raise_for_status()
            .json()
        )
        print(
            "TOOL", tool["strategy"], [x["name"] for x in tool["results"]], flush=True
        )
        assert [x["name"] for x in tool["results"]] == ["ticket", "analytics"]
        asyncio.run(exercise_mcp(access, port))


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(dir="data") as folder, services(folder) as env:
        if "web" in sys.argv:
            subprocess.run(["node", "browser-test.cjs"], env=env, check=True)
        else:
            verify(env)
