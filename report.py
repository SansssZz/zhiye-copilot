"""Deterministic narrative derived only from the SQL result."""

NAMES = {
    "auto": "智能分流",
    "rag": "直接问答",
    "dual": "双角色核验",
    "single": "单角色",
    "extract": "原文预览",
}


def describe(data):
    rows = data["rows"]
    if not rows:
        return "暂无匹配记录。请先进行问答或提交反馈。"

    def show(r):
        name = r["category"]
        if data["plan"]["group"] == "mode":
            name = NAMES.get(name, name)
        return f"{name} {r['amount']:g} {data['unit']}"

    note = f"按{data['label']}降序，首项为 {show(rows[0])}。"
    if len(rows) > 1:
        note += f"显示的 {len(rows)} 组中，末项为 {show(rows[-1])}。"
    return note + {
        "latency": "仅含实际调用模型且未命中缓存的请求。",
        "helpful": "分母只包含已评价的请求。",
        "refs": "仅统计当前可见版本，同一回答按文档去重。",
    }.get(data["plan"]["metric"], "")
