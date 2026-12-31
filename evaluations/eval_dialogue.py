"""Offline end-to-end smoke evaluation, isolated from user databases."""

import json
import os
import tempfile
from pathlib import Path

from fastapi.testclient import TestClient

cases = [
    ("你好", "social", "知页"),
    ("我想看上个月的工资单", "unsupported", "薪资系统"),
    ("帮我提交请假申请", "clarify", "单日年假"),
    ("帮我分析一下", "clarify", "工单"),
    ("你能做什么？", "social", "查制度"),
    ("请查询工单 IT-101", "tools", "等待"),
    ("进度呢", "tools", "等待"),
    ("查询工单 IT-102", "tools", "可访问"),
    ("工单 IT-101 下一步怎么办", "tools", "等待"),
    ("讲个笑话", "talk", ""),
    ("再短一点", "talk", ""),
    ("帮我润色这句话：周五见", "talk", ""),
    ("谁审批仓库访问？", "knowledge", "仓库负责人", "deep"),
    ("IT-101", "clarify", "切换", "kb"),
    ("记住简洁回答", "memory", "已保存"),
    ("查看记忆", "memory", "简洁回答"),
    ("清除记忆", "memory", "已清除"),
    ("查看记忆", "memory", "还没有"),
]


def main():
    for k in ["KB_MYSQL_ROOT", "KB_REDIS", "KB_M3", "KB_WARMUP"]:
        os.environ.pop(k, None)
    with tempfile.TemporaryDirectory() as d:
        os.environ.update(KB_PATH=d, HF_HUB_OFFLINE="1")
        from backend.api import app

        results = []
        with TestClient(app.app) as client:
            session = "one"
            for q, expected, contains, *mode in cases:
                if q == "查看记忆":
                    session = "two"
                resp = client.post(
                    "/chat",
                    json={
                        "session": session,
                        "device": "a" * 32,
                        "q": q,
                        "mode": mode[0] if mode else "smart",
                    },
                    headers={"Authorization": "Bearer " + app.keys["member"]},
                )
                resp.raise_for_status()
                a = resp.json()
                answer = a.get("answer") or a.get("card", {}).get("answer", "")
                path = a.get("path", [])
                b = a["budget"]
                ok = bool(
                    a["kind"] == expected
                    and answer
                    and contains in answer
                    and b["used"] <= b["limit"]
                )
                if "下一步" in q:
                    ok &= (
                        "FollowUp" in path
                        and "Knowledge" in path
                        and bool(a["results"][-1]["output"].get("sources"))
                    )
                if q == "讲个笑话":
                    prior = answer
                if q == "再短一点":
                    ok &= len(answer) < len(prior) and "暂时没能" not in answer
                    ok &= b.get("history_tokens", 0) > 0
                if q == "查询工单 IT-102":
                    ok &= "FollowUp" not in path
                results.append(
                    {
                        "q": q,
                        "expected": expected,
                        "kind": a["kind"],
                        "passed": ok,
                        "budget": b,
                        "path": path,
                    }
                )
                print(q, ok, answer[:80], flush=True)
        Path("versions/chat-eval.json").write_text(
            json.dumps(results, ensure_ascii=False, indent=2) + "\n"
        )
        return int(not all(r["passed"] for r in results))


if __name__ == "__main__":
    raise SystemExit(main())
