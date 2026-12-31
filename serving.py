import re
from rag_evidence import evidence_pool, extract


def plan(q):
    if "追问：" in q:
        return [q]
    parts = [
        s.strip()
        for s in re.split(
            r"[？?；;\n]+|[，,]\s*(?:还有|另外|同时|以及|还需要|以及请问)", q
        )
        if s.strip()
    ]
    return parts if len(parts) > 1 else [q]


def one(store, q, generate):
    options, reason = evidence_pool(store, "member", q)
    if not options:
        selected = []
    elif generate is None:
        # A non-generative preview: show matching excerpts, never pretend to be Qwen.
        selected = options[:2]
    else:
        selected = extract(q, options, generate)
    if selected:
        fresh = {
            d["id"]: d for d in store.parent_context([d for d, _ in selected], "member")
        }
        if not all(
            d["id"] in fresh
            and fresh[d["id"]]["version"] == d["version"]
            and quote in fresh[d["id"]]["text"]
            for d, quote in selected
        ):
            selected, reason = [], "changed"
    docs = {d["id"]: d for d, _ in selected}
    claims = [
        dict(source_id=d["id"], version=d["version"], quote=text)
        for d, text in selected
    ]
    if not claims and reason == "ready":
        reason = "no_valid_selection"
    hint = {
        "missing_model": "请补充设备型号，再核对对应条款。",
        "changed": "文档已更新，请重新查询。",
        "conflict": "条款中的数值不一致，请补充适用条件或向负责人核实。",
    }.get(reason, "当前资料不足，请补充制度名称或向负责人核实。")
    return dict(
        question=q,
        answer="\n".join(text for _, text in selected) or hint,
        status="ok" if selected else "insufficient",
        sources=list(docs),
        claims=claims,
        reason=reason,
    ), docs


def answer(store, q, generate=None):
    questions = plan(q)
    if len(questions) > 4:
        return dict(
            q=q, status="clarify", answer="请每次最多问四个问题。", parts=[], docs=[]
        )
    parts, docs = [], {}
    for task in questions:
        part, sources = one(store, task, generate)
        parts.append(part)
        docs.update(sources)
    states = {part["status"] for part in parts}
    return dict(
        q=q,
        mode="grounded" if generate else "preview",
        cached=False,
        status=parts[0]["status"] if len(states) == 1 else "partial",
        answer="\n".join(part["answer"] for part in parts),
        parts=parts,
        docs=list(docs.values()),
    )
