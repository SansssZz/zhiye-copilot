"""Local judge calibration on fictional records. No calls to remote providers."""

import json
from pathlib import Path

from corpus import cases
from local_model import generate


def main():
    items = []
    for i, (title, fact, q, _) in enumerate(cases):
        for expected, answer in [("yes", fact), ("no", cases[(i + 1) % len(cases)][1])]:
            reply = (
                generate(
                    f"给定材料：{fact}。问题：{q}。待评答案：{answer}。判断答案是否有材料支持且切题。仅返回yes或no。",
                    5,
                )
                .strip()
                .lower()
            )
            items.append(
                {
                    "doc": title,
                    "q": q,
                    "answer": answer,
                    "expected": expected,
                    "judge": reply,
                    "matched": reply == expected,
                }
            )
    Path("versions/judge.json").write_text(
        json.dumps(items, ensure_ascii=False, indent=2) + "\n"
    )
    print(sum(x["matched"] for x in items), len(items))


if __name__ == "__main__":
    main()
