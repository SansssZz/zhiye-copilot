import asyncio
import json
import sys
from pathlib import Path


async def mcp_call(name=None, args=None):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    params = StdioServerParameters(
        command=sys.executable,
        args=[str(Path(__file__).with_name("office_mcp.py"))],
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
