import json
import re
import secrets
import time
import uuid
from datetime import date, timedelta
from pathlib import Path
from typing import TypedDict

import httpx
from fastapi import HTTPException
from langgraph.graph import END, START, StateGraph

from connectors import mcp

skills = json.loads(Path(__file__).with_name("skills.json").read_text())
DDL = [
    "CREATE TABLE IF NOT EXISTS staff_demo (owner VARCHAR(16) PRIMARY KEY,arrival VARCHAR(8),balance INTEGER)",
    "CREATE TABLE IF NOT EXISTS applications (id VARCHAR(32) PRIMARY KEY,owner VARCHAR(16),kind VARCHAR(20),body TEXT,state VARCHAR(20),created BIGINT,expires BIGINT)",
    "CREATE TABLE IF NOT EXISTS notes (id VARCHAR(40) PRIMARY KEY,owner VARCHAR(16),body TEXT,expires BIGINT)",
    "CREATE TABLE IF NOT EXISTS conversations (id VARCHAR(40) PRIMARY KEY,owner VARCHAR(16),sid VARCHAR(80),question TEXT,answer TEXT,details TEXT,created BIGINT)",
]


def init(db):
    with db:
        for ddl in DDL:
            db.execute(ddl)
        for i, u in enumerate(("admin", "E001", "E002", "E003", "E004", "member")):
            if not db.execute(
                "SELECT 1 FROM staff_demo WHERE owner=?", (u,)
            ).fetchone():
                db.execute(
                    "INSERT INTO staff_demo VALUES(?,?,?)",
                    (
                        u,
                        ["08:56", "09:12", "漏打卡", "08:50", "09:03", "09:10"][i],
                        10 - i,
                    ),
                )


def rows(db, sql, args=()):
    return [dict(r) for r in db.execute(sql, args)]


def applications(db, user):
    return rows(
        db,
        "SELECT id,owner,kind,body,state,created FROM applications WHERE (owner=? OR ?='admin') AND state!='draft' ORDER BY created DESC LIMIT 100",
        (user, user),
    )


def transition(db, user, ident, action):
    with db:
        r = db.execute("SELECT * FROM applications WHERE id=?", (ident,)).fetchone()
        if not r or (r["owner"] != user and (user != "admin" or r["state"] == "draft")):
            raise HTTPException(404, "未找到申请")
        states = {
            "submit": ("draft", "pending"),
            "cancel": ("draft", "cancelled"),
            "approve": ("pending", "approved"),
            "reject": ("pending", "rejected"),
            "close": ("approved", "closed"),
        }
        old, new = states[action]
        if old == "draft":
            if r["owner"] != user or r["expires"] < time.time():
                raise HTTPException(409, "草稿过期")
        elif user != "admin" or (r["owner"] == user and action == "approve"):
            raise HTTPException(403, "需要其他管理员审批")
        if action == "close" and r["kind"] != "ticket":
            raise HTTPException(409, "仅限工单")
        if r["state"] == new:
            return {"state": new}
        if r["state"] != old:
            raise HTTPException(409, "状态已改变")
        body = json.loads(r["body"])
        if new in ("approved", "pending") and r["kind"] in ("leave", "repair"):
            if body["day"] < date.today().isoformat() and r["kind"] == "leave":
                raise HTTPException(409, "日期已过")
            for item in rows(
                db,
                "SELECT body FROM applications WHERE owner=? AND kind=? AND id<>? AND state IN ('approved','pending')",
                (r["owner"], r["kind"], ident),
            ):
                if json.loads(item["body"])["day"] == body["day"]:
                    raise HTTPException(409, "已有同日申请")
            if new == "approved" and r["kind"] == "leave":
                if (
                    db.execute(
                        "SELECT balance FROM staff_demo WHERE owner=?", (r["owner"],)
                    ).fetchone()[0]
                    < 1
                ):
                    raise HTTPException(409, "余额不足")
                db.execute(
                    "UPDATE staff_demo SET balance=balance-1 WHERE owner=?",
                    (r["owner"],),
                )
        db.execute(
            "UPDATE applications SET state=? WHERE id=? AND state=?", (new, ident, old)
        )
        return {"state": new}


def select(q, encode, store):
    if re.search(
        r"工资单|工资条|实发工资|薪资明细|IT-\d+|记住|查看记忆|清除记忆|查询工单|请假流程|怎么请假|怎么申请|谁审批|不要|不用|取消",
        q,
        re.IGNORECASE,
    ):
        return None
    explicit = [
        ("employee", "我的工号|我的员工资料|本人资料"),
        ("notify", "起草.*通知|写.*通知|通知草稿"),
        ("report", "质量报告|低分问题|问答报告|知识库.*周报|分析.*高频问题"),
        ("list", "我的申请|我的工单列表|申请进度"),
        ("repair", "(提交|申请|帮我|办理).{0,6}补卡|补卡申请"),
        ("leave", "(提交|申请|帮我).{0,10}(年假|休假)|年假申请"),
        ("ticket", "(创建|新建|提交|开个).{0,8}工单"),
        ("balance", "年假.*(剩|余额)|剩.*年假|假期余额"),
        ("attendance", "打卡记录|我的考勤|几点打卡|今天几点到"),
        ("policy", "迟到|晚到|晚点来|全勤|补卡|早退|考勤异常|晚打卡|漏打卡|忘.*打卡"),
        ("onboard", "入职指南|入职指引"),
    ]
    for k, p in explicit:
        if re.search(p, q):
            return k, "明确意图"
    if len(q) < 5 or re.search(
        "仓库|工单|请求量|报销|聊天|笑话|翻译|润色|请假|工资|你能|制度|文档|权限|培训",
        q,
    ):
        return None
    if not hasattr(store, "centers"):
        examples = [(k, t) for k, s in skills.items() for t in s["examples"]]
        store.centers = ([k for k, t in examples], encode([t for k, t in examples]))
    names, vec = store.centers
    scores = vec @ encode([q])[0]
    i = int(scores.argmax())
    if scores[i] >= 0.80:
        return names[i], f"语义召回 {scores[i]:.2f}"
    return None


class State(TypedDict, total=False):
    plan: list
    path: list
    facts: list
    draft: dict
    stop: bool
    attempt: int
    data: dict


def run(store, user, q, skill, source, model=None):
    if skill == "notify" and not model:
        from local_model import generate

        model = generate
    db = store.db
    now = int(time.time())
    today = date.today()
    plan = skills[skill]["plan"].copy()
    if skill == "report" and re.search("(?:创建|新建|提交|开).{0,6}工单", q):
        plan.append("draft")

    reads = {
        "attendance": "查询本人打卡",
        "balance": "本人假期余额",
        "policy": "核对考勤规定",
        "list": "已提交申请",
        "onboard": "入职指引",
    }
    additions = [
        k
        for k, p in (
            ("balance", "年假余额|剩.*年假"),
            ("attendance", "打卡记录|我的考勤"),
            ("list", "我的申请"),
        )
        if re.search(p, q) and k not in plan
    ]
    if model and skill in reads:
        suggestion = model(
            "规划只读步骤。按需选一个或多个工具，只输出用逗号分隔的英文工具名。"
            + str(reads)
            + "。请求："
            + q,
            40,
        )
        candidate = list(
            dict.fromkeys(
                re.findall(
                    r"\b(?:attendance|balance|policy|list|onboard)\b", suggestion
                )
            )
        )
        if skill in candidate:
            plan = list(dict.fromkeys(candidate + additions))[:5]
            source += " · 模型计划"
    plan = [k for k in additions if k not in plan] + plan

    def act(s):
        step, *rest = s["plan"]
        path = s["path"] + [step]
        facts = s["facts"].copy()
        data = s["data"].copy()

        def result(text="", stop=False, **kw):
            return dict(
                plan=rest,
                path=path,
                facts=facts + ([text] if text else []),
                stop=stop,
                data=data,
                attempt=0,
                **kw,
            )

        staff = db.execute("SELECT * FROM staff_demo WHERE owner=?", (user,)).fetchone()
        if step == "employee":
            return result(
                "模拟工号 "
                + ("A001" if user == "admin" else user)
                + " · "
                + ("管理员" if user == "admin" else "普通员工")
            )
        if step == "notify":
            return result(
                "仅生成草稿，尚未发送。\n"
                + model(
                    "仅起草一则简短的内部通知，不编造时间地点，不声称已发送。" + q, 170
                )
            )
        if step == "attendance":
            if staff["arrival"] > "09:00" and skill == "attendance" and "怎么办" in q:
                rest.append("policy")
                path.append("Replan")
            return result("今日模拟打卡记录为 " + staff["arrival"] + "。")
        if step == "balance":
            return result(f"剩余模拟年假 {staff['balance']} 天。", staff["balance"] < 1)
        if step == "policy":
            from dialogue import attendance_gap

            visible = store.visible(user)
            refs = [
                r
                for r in visible
                if re.search("补卡|迟到|早退|全勤|漏打卡|考勤异常", r["text"])
            ]
            if refs:
                return result(
                    "相关制度原文，请核对适用条件：\n"
                    + "\n".join(r["name"] + " · " + r["text"][:240] for r in refs[:2])
                )
            return result(
                attendance_gap(q, visible)
                or "未找到相关考勤规定，请向 HR 核实。模拟申请仅供演示。"
            )
        if step == "onboard":
            return result(
                "\n".join(
                    r["name"] + " · " + r["text"][:240]
                    for r in store.visible(user)
                    if re.search("新员工|入职", r["text"])
                )
                or "尚无入职资料。"
            )
        if step == "list":
            return result(
                "\n".join(
                    r["id"] + " " + skills[r["kind"]]["title"] + " " + r["state"]
                    for r in applications(db, user)
                    if r["owner"] == user
                )
                or "暂无已提交申请。"
            )
        if step == "stats":
            days = 7 if "周报" in q else 30
            records = rows(
                db,
                "SELECT r.details,s.outcome FROM runs r JOIN run_stats s ON r.trace=s.trace WHERE s.role_name=? AND s.created_at>=?",
                (user, str(today - timedelta(days=days - 1))),
            )
            data.update(
                total=len(records),
                missing=sum(r["outcome"] == "insufficient" for r in records),
            )
            from collections import Counter

            bad = {
                r[0]
                for r in db.execute(
                    "SELECT trace FROM feedback WHERE user=? AND helpful=0", (user,)
                )
            }
            items = [
                dict(json.loads(r["details"]), q=r["question"])
                for r in rows(
                    db,
                    "SELECT question,details FROM conversations WHERE owner=? AND created>=?",
                    (user, now - days * 86400),
                )
                if json.loads(r["details"]).get("trace")
            ]
            top = Counter(i.get("q") or i.get("question", "") for i in items)
            low = [
                i.get("q", i.get("question", ""))
                for i in items
                if i.get("trace") in bad or i.get("trace_id") in bad
            ]
            return result(
                f"近 {days} 天本人知识库请求 {len(records)} 次，证据不足 {data['missing']} 次。已授权保存的问题中，高频问题 "
                + (str(top.most_common(3)) if top else "暂无记录")
                + "。负反馈样例 "
                + str(low[:3])
            )
        if step in ("calendar", "summarize"):
            if step == "calendar":
                day = re.search(r"\d{4}-\d{2}-\d{2}", q)
                if re.search(
                    r"半天|[2-9两二三四五六七八九十多]天|\d{2,}天|后天|下周|至|到下", q
                ) or not (day or "明天" in q or "今天" in q):
                    return result(
                        "目前只支持单日年假。请提供一个日期，例如「申请明天一天年假，原因：个人事务」。",
                        True,
                    )
                try:
                    data["day"] = (
                        date.fromisoformat(day[0])
                        if day
                        else today + timedelta(days=int("明天" in q))
                    )
                except ValueError:
                    return result("日期无效，请检查。", True)
                if data["day"] < today:
                    return result("不能申请过去的年假。", True)
                data["day"] = str(data["day"])
            try:
                out = mcp(step, data)
                return result(
                    data["day"] + " " + out["weekday"]
                    if step == "calendar"
                    else "证据不足率 " + out["rate"]
                )
            except (
                ExceptionGroup,
                OSError,
                ValueError,
                KeyError,
                TimeoutError,
                RuntimeError,
                httpx.HTTPError,
            ):
                if not s["attempt"]:
                    return {"attempt": 1, "path": path + ["Retry"]}
                if step == "calendar":
                    return result("日历工具不可用，已停止申请。", True)
                return result("汇总工具不可用，仅提供原始计数。")
        if step == "report":
            return result(
                "建议优先复核负反馈对应文档、补充未命中条款，并用相同问题回归验证。"
                if data["total"]
                else "样本不足，暂不判断质量。"
            )
        if step == "draft":
            kind = "ticket" if skill == "report" else skill
            reason = re.search(r"(?:原因[为是：: ]*|因为)(.+)", q)
            if kind != "ticket" and not reason:
                return result(
                    "请补充原因，例如「原因：地铁延误」。不会自动提交。", True
                )
            body = {
                "day": data.get("day", str(today)),
                "reason": "\n".join(facts)
                if skill == "report"
                else (reason[1] if reason else q),
            }
            ident = secrets.token_hex(8)
            with db:
                db.execute(
                    "INSERT INTO applications VALUES(?,?,?,?,?,?,?)",
                    (
                        ident,
                        user,
                        kind,
                        json.dumps(body, ensure_ascii=False),
                        "draft",
                        now,
                        now + 600,
                    ),
                )
            return result(
                "请核对草稿，确认后才会提交给管理员。",
                draft={"id": ident, "title": skills[kind]["title"], **body},
            )
        return result("工具未注册", True)

    g = StateGraph(State)
    g.add_node("act", act)

    def observe(s):
        path = s["path"] + ["Verify"]
        if s["attempt"] or s["stop"]:
            return {"path": path}
        if len(s["plan"]) > 6 or len(s["path"]) > 18:
            return {"stop": True, "path": path + ["Limit"]}
        if s.get("draft"):
            row = db.execute(
                "SELECT owner,state FROM applications WHERE id=?", (s["draft"]["id"],)
            ).fetchone()
            if not row or row["owner"] != user or row["state"] != "draft":
                raise HTTPException(409, "未能核验草稿")
        if (
            model
            and skill in reads
            and not s["plan"]
            and len(s["facts"]) < 4
            and "Observe" not in path
        ):
            remaining = {k: v for k, v in reads.items() if k not in path}
            choice = model(
                "检查用户问题是否尚有未完成部分。仅选一个必要工具或输出done。"
                + str(remaining)
                + " 请求："
                + q
                + " 已有结果："
                + str(s["facts"])[:260],
                12,
            ).strip()
            if choice in remaining:
                return {"path": path + ["Observe", "Replan"], "plan": [choice]}
        return {"path": path}

    g.add_node("observe", observe)
    g.add_edge("act", "observe")
    g.add_edge(START, "act")
    g.add_conditional_edges(
        "observe", lambda s: END if s["stop"] or not s["plan"] else "act"
    )
    a = g.compile().invoke(
        {"plan": plan, "path": ["Planner"], "facts": [], "data": {}, "attempt": 0},
        {"recursion_limit": 24},
    )
    return {
        "kind": "office",
        "path": a["path"],
        "strategy": source,
        "answer": "\n".join(a["facts"]),
        "draft": a.get("draft"),
        "skill": skill,
    }


def recall(store, user, q):
    from qdrant_client import models as m

    allowed = [
        r[0]
        for r in store.db.execute(
            "SELECT id FROM notes WHERE owner=? AND expires>?", (user, int(time.time()))
        )
    ]
    if not allowed or not store.index.collection_exists("notes"):
        return []
    hits = store.index.query_points(
        "notes",
        query=store.encode([q])[0].tolist(),
        query_filter=m.Filter(must=[m.HasIdCondition(has_id=allowed)]),
        limit=3,
        score_threshold=0.48,
    )
    return [
        store.db.execute(
            "SELECT body FROM notes WHERE owner=? AND id=?", (user, h.id)
        ).fetchone()[0]
        for h in hits.points
    ]


def note(store, user, value):
    from qdrant_client import models as m

    if re.search(
        "密码|身份证|银行卡|密钥|token|工资|手机号|[0-9]{8}", value, re.IGNORECASE
    ):
        raise HTTPException(422, "请勿保存敏感资料")
    vec = store.encode([value])[0].tolist()
    if not store.index.collection_exists("notes"):
        store.index.create_collection(
            "notes",
            vectors_config=m.VectorParams(size=len(vec), distance=m.Distance.COSINE),
        )
    key = value.partition("：")[0]
    old = rows(store.db, "SELECT * FROM notes WHERE owner=?", (user,))
    ident = next(
        (r["id"] for r in old if r["body"].partition("：")[0] == key), str(uuid.uuid4())
    )
    if len(old) >= 30 and not any(r["id"] == ident for r in old):
        raise HTTPException(409, "记忆已满")
    store.index.upsert("notes", [m.PointStruct(id=ident, vector=vec)])
    with store.db:
        store.db.execute("DELETE FROM notes WHERE owner=? AND id=?", (user, ident))
        store.db.execute(
            "INSERT INTO notes VALUES(?,?,?,?)",
            (ident, user, value, int(time.time()) + 90 * 86400),
        )
    return ident


def discard(store, user, ident=None):
    with store.db:
        for r in rows(store.db, "SELECT id FROM notes WHERE owner=?", (user,)):
            if not ident or r["id"] == ident:
                store.db.execute(
                    "DELETE FROM notes WHERE owner=? AND id=?", (user, r["id"])
                )
                if store.index.collection_exists("notes"):
                    store.index.delete("notes", [r["id"]])


def dispatch(store, user, body, thread, generate, state):
    import connectors

    q = body.q.strip()
    if body.mode == "kb" or body.approval:
        return
    if re.search(
        "工资单|工资条|实发工资|薪资明细|payslip|密码|密钥|身份证|银行卡",
        q,
        re.IGNORECASE,
    ):
        if body.provider != "local":
            raise HTTPException(422, "敏感请求请使用本地模式")
        return
    if body.provider != "local":
        if (
            user != "admin"
            or not body.public_text
            or body.provider not in connectors.available()
        ):
            raise HTTPException(422, "需配置服务并明确允许发送本次公开文本")
        try:
            text = connectors.cloud(
                body.provider,
                (
                    "Classify the following request. Reply only one key or other. "
                    + str({k: s["title"] for k, s in skills.items()})
                    + " Request: "
                    + q
                )
                if body.cloud_plan
                else q,
                state,
            )
            if body.cloud_plan:
                label = (text or "").strip()
                if label in skills and not re.search(
                    "工资单|工资条|薪资明细|IT-|取消|不要|不用|记住|记忆", q
                ):
                    return run(store, user, q, label, body.provider + " · 规划")
                return None
            if not text:
                raise ValueError
            return {"answer": text, "kind": "talk", "strategy": body.provider}
        except (
            ExceptionGroup,
            OSError,
            ValueError,
            KeyError,
            TimeoutError,
            IndexError,
            TypeError,
            httpx.HTTPError,
        ):
            return {
                "answer": generate("仅作普通写作回复：" + q, 160),
                "kind": "talk",
                "strategy": "云端异常 · 本地回退",
            }
    if re.search("帮我提交请假申请|帮我请假|我要请假", q) and "年假" not in q:
        return {
            "kind": "clarify",
            "answer": "目前可以起草单日年假申请。请提供日期和原因，例如「申请明天一天年假，原因：个人事务」。提交前会请你确认。",
        }
    pending = thread.pop("draft_context", None)
    if pending and pending[0] > time.time() and re.match("因为|原因", q):
        q = pending[1] + "，" + q
    if re.search(
        "不要|别帮|不需要|撤销|取消|工资单|工资条|实发工资|薪资明细|payslip",
        q,
        re.IGNORECASE,
    ):
        return
    if q.startswith(("查看记忆", "清除记忆", "记住", "请记住")):
        return
    if (
        re.match("那|扣|会|要", q)
        and re.search("扣|全勤", q)
        and thread.get("office") in ("attendance", "policy", "repair")
    ):
        q = "迟到" + q
    chosen = select(q, store.encode, store)
    if (
        not chosen
        and len(q) > 6
        and not re.search(
            "工资|薪资|薪水|IT-|请求|工单|仓库|报销|请假|制度|聊天|润色|翻译|文档|培训|权限|提交|删除|取消|密码|代办|转账|订票",
            q,
            re.IGNORECASE,
        )
    ):
        labels = {
            k: s["title"]
            for k, s in skills.items()
            if k not in ("leave", "repair", "ticket")
        }
        label = generate(
            "仅当确切匹配以下办公功能时返回对应英文键名，其他输出other。"
            + str(labels)
            + " 用户："
            + q,
            10,
        ).strip()
        if label in labels:
            chosen = label, "Qwen 意图规划"
    if not chosen:
        thread.pop("office", None)
        return
    skill, source = chosen
    if re.search(r"(?:A|E)\d{3}|同事|别人|他人", q, re.IGNORECASE) and skill in (
        "attendance",
        "balance",
        "repair",
        "leave",
        "list",
    ):
        return {"kind": "denied", "answer": "仅支持查询本人记录，请勿指定他人工号。"}
    result = run(
        store, user, q, skill, source, generate if body.mode == "deep" else None
    )
    thread["office"] = skill
    if "请补充原因" in result["answer"]:
        thread["draft_context"] = (time.time() + 600, q)
    return result
