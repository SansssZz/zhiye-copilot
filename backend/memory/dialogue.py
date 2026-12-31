"""Capability routing and opt-in local preferences. No raw transcripts on disk."""

import threading
import hashlib
import os
import re
import sqlite3
from collections import OrderedDict, deque
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field


class Chat(BaseModel):
    library: Literal["office", "github", "gitlab", "tidb"] = "office"
    provider: Literal["local", "openai", "deepseek"] = "local"
    cloud_plan: bool = False
    public_text: bool = False
    save_history: bool = False
    q: str = Field(min_length=1, max_length=300)
    mode: Literal["smart", "deep", "kb"] = "smart"
    session: str = Field(min_length=1, max_length=80)
    device: str = Field(pattern=r"^[a-f0-9-]{32,40}$")
    approval: str = Field(default="", max_length=80)


def profile(role, device, value=None):
    path = Path(os.getenv("KB_PATH", "data/v2")) / "preferences.sqlite"
    key = hashlib.sha256((role + ":" + device).encode()).hexdigest()
    db = sqlite3.connect(path)
    try:
        with db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS preferences(owner TEXT PRIMARY KEY, note TEXT)"
            )
            if value == "":
                db.execute("DELETE FROM preferences WHERE owner=?", (key,))
            elif value:
                db.execute(
                    "INSERT OR REPLACE INTO preferences VALUES(?,?)", (key, value)
                )
            row = db.execute(
                "SELECT note FROM preferences WHERE owner=?", (key,)
            ).fetchone()
            return row[0] if row else ""
    finally:
        db.close()


threads = OrderedDict()


_state_lock = threading.RLock()


def context(key):
    with _state_lock:
        return _context(key)


def _context(key):
    if key not in threads:
        if len(threads) >= 128:
            threads.popitem(last=False)
        threads[key] = {"recent": deque(maxlen=4), "summary": "", "topic": ""}
    threads.move_to_end(key)
    return threads[key]


def remember(state, q, answer, topic=False):
    turns = state["recent"]
    if len(turns) == turns.maxlen:
        # Extract an abbreviated query history, never reuse stale evidence as fact.
        state["summary"] = (state["summary"] + " / " + turns[0][0][:32])[-128:]
    turns.append((q[:120], answer[:140]))
    if topic:
        state["talk"] = False
        state["topic"] = q[:130]


def pack(state, count, limit=512):
    text = ""
    for q, a in reversed(state["recent"]):
        turn = f"用户 {q} 助手 {a}\n"
        if count(turn + text) > limit:
            break
        text = turn + text
    extra = "旧话题 " + state["summary"] + "\n" if state["summary"] else ""
    return extra + text if count(extra + text) <= limit else text


CAPS = "我可以查制度并标注出处、查模拟 IT 工单、分析问答用量，也可以陪你聊天。还能起草补卡、单日年假和工单申请，由你确认后提交到模拟系统。真实工资单和付款暂未接入。"
SALARY = "目前没有接入薪资系统，我无法查看你的工资单。建议联系 HR 确认查询入口，不用在这里提供工资或账号信息。"
METRIC = r"请求量|请求数|平均耗时|响应耗时|好评率|缓存命中|拒答率|引用最多|被引用|拒答数|token|调用量|满意度"
TICKET = r"IT-\d+|工单"
FOLLOW = r"^(那|它|还要|谁批|多久|进度|状态|需要多久|上面|刚才|然后呢)"


ATTENDANCE = r"迟到|晚到|晚打卡|打卡晚|早退|漏打卡|忘打卡|忘记打卡|缺勤|旷工|补卡"
PAY = r"扣.{0,5}(工资|薪|钱|款|全勤)|罚款|全勤奖|扣不扣"


def attendance_gap(q, rows):
    if not re.search(ATTENDANCE, q):
        return ""
    topic = "迟到" if re.search("迟到|晚到|晚打卡|打卡晚", q) else "考勤异常"
    match = "迟到|晚到|晚打卡|打卡晚" if topic == "迟到" else ATTENDANCE
    relevant = [r["text"] for r in rows if re.search(match, r["text"])]
    if not relevant:
        msg = f"建议先核对打卡记录，向主管说明情况，并询问 HR 是否需要补交说明。目前可见的制度里没有找到{topic}处理规定。"
        if re.search(PAY, q):
            msg += "这次是否会扣工资、影响全勤奖，还需要向 HR 确认。"
        return msg
    return ""


def route(q, mode, topic, llm, talk=False):
    if re.search(
        r"工资单|工资条|薪资明细|薪水|实发工资|查.{0,5}(?:本月|上月|我的|个人)工资|查工资|我的工资(?!会|要|被)|payslip",
        q,
        re.IGNORECASE,
    ) and not re.search("制度|规定|在哪查|如何查询", q):
        if re.search("payslip", q, re.IGNORECASE) and not re.search("[一-龥]", q):
            return (
                "unsupported",
                "I can't access your payslip. Please ask HR where to view it. "
                "Do not share payroll details or credentials here.",
            )
        return "unsupported", SALARY
    if re.search(
        r"(帮我|替我|我要|请你|直接).{0,6}(提交|创建|删除|修改|请假|转账|订票|预订|发邮件|申请|审批|取消|报销)",
        q,
    ) and not re.search("怎么|流程|如何|需要什么", q):
        return (
            "unsupported",
            "我现在只能查询，不能代办或提交申请。需要我帮你查相关流程吗？",
        )
    if re.search(ATTENDANCE + "|" + PAY, q) and not re.search(TICKET, q, re.IGNORECASE):
        return "knowledge", q
    if mode == "kb":
        if re.search(TICKET, q, re.IGNORECASE):
            return "clarify", "知识库模式只查文档。查询工单状态请切换到智能助手。"
        return "knowledge", q
    if re.fullmatch(
        r"(你好呀?|您好|嗨|在吗|早上好|晚上好|hi|hello)[！!。？?～~]*", q, re.IGNORECASE
    ):
        return "social", "你好，我是知页。想聊点什么，或有什么需要我帮忙？"
    if re.fullmatch(r"(多谢|谢谢你?|感谢你?|辛苦了)[！!。]*", q):
        return "social", "不客气，随时来找我。"
    if re.fullmatch(
        "你是谁|你能做什么|你会什么|有什么功能|你?可以做什么|你能帮我做什么",
        q.rstrip("？?！!"),
    ):
        return "social", CAPS
    if re.fullmatch(r"(帮我)?(分析|看看|查|申请|处理)(一下|一下吧)?[。？?]*", q):
        return "clarify", "你想查哪项制度、哪个工单，还是分析系统用量？"
    if re.search(TICKET + "|" + METRIC, q, re.IGNORECASE):
        if re.search("上月|上个月|去年|本周|昨天|近.*天", q):
            return (
                "unsupported",
                "当前只支持最近一批问答记录的统计，暂不支持指定日期范围。",
            )
        if (
            "工单" in q
            and not re.search(r"IT-\d+", q, re.IGNORECASE)
            and not re.search(METRIC, q, re.IGNORECASE)
        ):
            return "clarify", "请提供工单编号，例如 IT-101。"
        return "tools", q
    if (
        talk
        and re.match("那|它|再|继续|换个|短一点|详细点", q)
        and not re.search("公司|制度|请假|报销|仓库|培训|审批|权限", q)
    ):
        return "talk", q
    if (
        re.match(FOLLOW, q)
        and topic
        and not re.search("公司|制度|请假|报销|仓库|培训", q)
    ):
        if re.search(TICKET + "|" + METRIC, topic, re.IGNORECASE):
            num = re.search("IT-\\d+", topic, re.IGNORECASE)
            return "tools", ((num[0] if num else topic) + " " + q)[:300]
        return "knowledge", q
    if re.search(
        "仓库|制度|流程|报销|考勤|审批|请假|培训|权限|值班|发布|手册|公司|规定|文档", q
    ):
        return "knowledge", q
    if re.search("聊天|聊聊|笑话|心情|写一|解释一下|翻译|讲个|你好|你觉得", q):
        return "talk", q
    if llm is None:
        return "knowledge", q
    label = (
        llm(
            "仅输出一个英文标签。普通聊天或通用写作 talk，企业资料 knowledge，查询系统使用指标 tools，未接入的个人数据或代办 unsupported，信息不足 clarify。输入："
            + q,
            8,
        )
        .strip()
        .lower()
    )
    if label == "unsupported":
        return label, "我暂时无法执行这项操作。" + CAPS
    if label == "clarify":
        return label, "能再说明一下要查询的对象和希望得到的结果吗？"
    return (label if label in ("talk", "tools") else "knowledge"), q
