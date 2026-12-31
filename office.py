"""One simulated employee per browser. State changes are explicit and transactional."""

import json
import re
import sqlite3
import threading
import time
import uuid
from datetime import date, timedelta
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from serving import answer
from tools_mcp import mcp


class Turn(TypedDict, total=False):
    user: str
    q: str
    confirm: str
    plan: str
    draft: dict
    reply: dict


def route(state):
    q = state["q"]
    if state.get("confirm"):
        return "submit"
    if q in ("取消", "取消草稿", "撤销草稿", "算了"):
        return "cancel"
    if q in ("我的申请", "申请记录", "查询申请", "我的年假余额"):
        return "records"
    if re.search(
        "怎么|如何|政策|制度|流程|规定|谁审批|[？?]|不想|不要|别帮|假如|翻译", q
    ):
        return "knowledge"
    if state.get("draft") or re.fullmatch(
        r"(?:请|帮我|我要|我想|想|给我|申请|办理|发起|今天|明天|昨天|后天|前天|\d{4}-\d\d-\d\d|的|\s)*(?:请假|补卡|年假)(?:申请)?(?:[，, ]?原因[：:]?.+)?",
        q,
    ):
        return "prepare"
    return "knowledge"


def fields(q, draft):
    """Only change explicit fields. Never infer an annual leave type."""
    previous = dict(draft)
    if "补卡" in q:
        previous["kind"] = "补卡"
    elif "年假" in q:
        previous["kind"] = "年假"
    elif "请假" in q:
        previous["kind"] = "请假"
    explicit = re.search(r"\d{4}-\d\d-\d\d", q)
    if explicit:
        previous["day"] = explicit[0]
    for term, offset in (
        ("前天", -2),
        ("昨天", -1),
        ("今天", 0),
        ("明天", 1),
        ("后天", 2),
    ):
        if term in q:
            previous["day"] = (date.today() + timedelta(days=offset)).isoformat()
            break
    reason = re.search(r"原因[：:是 ]*(.+)$", q)
    if reason:
        previous["reason"] = reason[1].strip()
    elif (
        draft
        and previous == draft
        and not re.search(
            r"请假|补卡|年假|提交|确认|今天|昨天|前天|明天|后天|\d{4}-", q
        )
    ):
        previous["reason"] = q
    previous["id"] = uuid.uuid4().hex
    return previous


class Office:
    def __init__(self, folder, store, generate=None, calendar=mcp):
        self.lock = threading.Lock()
        self.db = sqlite3.connect(folder / "office.db", check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS drafts(user TEXT PRIMARY KEY, body TEXT, expires REAL);
        CREATE TABLE IF NOT EXISTS requests(
          id TEXT PRIMARY KEY, user TEXT, kind TEXT, day TEXT, reason TEXT,
          UNIQUE(user,kind,day));
        """)
        self.store, self.generate, self.calendar = store, generate, calendar
        graph = StateGraph(Turn)
        graph.add_node("route", lambda s: {"plan": route(s)})
        graph.add_edge(START, "route")
        branches = ["knowledge", "prepare", "records", "submit", "cancel"]
        graph.add_conditional_edges(
            "route", lambda s: s["plan"], {k: k for k in branches}
        )
        for name in branches:
            graph.add_node(name, getattr(self, name))
            graph.add_edge(name, END)
        self.graph = graph.compile()

    def close(self):
        self.db.close()

    def run(self, user, q, confirm=""):
        with self.lock, self.db:
            row = self.db.execute(
                "SELECT body FROM drafts WHERE user=? AND expires>?",
                (user, time.time()),
            ).fetchone()
            state = self.graph.invoke(
                dict(
                    user=user,
                    q=q.strip(),
                    draft=json.loads(row[0]) if row else {},
                    confirm=confirm,
                )
            )
            return dict(route=state["plan"], **state["reply"])

    def knowledge(self, s):
        res = answer(self.store, s["q"], self.generate)
        return dict(
            reply=dict(
                text=res["answer"],
                sources=[d["name"] + " · v" + str(d["version"]) for d in res["docs"]],
                status=res["status"],
            )
        )

    def cancel(self, s):
        self.db.execute("DELETE FROM drafts WHERE user=?", (s["user"],))
        return dict(reply=dict(text="已清除草稿。已提交的申请不受影响。"))

    def prepare(self, s):
        if re.search("病假|事假|调休|婚假", s["q"]):
            return dict(
                reply=dict(text="这里只演示单日年假和补卡。其他假别请联系主管。")
            )
        d = fields(s["q"], s["draft"])
        if d["kind"] == "请假":
            tip = "请确认假别。当前只模拟年假，回复“年假”继续或“取消”退出。"
        elif not d.get("day"):
            tip = "请补充日期，如昨天、明天或 YYYY-MM-DD。"
        elif not d.get("reason"):
            tip = "请补充" + d["kind"] + "原因，例如“地铁延误”。"
        else:
            try:
                day = date.fromisoformat(d["day"])
            except ValueError:
                return dict(reply=dict(text="日期无效，请重新填写。"))
            if (d["kind"] == "年假" and day < date.today()) or (
                d["kind"] == "补卡" and day > date.today()
            ):
                return dict(
                    reply=dict(text="年假不能选过去，补卡不能选未来。请重新输入申请。")
                )
            try:
                result = self.calendar("calendar", dict(day=d["day"]))
                if result["day"] != d["day"] or not result["weekday"]:
                    raise ValueError
            except Exception:
                return dict(
                    reply=dict(
                        text="日历工具未完成校验，已停止本次操作。请稍后重试。",
                        status="blocked",
                    )
                )
            d["weekday"] = result["weekday"]
            tip = f"待确认 · {d['kind']}\n{d['day']} {d['weekday']} · {d['reason']}\n确认后仅写入模拟记录。"
        ready = "weekday" in d and tip.startswith("待确认")
        d["ready"] = ready
        self.db.execute(
            "INSERT OR REPLACE INTO drafts VALUES(?,?,?)",
            (s["user"], json.dumps(d), time.time() + 900),
        )
        return dict(reply=dict(text=tip, confirm=d["id"] if ready else ""))

    def submit(self, s):
        d = s["draft"]
        if not d.get("ready") or d["id"] != s["confirm"]:
            return dict(
                reply=dict(
                    text="该草稿已处理、已修改或已过期，没有新增记录。", status="stale"
                )
            )
        cursor = self.db.execute(
            "INSERT INTO requests VALUES(?,?,?,?,?) ON CONFLICT DO NOTHING",
            (d["id"], s["user"], d["kind"], d["day"], d["reason"]),
        )
        self.db.execute("DELETE FROM drafts WHERE user=?", (s["user"],))
        return dict(
            reply=dict(
                text="已提交模拟申请，状态为待审批。"
                if cursor.rowcount
                else "同日已有该类申请，没有重复提交。"
            )
        )

    def records(self, s):
        if s["q"] == "我的年假余额":
            return dict(
                reply=dict(
                    text="模拟初始余额为 5 天。待审批的年假不扣减，学习版不执行审批。"
                )
            )
        rows = self.db.execute(
            "SELECT day,kind,reason FROM requests WHERE user=? ORDER BY rowid DESC LIMIT 10",
            (s["user"],),
        )
        lines = [f"{d} · {k} · {r} · 待审批" for d, k, r in rows]
        return dict(reply=dict(text="\n".join(lines) or "尚无申请。"))
