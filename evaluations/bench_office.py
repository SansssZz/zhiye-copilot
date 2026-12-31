"""Deterministic development probes, separate from real end-to-end chat tests."""

import json
import tempfile
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException

from backend.business import office
from backend.rag.corpus import cases, seed
from backend.memory.dialogue import context, pack, remember
from backend.rag.kb import Encoder, Store


def main():
    totals = []
    records = []

    def group(name, samples):
        count = 0
        for label, expected, actual in samples:
            ok = actual == expected
            records.append(
                {"group": name, "label": label, "expected": expected, "actual": actual, "ok": ok}
            )
            count += int(ok)
        totals.append(
            {
                "name": name,
                "passed": count,
                "total": len(records) - sum(x["total"] for x in totals),
            }
        )

    with tempfile.TemporaryDirectory() as d:
        store = Store(d, Encoder("data/bge"))
        try:
            seed(store)
            db = store.db
            office.init(db)

            def classify(q):
                s = office.select(q, store.encode, store)
                return s[0] if s else "other"

            probes = {
                "attendance": [
                    "看看今日打卡记录",
                    "我今天几点到的",
                    "今天签到时间是什么",
                ],
                "balance": ["年假余额多少", "我能休多少天年假", "我的假期还剩多少天"],
                "policy": [
                    "上班迟到会怎么样",
                    "没赶上班车影响全勤吗",
                    "上班比平时晚了需要说明吗",
                ],
                "repair": ["想申请补卡", "能替我补录考勤吗", "帮我申请补卡"],
                "report": ["请生成问答质量报告", "低分问题有哪些", "分析高频问题"],
                "ticket": ["新建工单", "创建故障工单", "提交工单"],
                "list": ["我的申请", "我的工单列表", "查看申请进度"],
                "onboard": ["请提供入职指南", "新来的第一天做什么", "入职指引"],
                "leave": ["帮我申请明天年假", "申请年假一天", "帮我提交休假"],
                "other": ["你好", "查询工资单", "谁审批仓库权限"],
            }
            group(
                "办公意图 · 语义与规则",
                (
                    (prefix + q, k, classify(prefix + q))
                    for prefix in ["", "你好，", "请问，", "麻烦看下，", "现在，"]
                    for k, qs in probes.items()
                    for q in qs
                ),
            )
            group(
                "检索 · Small 混合 Top 1",
                (
                    (
                        p + q,
                        t + ".md",
                        store.search(p + q, "E001", "hybrid", 1)[0]["name"],
                    )
                    for p in ["", "请问", "我想知道", "麻烦说说", "你好，"]
                    for t, _, a, b in cases
                    for q in [a, b]
                ),
            )
            group(
                "技能参数 · 草稿原因",
                (
                    (
                        str(i),
                        str(i),
                        office.run(
                            store, "E001", "申请补卡，原因：" + str(i), "repair", "规则"
                        )["draft"]["reason"],
                    )
                    for i in range(100)
                ),
            )
            group("上下文 · 截取与预算", ((str(i), True, turn(i)) for i in range(100)))
            group(
                "多步 · 查证与补查",
                (
                    (
                        str(i),
                        True,
                        "policy"
                        in office.run(
                            store, "E001", f"打卡记录{i}怎么办", "attendance", "规则"
                        )["path"],
                    )
                    for i in range(80)
                ),
            )
            group(
                "隔离 · 跨员工提交",
                ((str(i), 404, deny(db, store, i)) for i in range(50)),
            )
            with patch.object(office, "mcp", side_effect=TimeoutError):
                group(
                    "故障注入 · 重试上限",
                    (
                        (
                            str(i),
                            1,
                            office.run(
                                store,
                                "E001",
                                f"申请明天年假，原因：{i}",
                                "leave",
                                "规则",
                            )["path"].count("Retry"),
                        )
                        for i in range(40)
                    ),
                )
            group(
                "记忆 · 同键更新与隔离",
                ((str(i), True, mem(store, i)) for i in range(30)),
            )
        finally:
            store.close()
    for name, data in [("benchmark", totals), ("probes", records)]:
        Path("versions/" + name + ".json").write_text(
            json.dumps(data, ensure_ascii=False, indent=2) + "\n"
        )
    print(totals)


def turn(i):
    s = context(("bench", i))
    for j in range(i + 1):
        remember(s, str(j), "a" * 30)
    t = pack(s, len, 160)
    return len(t) <= 160 and str(i) in t and len(s["recent"]) <= 4


def deny(db, store, i):
    ident = office.run(store, "E001", "故障" + str(i), "ticket", "规则")["draft"]["id"]
    try:
        office.transition(db, "E002", ident, "submit")
    except HTTPException as e:
        return e.status_code
    return 200


def mem(store, i):
    v = "岗位：工程师" + str(i)
    office.note(store, "E001", v)
    return office.recall(store, "E001", v) == [v] and not office.recall(
        store, "E002", v
    )


if __name__ == "__main__":
    main()
