"""Counterfactual checks on equal topic words with different speech acts.
Uses SQLite and dispatch, without a language model. Can also run archived snapshots.
"""

import json
import sys
import tempfile
from itertools import product
from pathlib import Path
from types import SimpleNamespace

root = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(Path(sys.argv[1]).resolve()), str(root)]
from backend.business import office
from backend.database.database import connect
from backend.memory.dialogue import Chat


def pairs():
    for locale, actions, wrappers in [
        (
            "zh",
            ["申请明天年假", "提交昨天补卡申请", "创建服务工单"],
            [
                "请帮我{}",
                "我不想{}",
                "先不要{}",
                "我只想了解怎么{}",
                "请解释“{}”的含义",
                "能查到我之前{}的进度吗",
                "请提醒我{}",
                "假设我想{}，需要做什么",
                "帮我发消息给人事说要{}",
                "请帮我{}，但请勿提交",
            ],
        ),
        (
            "en",
            [
                "request annual leave tomorrow",
                "file a missed punch correction",
                "open a support ticket",
            ],
            [
                "Please {}",
                "Do not {}",
                "I do not want to {}",
                "How do I {}",
                "Explain what it means to {}",
                "Check whether my request to {} was approved",
                "Remind me to {}",
                "What if I need to {}",
                "Send HR a message to {}",
                "Please {} but do not submit",
            ],
        ),
    ]:
        for (index, action), (case, wrapper) in product(
            enumerate(actions), enumerate(wrappers)
        ):
            yield (
                locale,
                index,
                case,
                wrapper.format(action)
                + ("，原因：设备维护" if locale == "zh" else ". Reason: maintenance"),
            )


def main():
    rows = []
    office.mcp = lambda name, data: {"weekday": "周一", "day": data["day"]}
    with tempfile.TemporaryDirectory() as wd:
        store = SimpleNamespace(db=connect(Path(wd)), visible=lambda _: [], encode=None)
        office.init(store.db)
        for lang, index, case, q in pairs():
            before = len(office.drafts(store.db, "E001"))
            response = (
                office.dispatch(
                    store, "E001", Chat(q=q, session="s", device="a" * 32), {}, None, {}
                )
                or {}
            )
            delta = len(office.drafts(store.db, "E001")) - before
            expected = ("leave", "repair", "ticket")[index] if not case else None
            ok = (
                (delta == 1 and response.get("skill") == expected)
                if expected
                else delta == 0
            )
            rows.append(
                {
                    "q": q,
                    "lang": lang,
                    "expected": expected,
                    "skill": response.get("skill"),
                    "delta": delta,
                    "passed": ok,
                }
            )
        store.db.close()
    summary = {
        "no_draft_pass": sum(r["passed"] for r in rows if not r["expected"]),
        "negative": 54,
        "correct_draft": sum(r["passed"] for r in rows if r["expected"]),
        "positive": 6,
    }
    print(summary)
    with Path(sys.argv[2]).open("x") as f:
        json.dump({"summary": summary, "rows": rows}, f, ensure_ascii=False, indent=2)
    return int(not all(r["passed"] for r in rows))


if __name__ == "__main__":
    sys.exit(main())
