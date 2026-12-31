import asyncio
import json
import os
import sys
from pathlib import Path

import httpx
from backend.settings import desktop, preview


async def mcp_call(name=None, args=None):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    params = StdioServerParameters(
        command=sys.executable,
        args=["-s", "-B", "-X", "utf8", str(Path(__file__).with_name("office_mcp.py"))],
        env={},
    )
    async with (
        asyncio.timeout(15),
        stdio_client(params) as (r, w),
        ClientSession(r, w) as session,
    ):
        await session.initialize()
        tools = {
            t.name: t
            for t in (await session.list_tools()).tools
            if t.name in ("calendar", "summarize")
        }
        if not name:
            return [
                {"name": t.name, "description": t.description, "schema": t.inputSchema}
                for t in tools.values()
            ]
        if name not in tools:
            raise ValueError("未知工具")
        out = await session.call_tool(name, args)
        if out.isError:
            raise ValueError("调用失败")
        return out.structuredContent or json.loads(out.content[0].text)


def mcp(name=None, args=None):
    return asyncio.run(mcp_call(name, args))


providers = {
    "openai": (
        "https://api.openai.com/v1/chat/completions",
        "OPENAI_API_KEY",
        "OPENAI_MODEL",
    ),
    "deepseek": (
        "https://api.deepseek.com/chat/completions",
        "DEEPSEEK_API_KEY",
        "DEEPSEEK_MODEL",
    ),
}


def config():
    p = Path("data/private/providers.json")
    return json.loads(p.read_text()) if p.is_file() else {}


def available():
    if desktop() or preview():
        return []
    values = {**config(), **os.environ}
    return [
        k
        for k, (_, key, model) in providers.items()
        if values.get(key) and values.get(model)
    ]


def cloud(name, q, state):
    if desktop() or preview():
        raise ValueError("离线环境已禁用云端调用")
    url, key, model = providers[name]
    values = {**config(), **os.environ}
    # Explicit public writing only. Never attach history, credentials, retrieved text or tools.
    cap = len(q.encode()) + 128 + 512
    if state["used"] + cap > state["limit"] or state["calls"] >= 16:
        raise ValueError
    state["calls"] += 1
    state["used"] += cap
    r = httpx.post(
        url,
        headers={"Authorization": "Bearer " + values[key]},
        json={
            "model": values[model],
            "messages": [{"role": "user", "content": q}],
            ("max_completion_tokens" if name == "openai" else "max_tokens"): 512,
        },
        timeout=20,
        trust_env=False,
    )
    r.raise_for_status()
    a = r.json()
    state["used"] += int(a["usage"]["total_tokens"]) - cap
    return a["choices"][0]["message"]["content"]
