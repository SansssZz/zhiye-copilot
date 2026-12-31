"""Request orchestration. Short cache locks never span model calls."""

import re
import threading
import uuid
from collections import OrderedDict

from backend.agents.workflow import ask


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


def trim_sources(result):
    if result["status"] == "insufficient":
        result["docs"] = []
    if result["status"] != "ok" or len(result["docs"]) < 2:
        return

    # Remove redundant passages only when the first covers every supported bigram.
    def grams(text):
        clean = re.sub(r"\W", "", text.lower())
        return {clean[i : i + 2] for i in range(len(clean) - 1)}

    claims = grams(result["answer"])
    matches = [claims & grams(d["text"]) for d in result["docs"]]
    best = max(range(len(matches)), key=lambda i: len(matches[i]))
    if len(matches[best]) >= 2 and set.union(*matches) == matches[best]:
        result["docs"] = [result["docs"][best]]


class Engine:
    def __init__(self, store, graph, usage):
        self.store = store
        self.graph = graph
        self.usage = usage
        self.cache = OrderedDict()
        self._cache_lock = threading.RLock()
        self.rev = store.revision

    def run(self, q, user, mode, emit=lambda _: None):
        with self._cache_lock:
            revision = self.store.revision
            if self.rev != self.store.revision:
                self.rev = self.store.revision
                self.cache.clear()
            key = (user, q, mode)
            self.usage.clear()
            rid = uuid.uuid4().hex
            if key in self.cache:
                self.cache.move_to_end(key)
                return dict(
                    self.cache[key],
                    steps=[{"step": "命中本地缓存", "ms": 0}],
                    trace_id=rid,
                    usage=[],
                    cached=True,
                    attempt=0,
                )
        tasks = plan(q) if mode in ("auto", "grounded") else [q]
        if len(tasks) > 4:
            return {
                "q": q,
                "mode": mode,
                "status": "clarify",
                "answer": "请将问题拆成最多四项。",
                "steps": [],
                "docs": [],
                "parts": [],
                "usage": [],
                "attempt": 0,
                "trace_id": rid,
                "cached": False,
            }
        steps = []
        docs = {}
        parts = []
        attempts = 0

        def record(step):
            steps.append(step)
            emit(step)

        if mode == "auto":
            record({"step": f"规划 {len(tasks)} 项查询", "ms": 0})
        for i, task in enumerate(tasks, 1):
            selected = mode
            if mode == "auto":
                selected = (
                    "dual"
                    if len(tasks) > 1
                    or re.search("比较|冲突|分别|区别|核实|综合|对比|追问", task)
                    else "rag"
                )
            emit(
                {
                    "step": f"处理第 {i} 项 · "
                    + {
                        "grounded": "原句核验",
                        "dual": "双角色核验",
                        "rag": "直接问答",
                        "extract": "原文",
                        "single": "单角色",
                    }[selected]
                }
            )
            out = ask(self.graph, task, user, selected, record)
            if selected != "grounded":
                trim_sources(out)
            for d in out["docs"]:
                docs[d["id"]] = d
            parts.append(
                {
                    "question": task,
                    "answer": out["answer"],
                    "status": out["status"],
                    "sources": [d["id"] for d in out["docs"]],
                }
            )
            if selected == "grounded":
                parts[-1].update(
                    claims=out.get("claims", []), reason=out.get("reason", "")
                )
            attempts += out["attempt"]
        statuses = {p["status"] for p in parts}
        result = {
            "q": q,
            "user": user,
            "mode": mode,
            "trace_id": rid,
            "cached": False,
            "parts": parts,
            "docs": list(docs.values()),
            "steps": steps,
            "usage": self.usage.copy(),
            "attempt": attempts,
            "status": parts[0]["status"] if len(statuses) == 1 else "partial",
            "answer": "\n".join(p["answer"] for p in parts),
        }
        if (
            result["status"] == "ok"
            and docs
            and not re.search(r"工单|IT-\d+", q, re.IGNORECASE)
        ):
            with self._cache_lock:
                if revision == self.store.revision:
                    self.cache[key] = result
                    if len(self.cache) > 128:
                        self.cache.popitem(last=False)
        return result
