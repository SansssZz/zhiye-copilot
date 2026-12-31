"""Compile model-selected reporting intents into a closed, parameterized SQL subset."""

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, ValidationError


class Intent(BaseModel):
    model_config = ConfigDict(extra="forbid")
    metric: Literal[
        "requests",
        "latency",
        "cache",
        "tokens",
        "helpful",
        "refs",
        "refusals",
        "unknown",
    ]
    group: Literal["mode", "day", "status", "document"] = "mode"


METRICS = {
    "requests": ("请求量", "次", "COUNT(*)"),
    "latency": (
        "平均模型请求耗时",
        "ms",
        "ROUND(AVG(CASE WHEN cached=0 AND calls>0 THEN elapsed_ms END),1)",
    ),
    "cache": ("缓存命中率", "%", "ROUND(100.0*AVG(cached),1)"),
    "tokens": ("模型用量", "tokens", "SUM(tokens)"),
    "helpful": ("已评价中有帮助", "%", "ROUND(100.0*AVG(f.helpful),1)"),
    "refs": ("文档引用量", "次", "COUNT(DISTINCT r.trace)"),
    "refusals": (
        "证据不足次数",
        "次",
        "SUM(CASE WHEN outcome='insufficient' THEN 1 ELSE 0 END)",
    ),
}
GROUPS = {
    "mode": "r.mode",
    "day": "DATE(r.created_at)",
    "status": "r.outcome",
    "document": "d.name",
}
TERMS = {
    "refs": "引用|最常用的文档",
    "latency": "耗时|延迟|响应时间|最慢|速度",
    "tokens": "token|令牌消耗",
    "cache": "缓存",
    "helpful": "满意|好评|有帮助",
    "refusals": "拒答|证据不足",
    "requests": "请求|调用量|问答量|访问量|提问次数",
}


def understand(q, generate):
    if re.search(
        r"删除|清空|修改|密码|明细|手机号|邮箱|上周|上月|昨天|今天|本周|本月|最近\s*\d+\s*天",
        q,
    ):
        raise ValueError("仅支持当前角色的最近 N 次请求聚合，请通过范围菜单选择。")
    prompt = (
        """将问题映射为一个查询计划。只输出 JSON。metric 只能选 requests请求量 latency平均耗时 tokens用量 cache缓存命中率 helpful好评率 refs引用量 refusals拒答数 unknown其他。group 只能选 mode模式(默认) day按日期 status状态 document文档(只用于refs)。
例：最慢的模式 → {"metric":"latency","group":"mode"}
引用最多的资料 → {"metric":"refs","group":"document"}
问题："""
        + q
    )
    hints = [m for m, term in TERMS.items() if re.search(term, q, re.IGNORECASE)]
    if len(set(hints) - {"requests"}) > 1:
        raise ValueError("一次请选择一个指标。")
    for i in range(2 if generate is not None else 0):
        try:
            text = generate(prompt, 64).strip()
            intent = Intent.model_validate_json(text)
            if intent.metric == "unknown":
                break
            if hints and intent.metric != hints[0]:
                raise ValueError
            if intent.metric == "refs":
                intent.group = "document"
            elif intent.group == "document":
                raise ValueError
            return intent, i + 1
        except (ValidationError, ValueError):
            prompt += "\n上一次计划格式或指标不符，请重选并仅返回 JSON。"
    if hints:
        return Intent(
            metric=hints[0],
            group="document"
            if hints[0] == "refs"
            else "day"
            if re.search("每天|每日|日期|按天", q)
            else "status"
            if "状态" in q
            else "mode",
        ), 0
    raise ValueError(
        "未识别指标。请询问请求量、平均耗时、用量、缓存命中率、好评率、引用或拒答次数。"
    )


def query(db, user, intent, n):
    if intent.metric not in METRICS or n not in (20, 100, 1000):
        raise ValueError("查询范围无效")
    label, unit, expr = METRICS[intent.metric]
    group = GROUPS[intent.group]
    args = [user, n]
    join = ""
    if intent.metric == "refs":
        group = "d.name"
        join = """JOIN citations c ON c.trace=r.trace JOIN chunks k ON k.id=c.chunk_id
        JOIN docs d ON d.name=k.name AND d.version=k.version
        WHERE d.active=1 AND (d.scope='public' OR ?='admin')"""
        args.append(user)
    elif intent.group == "document":
        raise ValueError("文档维度仅支持引用量")
    elif intent.metric == "helpful":
        join = "LEFT JOIN feedback f ON f.trace=r.trace AND f.user=r.role_name"
    sql = f"""WITH recent AS (
 SELECT * FROM run_stats WHERE role_name=? ORDER BY seq DESC LIMIT ?
)
SELECT {group} AS category, {expr} AS amount
FROM recent r {join}
GROUP BY {group}
HAVING {expr} IS NOT NULL
ORDER BY amount DESC, category LIMIT 30"""
    rows = [
        {"category": str(x["category"]), "amount": float(x["amount"])}
        for x in db.execute(sql, tuple(args))
    ]
    return {
        "label": label,
        "unit": unit,
        "plan": intent.model_dump(),
        "sql": sql,
        "rows": rows,
        "limit": n,
    }
