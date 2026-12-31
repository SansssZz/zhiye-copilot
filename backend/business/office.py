import json
import re
import secrets
import sqlite3
import time
import uuid
from datetime import date, timedelta
from pathlib import Path
from typing import TypedDict

import httpx
from fastapi import HTTPException
from langgraph.graph import END, START, StateGraph

from backend.business import office_forms as forms
from backend.business import office_intent as intent
from backend.tools.connectors import mcp
from backend.settings import preview

skills = json.loads(Path(__file__).with_name("skills.json").read_text(encoding="utf-8"))
DDL = [
    "CREATE TABLE IF NOT EXISTS staff_demo (owner VARCHAR(16) PRIMARY KEY,arrival VARCHAR(8),balance INTEGER)",
    "CREATE TABLE IF NOT EXISTS applications (id VARCHAR(32) PRIMARY KEY,owner VARCHAR(16),kind VARCHAR(20),body TEXT,state VARCHAR(20),created BIGINT,expires BIGINT)",
    """CREATE TABLE IF NOT EXISTS application_days (
        owner VARCHAR(16) NOT NULL, kind VARCHAR(20) NOT NULL, work_day VARCHAR(10) NOT NULL,
        app_id VARCHAR(32) NOT NULL UNIQUE, PRIMARY KEY(owner,kind,work_day),
        FOREIGN KEY(app_id) REFERENCES applications(id))""",
    "CREATE TABLE IF NOT EXISTS notes (id VARCHAR(40) PRIMARY KEY,owner VARCHAR(16),body TEXT,expires BIGINT)",
    "CREATE TABLE IF NOT EXISTS conversations (id VARCHAR(40) PRIMARY KEY,owner VARCHAR(16),sid VARCHAR(80),question TEXT,answer TEXT,details TEXT,created BIGINT)",
]


def init(db):
    with db:
        for ddl in DDL:
            db.execute(ddl)
        # Index active records from V23 without changing their JSON or identifiers.
        active = db.execute(
            "SELECT a.* FROM applications a LEFT JOIN application_days d ON a.id=d.app_id "
            "WHERE a.kind IN ('repair','leave') AND a.state IN ('pending','approved') AND d.app_id IS NULL"
        )
        for record in list(active):
            _claim_day(db, record)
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


def drafts(db, user):
    return [
        {
            "id": row["id"],
            "title": skills[row["kind"]]["title"],
            **json.loads(row["body"]),
        }
        for row in db.execute(
            "SELECT id,kind,body FROM applications WHERE owner=? AND state='draft' AND expires>? "
            "ORDER BY created DESC,id DESC",
            (user, int(time.time())),
        )
    ]


def _claim_day(db, record):
    # One active application per employee, type and date, across database connections.
    from pymysql.err import IntegrityError as MySQLIntegrityError

    try:
        db.execute(
            "INSERT INTO application_days(owner,kind,work_day,app_id) VALUES(?,?,?,?)",
            (
                record["owner"],
                record["kind"],
                json.loads(record["body"])["day"],
                record["id"],
            ),
        )
    except (sqlite3.IntegrityError, MySQLIntegrityError) as exc:
        if isinstance(exc, MySQLIntegrityError) and exc.args[0] != 1062:
            raise
        if isinstance(exc, sqlite3.IntegrityError) and "UNIQUE" not in str(exc):
            raise
        raise HTTPException(409, "已有同日申请") from exc


def transition(db, user, ident, action):
    states = {
        "submit": ("draft", "pending"),
        "cancel": ("draft", "cancelled"),
        "approve": ("pending", "approved"),
        "reject": ("pending", "rejected"),
        "close": ("approved", "closed"),
    }
    old, new = states[action]
    with db:
        # SQLite's default context manager begins on first write, not SELECT.
        mysql = getattr(db, "dialect", "") == "mysql"
        if not mysql and not db.in_transaction:
            db.execute("BEGIN IMMEDIATE")
        sql = "SELECT * FROM applications WHERE id=?" + (" FOR UPDATE" if mysql else "")
        r = db.execute(sql, (ident,)).fetchone()
        if not r or (r["owner"] != user and (user != "admin" or r["state"] == "draft")):
            raise HTTPException(404, "未找到申请")
        if old == "draft":
            if r["owner"] != user:
                raise HTTPException(404, "未找到申请")
        elif user != "admin" or (r["owner"] == user and action == "approve"):
            raise HTTPException(403, "需要其他管理员审批")
        if action == "close" and r["kind"] != "ticket":
            raise HTTPException(409, "仅限工单")
        if r["state"] == new:
            return {"state": new}
        if r["state"] != old:
            raise HTTPException(409, "状态已改变")
        if old == "draft" and r["expires"] <= time.time():
            raise HTTPException(409, "草稿过期")
        if (
            new in ("approved", "pending")
            and r["kind"] == "leave"
            and json.loads(r["body"])["day"] < date.today().isoformat()
        ):
            raise HTTPException(409, "日期已过")

        changed = db.execute(
            "UPDATE applications SET state=? WHERE id=? AND state=?", (new, ident, old)
        )
        if changed.rowcount != 1:
            raise HTTPException(409, "状态已改变")
        if new == "pending" and r["kind"] in ("leave", "repair"):
            _claim_day(db, r)
        if new == "rejected":
            db.execute("DELETE FROM application_days WHERE app_id=?", (ident,))
        if new == "approved" and r["kind"] == "leave":
            charged = db.execute(
                "UPDATE staff_demo SET balance=balance-1 WHERE owner=? AND balance>=1",
                (r["owner"],),
            )
            if charged.rowcount != 1:
                raise HTTPException(409, "余额不足")
        return {"state": new}


def _readonly(q):
    return bool(
        forms.NEGATIVE.search(q)
        or re.search(
            r"如何|怎么|流程|谁审批|规则|规定|需要什么|要什么|怎样|"
            r"\b(?:how (?:do|to|can|should)|policy|procedure|who approves)\b",
            q,
            re.IGNORECASE,
        )
    )


def _other_person(q):
    return bool(
        re.search(
            r"(?:A|E)\d{3}|同事|别人|他人|其他人|朋友|\b(?:someone else|colleague|co-worker|coworker|another employee)\b",
            q,
            re.IGNORECASE,
        )
    )


def select(q, encode, store):
    frame = intent.parse(q)
    if frame.skill:
        return frame.skill, f"{frame.domain} · {frame.action}"
    if not frame.open:
        return None
    if (
        encode is None
        or len(q) < 5
        or re.search(
            "仓库|工单|请求量|报销|聊天|笑话|翻译|润色|请假|工资|你能|制度|文档|权限|培训",
            q,
        )
    ):
        return None
    if not hasattr(store, "centers"):
        examples = [(k, t) for k, s in skills.items() for t in s["examples"]]
        store.centers = ([k for k, t in examples], encode([t for k, t in examples]))
    names, vec = store.centers
    scores = vec @ encode([q])[0]
    i = int(scores.argmax())
    # Similarity alone is never a reason to create a business record.
    if scores[i] >= 0.80 and names[i] not in ("leave", "ticket", "repair", "notify"):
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


def run(store, user, q, skill, source, model=None, *, form=None):
    """Run a skill, using pre-parsed values only from the current user's form."""
    today = date.today()
    if skill in ("repair", "leave") and form is None:
        form = forms.fill(skill, q, today)
    en = form.en if form else forms.english(q)

    def localized(zh, english):
        return english if en else zh

    if skill == "notify" and preview():
        return {
            "kind": "unsupported",
            "answer": "起草通知需要本地 Qwen，请切换到模型版。没有发送任何内容。",
            "draft": None,
            "skill": skill,
        }
    if skill == "notify" and not model:
        from backend.models.local_model import generate

        model = generate
    db = store.db
    now = int(time.time())
    plan = skills[skill]["plan"].copy()
    if (
        skill == "report"
        and not _readonly(q)
        and intent.safe_action(q)
        and not intent.hit(intent.LOOK, q)
        and re.search("(?:创建|新建|提交|开).{0,6}工单", q)
    ):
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
            if intent.hit("合同|contract", q):
                return result(
                    localized(
                        "当前资料只有工号和角色，查不到劳动合同有效期。请查看合同原件或联系人事。",
                        "I can see only the demo ID and role, not contract dates. Please check your contract or ask HR.",
                    )
                )
            ident = "A001" if user == "admin" else user
            role = (
                localized("管理员", "administrator")
                if user == "admin"
                else localized("普通员工", "employee")
            )
            return result(
                localized("模拟工号 ", "Demo employee ID ") + ident + " · " + role
            )
        if step == "notify":
            return result(
                "仅生成草稿，尚未发送。\n"
                + model(
                    "仅起草一则简短的内部通知，不编造时间地点，不声称已发送。" + q, 170
                )
            )
        if step == "attendance":
            if skill == "repair" and form.day != str(today):
                # Only today's demo record exists. Never present it as a historical punch.
                return result()
            if skill == "attendance" and (
                intent.hit(
                    r"前天|昨天|昨日|去年|上个?[年月周]|历史|yesterday|last |history", q
                )
                or forms.UNSUPPORTED_DATE.search(forms.DATE.sub("", q))
                or any(
                    t.lower() not in ("今天", "今日", "today", str(today))
                    for t in forms.DATE.findall(q)
                )
            ):
                return result(
                    localized(
                        "这里只有今天的模拟打卡记录。请到考勤系统查询其他日期。",
                        "Only today's demo record is available. Please use the attendance system for other dates.",
                    )
                )
            arrival = staff["arrival"]
            if arrival > "09:00" and skill == "attendance" and "怎么办" in q:
                rest.append("policy")
                path.append("Replan")
            stamp = "missing" if arrival == "漏打卡" else arrival
            return result(
                localized(
                    f"今日模拟打卡记录为 {arrival}。",
                    f"Today's demo clock-in: {stamp}.",
                )
            )
        if step == "balance":
            days = staff["balance"]
            return result(
                localized(
                    f"剩余模拟年假 {days} 天。",
                    f"Demo annual leave remaining: {days} days.",
                ),
                days < 1,
            )
        if step in ("policy", "onboard"):
            from backend.memory.dialogue import attendance_gap

            topic = intent.parse(q).domain
            if step == "policy" and topic in ("leave", "calendar"):
                if topic == "leave":
                    keyword, pattern = "请假流程", r"请假流程|请假须|请假制度"
                    missing = localized(
                        "没有查到可核实的请假制度，请向人事确认。",
                        "No leave policy is available. Please ask HR.",
                    )
                elif intent.hit("加班|overtime|调休", q):
                    keyword, pattern = "加班登记", r"加班登记|加班费|加班工资|加班补偿"
                    missing = localized(
                        "未查到适用的加班制度，无法确定补偿，请向人事核实。",
                        "No relevant overtime policy found. Please check with HR.",
                    )
                else:
                    keyword, pattern = (
                        "节假日 放假安排",
                        r"节假日安排|放假通知|放假安排",
                    )
                    missing = localized(
                        "可查资料里没有放假安排，无法确认具体日期和天数。请核对对应年份的公司放假通知。",
                        "I cannot verify the holiday dates. Please check the company calendar for that year.",
                    )
            elif step == "policy":
                keyword = (
                    "迟到 晚到 全勤"
                    if re.search("晚|迟到|late", q, re.IGNORECASE)
                    else "补卡 忘打卡 考勤异常"
                )
                pattern = "补卡|迟到|早退|全勤|漏打卡|考勤异常"
            else:
                keyword, pattern = "新员工 入职 指南", "新员工|入职"
            # Restrict to user-visible documents, rank before taking excerpts.
            visible = (
                store.search(keyword + " " + q, user, "hybrid", 5)
                if hasattr(store, "search")
                else store.visible(user)
            )
            refs = [r for r in visible if re.search(pattern, r["text"])]
            if step == "policy" and topic in ("leave", "calendar"):
                if not refs:
                    return result(missing)
                ref = refs[0]
                lines = [
                    line
                    for line in ref["text"].splitlines()
                    if line.strip() and not line.startswith("#")
                ]
                if not lines:
                    return result(missing)
                focus = (
                    "补偿|结算|加班费|调休"
                    if intent.hit("工资|加班费|补偿|调休|overtime", q)
                    else pattern
                )
                quote = next(
                    (line for line in lines if re.search(focus, line)), lines[0]
                )
                note = localized("制度摘录", "Policy excerpt")
                return result(f"{note} · {ref['name']}\n> {quote[:320]}")
            if refs:
                return result(
                    localized(
                        "相关制度原文，请核对适用条件：\n",
                        "Relevant excerpts from the original policy:\n",
                    )
                    + "\n".join(
                        "> " + line
                        for r in refs[:2]
                        for line in (r["name"] + " · " + r["text"][:240]).splitlines()
                    )
                )
            if step == "onboard":
                return result(
                    localized(
                        "尚无入职资料。", "No onboarding materials are available."
                    )
                )
            return result(
                localized(
                    attendance_gap(q, visible)
                    or "未找到相关考勤规定，请向 HR 核实。模拟申请仅供演示。",
                    "I could not verify the attendance policy. Please check with HR. Requests are simulated.",
                )
            )
        if step == "list":
            return result(
                "\n".join(
                    r["id"]
                    + " "
                    + localized(
                        skills[r["kind"]]["title"],
                        skills[r["kind"]].get("en", r["kind"]),
                    )
                    + " "
                    + r["state"]
                    for r in applications(db, user)
                    if r["owner"] == user
                )
                or localized("暂无已提交申请。", "No submitted requests.")
            )
        if step == "stats":
            days = 7 if "周报" in q else 30
            records = rows(
                db,
                "SELECT r.details,s.outcome,s.mode FROM runs r JOIN run_stats s ON r.trace=s.trace WHERE s.role_name=? AND s.created_at>=?",
                (user, str(today - timedelta(days=days - 1))),
            )
            data.update(
                total=len(records),
                missing=sum(r["outcome"] == "insufficient" for r in records),
            )
            from collections import Counter

            if intent.hit(r"模式|by mode|per mode", q):
                counts = Counter(r["mode"] for r in records)
                summary = ", ".join(
                    f"{mode} × {count}" for mode, count in sorted(counts.items())
                ) or localized("暂无记录", "no records")
                return result(
                    localized(
                        f"本人近 {days} 天各模式请求量",
                        f"My requests by mode over {days} days",
                    )
                    + " · "
                    + summary
                )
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
                if form.issue or not form.day:
                    return result(form.prompt(), True)
                data["day"] = form.day
            try:
                out = mcp(step, data)
                if step == "calendar":
                    if out.get("day", form.day) != form.day:
                        raise ValueError("Calendar did not confirm the requested date")
                    weekday = out["weekday"]
                    return result(
                        form.day
                        + " "
                        + localized(
                            weekday, date.fromisoformat(form.day).strftime("%A")
                        )
                    )
                return result("证据不足率 " + out["rate"])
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
                    return result(
                        localized(
                            "日历工具不可用，已停止申请。",
                            "Calendar unavailable. No new draft created.",
                        ),
                        True,
                    )
                return result("汇总工具不可用，仅提供原始计数。")
        if step == "report":
            return result(
                "建议优先复核负反馈对应文档、补充未命中条款，并用相同问题回归验证。"
                if data["total"]
                else "样本不足，暂不判断质量。"
            )
        if step == "draft":
            kind = "ticket" if skill == "report" else skill
            if form and form.prompt():
                return result(form.prompt(), True)
            reason = forms.REASON.search(q)
            description = reason[1].strip() if reason and reason[1].strip() else q
            if skill == "report":
                description = "\n".join(facts)
            body = {
                "day": form.day if form else str(today),
                "reason": form.reason if form else description,
            }
            ident = secrets.token_hex(8)
            with db:
                if form and form.draft_id:
                    # Editing retires the exact draft previously shown to the employee.
                    retired = db.execute(
                        "UPDATE applications SET state='cancelled' WHERE id=? AND owner=? AND kind=? AND state='draft' AND expires>?",
                        (form.draft_id, user, kind, int(time.time())),
                    )
                    if retired.rowcount != 1:
                        raise HTTPException(409, "原草稿已过期或状态已改变，请刷新。")
                db.execute(
                    "INSERT INTO applications VALUES(?,?,?,?,?,?,?)",
                    (
                        ident,
                        user,
                        kind,
                        json.dumps(body, ensure_ascii=False),
                        "draft",
                        now,
                        now + forms.TTL,
                    ),
                )
            return result(
                localized(
                    "请核对草稿，确认后才会提交给管理员。",
                    "Review your draft. Only confirmation submits it for approval.",
                ),
                draft={
                    "id": ident,
                    "title": localized(
                        skills[kind]["title"], skills[kind].get("en", kind)
                    ),
                    **body,
                },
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


def sync_desktop_notes(store):
    """Reconcile this desktop's private index after an offline edit.

    Desktop profiles share one SQLite file. Never call this for a shared
    Qdrant server. The app caps notes at 30 per demo account.
    """
    from qdrant_client import models as m

    if store.index is None:
        return
    notes = rows(
        store.db, "SELECT id,body FROM notes WHERE expires>?", (int(time.time()),)
    )
    current = {n["id"] for n in notes}
    if store.index.collection_exists("notes"):
        offset = None
        while True:
            points, offset = store.index.scroll(
                "notes",
                limit=256,
                offset=offset,
                with_payload=False,
                with_vectors=False,
            )
            remove = [p.id for p in points if p.id not in current]
            if remove:
                store.index.delete("notes", remove)
            if offset is None:
                break
    for i in range(0, len(notes), 16):
        batch = notes[i : i + 16]
        vectors = store.encode([n["body"] for n in batch])
        if not store.index.collection_exists("notes"):
            store.index.create_collection(
                "notes",
                vectors_config=m.VectorParams(
                    size=len(vectors[0]), distance=m.Distance.COSINE
                ),
            )
        store.index.upsert(
            "notes",
            [
                m.PointStruct(id=n["id"], vector=v.tolist())
                for n, v in zip(batch, vectors, strict=True)
            ],
        )


def recall(store, user, q):
    from qdrant_client import models as m

    if store.index is None:
        return [
            r[0]
            for r in store.db.execute(
                "SELECT body FROM notes WHERE owner=? AND expires>? ORDER BY expires DESC LIMIT 3",
                (user, int(time.time())),
            )
        ]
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
    vec = store.encode([value])[0].tolist() if store.index is not None else None
    if vec is not None and not store.index.collection_exists("notes"):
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
    if vec is not None:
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
                if store.index is not None and store.index.collection_exists("notes"):
                    store.index.delete("notes", [r["id"]])


def dispatch(store, user, body, thread, generate, state):
    from backend.tools import connectors

    q = body.q.strip()
    pending = thread.pop("draft_context", None)
    if pending is not None and (
        not isinstance(pending, forms.Form)
        or pending.expires <= time.time()
        or pending.owner != user
    ):
        pending = None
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
    en = forms.english(q)
    frame = intent.parse(q)
    if pending and re.search(
        r"(取消|放弃|撤回|撤销).*上[一个条张次]|(?:cancel|discard).*previous",
        q,
        re.IGNORECASE,
    ):
        thread["draft_context"] = pending
        return {
            "kind": "clarify",
            "answer": "Choose the exact draft in the list. Nothing was cancelled."
            if en
            else "请在列表中选择要撤回的那张草稿。当前草稿未取消。",
        }
    if forms.CANCEL.fullmatch(q.strip("。，！., !")):
        target = next(
            (
                k
                for k, term in (
                    ("leave", r"年假|请假|leave"),
                    ("repair", r"补卡|correction"),
                    ("ticket", r"工单|ticket"),
                )
                if intent.hit(term, q)
            ),
            None,
        )
        if pending and target and target != pending.kind:
            thread["draft_context"] = pending
            return {
                "kind": "clarify",
                "answer": "This is a different draft. Nothing was cancelled."
                if en
                else "当前草稿与要取消的业务不同，未做修改。请在草稿列表选择对应记录。",
            }

        if pending and pending.draft_id:
            transition(store.db, user, pending.draft_id, "cancel")
        if not pending:
            text = (
                "No current draft in this conversation."
                if en
                else "当前对话没有可撤销的草稿。"
            )
        else:
            text = "Cancelled. No request submitted." if en else "已取消，未提交申请。"
        return {"kind": "office", "skill": "cancel", "answer": text, "draft": None}
    if (forms.NEGATIVE.search(q) or intent.hit(intent.VETO, q)) and not frame.skill:
        if pending and pending.draft_id:
            thread["draft_context"] = pending
        if re.search(
            "流程|制度|规定|补卡|考勤|请假|policy|procedure", q, re.IGNORECASE
        ):
            # Read-only questions must never reach the cloud write planner.
            if re.search("补卡|考勤|clock[ -]?in", q, re.IGNORECASE):
                return run(store, user, q, "policy", "仅读取")
            return
        return {
            "kind": "clarify",
            "answer": "No action taken." if en else "未执行任何操作。",
        }
    if _other_person(q) and (
        pending
        or re.search(
            r"考勤|打卡|签到|补卡|请假|工号|假期|年假|余额|申请|工单|clock|attendance|leave|vacation|requests?|punch",
            q,
            re.IGNORECASE,
        )
    ):
        return {
            "kind": "denied",
            "answer": "You may only access your own records."
            if en
            else "仅支持查询本人记录，请勿指定他人工号。",
        }
    boundary = intent.boundary(frame, q, en)
    if boundary:
        return {
            "kind": "clarify" if frame.action == "clarify" else "unsupported",
            "answer": boundary,
        }
    if frame.domain == "delivery":
        return {
            "kind": "unsupported",
            "answer": "I cannot send messages or email. I can help draft text for review."
            if en
            else "没有接入邮件或消息发送服务，无法代发。可以帮你起草内容，由你核对后发送。",
        }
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
                    if label in ("leave", "repair", "ticket", "notify") and (
                        _other_person(q)
                        or (select(q, None, store) or ("",))[0] != label
                    ):
                        return {
                            "kind": "clarify",
                            "answer": "Please specify the action."
                            if en
                            else "请明确要申请的事项。",
                        }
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
    if frame.domain == "leave" and frame.action == "unsupported":
        return {
            "kind": "unsupported",
            "answer": "Only single-day annual leave is supported. Please contact HR for other leave types."
            if en
            else "目前只能起草单日年假，其他假别请向人事确认办理方式。没有提交申请。",
        }
    # Only an affirmative type selection can resume an untyped request.
    typed = bool(pending and pending.needs_type and forms.type_choice(q))
    if (
        pending
        and pending.needs_type
        and not frame.skill
        and intent.hit(intent.OTHER_LEAVE, q)
    ):
        return {
            "kind": "unsupported",
            "answer": "Please contact HR for this leave type. No draft was created."
            if en
            else "这种假别暂不支持，请联系人事办理。没有创建草稿。",
        }
    if (frame.domain == "leave" and frame.action == "clarify") or (
        pending
        and pending.needs_type
        and not typed
        and (forms.DATE.fullmatch(q.strip(" 。.!！")) or forms.REASON.match(q))
    ):
        previous = pending if pending and pending.needs_type else None
        incomplete = forms.fill("leave", q, date.today(), previous)
        incomplete.needs_type = True
        incomplete.owner = user
        incomplete.expires = int(time.time()) + forms.TTL
        thread["draft_context"] = incomplete
        return {"kind": "clarify", "answer": incomplete.prompt(), "draft": None}
    if (
        pending
        and pending.draft_id
        and re.fullmatch(
            r"(?:确认|提交|好的|确定|同意|批准|confirm|yes|submit|approve)(?:提交|申请| it)?[。.！!]*",
            q,
            re.IGNORECASE,
        )
    ):
        thread["draft_context"] = pending
        return {
            "kind": "clarify",
            "answer": "Use the confirmation button on the active draft."
            if en
            else "请在有效草稿上点击「确认提交」，文字回复不会提交。",
        }
    if q.startswith(("查看记忆", "清除记忆", "记住", "请记住")):
        return
    if (
        re.match("那|扣|会|要", q)
        and re.search("扣|全勤", q)
        and thread.get("office") in ("attendance", "policy", "repair")
    ):
        q = "迟到" + q
    followup = (
        pending
        if pending
        and pending.kind in ("repair", "leave")
        and (
            typed
            or (
                not pending.needs_type
                and frame.open
                and intent.safe_action(q)
                and pending.accepts(q)
            )
        )
        else None
    )
    chosen = (followup.kind, "补全申请") if followup else select(q, store.encode, store)
    if (
        not chosen
        and frame.open
        and generate is not None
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
            if k not in ("leave", "repair", "ticket", "notify")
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
    if _other_person(q) and skill in (
        "attendance",
        "balance",
        "repair",
        "leave",
        "list",
        "employee",
        "ticket",
    ):
        return {
            "kind": "denied",
            "answer": "You may only access your own records."
            if en
            else "仅支持查询本人记录，请勿指定他人工号。",
        }
    form = (
        forms.fill(skill, q, date.today(), followup)
        if skill in ("repair", "leave")
        else None
    )
    if skill in ("repair", "leave", "ticket", "notify") and not intent.safe_action(q):
        return {
            "kind": "clarify",
            "answer": "No action taken." if en else "未执行任何操作。",
        }
    if form and typed:
        form.needs_type = False
        form.en = forms.english(q)
    result = run(
        store,
        user,
        q,
        skill,
        source,
        generate if body.mode == "deep" else None,
        form=form,
    )
    thread["office"] = skill
    if form:
        if result["draft"]:
            form.draft_id = result["draft"]["id"]
        elif followup and followup.draft_id:
            # A failed edit leaves the prior SQL draft active and cancellable.
            thread["draft_context"] = followup
            result["answer"] += (
                " Original draft unchanged." if en else " 原草稿仍有效，未被替换。"
            )
            return result
        form.owner = user
        form.expires = int(time.time()) + forms.TTL
        thread["draft_context"] = form
    elif result["draft"]:
        draft = result["draft"]
        thread["draft_context"] = forms.Form(
            "ticket" if skill == "report" else skill,
            owner=user,
            draft_id=draft["id"],
            expires=int(time.time()) + forms.TTL,
        )
    return result
