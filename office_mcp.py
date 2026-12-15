"""Stateless local MCP tools. Never receive employee identifiers or credentials."""

from datetime import date

from mcp.server.fastmcp import FastMCP

server = FastMCP("office")


@server.tool()
def calendar(day: str) -> dict:
    """Check ISO calendar day and return the weekday."""
    d = date.fromisoformat(day)
    return {"day": day, "weekday": "周" + "一二三四五六日"[d.weekday()]}


@server.tool()
def summarize(total: int, missing: int) -> dict:
    """Calculate the insufficient-evidence rate from aggregate counts."""
    return {"rate": f"{missing / total:.1%}" if total else "无样本"}


if __name__ == "__main__":
    server.run(transport="stdio")
