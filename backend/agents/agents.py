"""Constrained model tool calls with explicit control of identity and maximum steps."""

import re
from collections import OrderedDict
from typing import Literal, TypedDict

from langchain.tools import tool
from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, ConfigDict, Field, ValidationError


class Call(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Literal["analytics", "manual", "ticket"]
    question: str = Field(min_length=1, max_length=240)


class Plan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    calls: list[Call] = Field(min_length=1, max_length=3)


class Job(TypedDict, total=False):
    question: str
    previous: str
    plan: list
    results: list
    strategy: str
    path: list
    candidate: dict
    attempt: int
    gate: bool
    approved: bool
    answer: str
    pending: bool


def supervisor(llm, analytics, manual, ticket):
    @tool
    def query_metrics(question: str) -> dict:
        """查询问答业务指标，不查询文档正文。"""
        return analytics(question)

    @tool
    def read_manual(question: str) -> dict:
        """从有权限的制度文档中查证事实。"""
        return manual(question)

    @tool
    def check_ticket(question: str) -> dict:
        """按工单号查询当前身份的工单。"""
        return ticket(question)

    tools = {"analytics": query_metrics, "manual": read_manual, "ticket": check_ticket}

    def decide(s):
        parts = [
            part.strip() for part in re.split("[？?；;]", s["question"]) if part.strip()
        ]
        if not 1 <= len(parts) <= 3:
            raise ValueError("一次支持一至三个问题")
        prompt = (
            """只输出 JSON 工具调用。按顺序逐项复制问题，每项只允许一个工具。禁止新增问题。
analytics 用于查询知识库运行指标或排名。ticket 用于查询 IT 工单状态。manual 用于查阅制度或文档。
格式 {"calls":[{"name":"工具名","question":"原问题"}]}。
上一问仅用于理解代词："""
            + s.get("previous", "")
            + "\n本次问题列表："
            + str(parts)
        )
        try:
            if llm is None:
                raise ValueError("offline")
            text = llm(prompt, 180).strip()
            calls = Plan.model_validate_json(
                text.removeprefix("```json")
                .removeprefix("```")
                .removesuffix("```")
                .strip()
            ).calls
            if len(calls) != len(parts):
                raise ValueError
            source = "Qwen"
        except (ValidationError, ValueError):
            calls = [Call(name="manual", question=p) for p in parts]
            source = "规则回退"
        for c, part in zip(calls, parts, strict=True):
            # Classifier controls tool choice, never ID or arguments.
            c.question = part
            ticket_id = re.search(r"IT-\d+", part, re.IGNORECASE)
            metric = re.search(
                r"请求量|响应耗时|平均耗时|平均延迟|缓存命中|好评率|满意度|引用量|引用最多|被引用|拒答率|拒答数|token|调用量|统计.*量",
                part,
                re.IGNORECASE,
            )
            if ticket_id or ("工单" in part and not metric):
                required = "ticket"
            elif metric:
                required = "analytics"
            elif c.name == "ticket" and re.search("进度|状态|它", part):
                old = re.search(r"IT-\d+", s.get("previous", ""), re.IGNORECASE)
                if old:
                    c.question = old[0] + " " + part
                required = "ticket"
            elif c.name == "ticket":
                required = "manual"
            else:
                required = c.name
            if c.name != required and source == "Qwen":
                source = "Qwen + 路由校正"
            c.name = required
        return {
            "plan": [c.model_dump() for c in calls],
            "strategy": source,
            "results": [],
        }

    def route(s):
        return {"path": ["Supervisor"], "attempt": 0, "pending": False}

    def plan(s):
        data = {} if s.get("approved") else decide(s)
        return {**data, "path": s["path"] + ["Planner"]}

    def choose(s):
        if s.get("gate") and len(s["plan"]) == 3 and not s.get("approved"):
            return "Approval"
        return {"analytics": "SQL", "manual": "Knowledge", "ticket": "Tool"}[
            s["plan"][len(s["results"])]["name"]
        ]

    def invoke(s):
        c = s["plan"][len(s["results"])]
        try:
            output = tools[c["name"]].invoke({"question": c["question"]})
        except (TimeoutError, ConnectionError):
            output = {"error": "工具暂不可用", "transient": True}
        except ValueError:
            output = {"error": "无法识别参数，请改写问题"}
        return {"candidate": output, "path": s["path"] + [choose(s)]}

    def analyse(s):
        from backend.tools.report import describe

        data = dict(s["candidate"])
        if "rows" in data:
            data["summary"] = describe(data)
        return {"candidate": data, "path": s["path"] + ["Analysis"]}

    def verify(s):
        c = s["plan"][len(s["results"])]
        out = s["candidate"]
        path = s["path"] + ["Verifier"]
        if out.get("transient") and s["attempt"] == 0:
            return {"attempt": 1, "path": path + ["Retry"]}
        if "sources" in out and not out["sources"]:
            if s["attempt"] < 2:
                return {"attempt": 2, "path": path + ["Replan"]}
            out = {"error": "缺少可核验依据，请补充文档"}
        # A ticket observation can unlock an evidence lookup, never a write.
        if (
            c["name"] == "ticket"
            and out.get("status") == "ok"
            and "等待仓库负责人审批" in out.get("answer", "")
            and re.search("下一步|怎么办|该找谁", c["question"])
            and len(s["plan"]) == 1
        ):
            return {
                "plan": [
                    c,
                    {
                        "name": "manual",
                        "question": "仓库访问由谁审批，需要哪些申请材料？",
                    },
                ],
                "path": path + ["FollowUp"],
                "results": [dict(**c, output=out)],
                "attempt": 0,
            }
        if "rows" in out and not out.get("sql"):
            out = {"error": "缺少 SQL 来源"}
        return {
            "results": s["results"] + [dict(**c, output=out)],
            "path": path,
            "attempt": 0,
        }

    def replan(s):
        from backend.rag.retrieval import rewrite

        calls = [dict(c) for c in s["plan"]]
        c = calls[len(s["results"])]
        original = c["question"]
        expanded = rewrite(original)
        if expanded == original and llm is not None:
            hint = llm(
                "检索证据不足，只提取原问题中的二到四个检索关键词，用空格分开。问题："
                + original,
                32,
            )
            words = [w for w in hint.split() if w in original and len(w) > 1]
            expanded = " ".join(words) if words else original
        c["question"] = expanded[:300]
        return {"plan": calls}

    def after(s):
        if s["attempt"] == 2:
            return "Replan"
        if len(s["results"]) == len(s["plan"]):
            return "Finish"
        return choose(s)

    def finish(s):
        return {
            "answer": "\n".join(
                str(
                    r["output"].get("error")
                    or r["output"].get("answer")
                    or r["output"].get("summary", "")
                )
                for r in s["results"]
            ),
            "path": s["path"] + ["Finish"],
        }

    g = StateGraph(Job)
    for name, fn in [
        ("Supervisor", route),
        ("Planner", plan),
        ("Knowledge", invoke),
        ("SQL", invoke),
        ("Tool", invoke),
        ("Analysis", analyse),
        ("Verifier", verify),
        ("Replan", replan),
        ("Finish", finish),
        ("Approval", lambda s: {"pending": True, "path": s["path"] + ["Approval"]}),
    ]:
        g.add_node(name, fn)
    for a, b in [
        (START, "Supervisor"),
        ("Supervisor", "Planner"),
        ("SQL", "Analysis"),
        ("Analysis", "Verifier"),
        ("Knowledge", "Verifier"),
        ("Tool", "Verifier"),
        ("Approval", END),
        ("Finish", END),
    ]:
        g.add_edge(a, b)
    g.add_conditional_edges("Planner", choose)
    g.add_conditional_edges("Replan", choose)
    g.add_conditional_edges("Verifier", after)
    return g.compile()


pending = OrderedDict()
memory = OrderedDict()
