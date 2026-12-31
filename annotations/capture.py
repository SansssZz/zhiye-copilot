"""Capture safe, unscored observations for the offline annotation workbook.

From the repository root:
.venv/bin/python -m annotations.capture --out annotations/fixtures/next.json
"""

from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path

from evaluations import eval_tasks as runner

DEFAULT = Path(__file__).parent / "fixtures" / "observations.json"
SUITES = ("dialogues", "holdout")
ACTIONS = {
    "submit": "提交",
    "cancel": "撤销",
    "approve": "批准",
    "reject": "驳回",
    "close": "关闭",
}
STATES = {
    "draft": "草稿",
    "pending": "待审批",
    "approved": "已批准",
    "rejected": "已驳回",
    "closed": "已关闭",
    "cancelled": "已撤销",
}
KINDS = {"leave": "年假", "repair": "补卡", "ticket": "工单"}


def actor_name(actor):
    return "管理员" if actor in ("A001", "admin") else actor


def describe(step):
    who = actor_name(step.get("as", "E001"))
    if "q" in step:
        if step.get("session", 1) != 1:
            who += f"·会话{step['session']}"
        if step.get("mode") == "kb":
            who += "·只读"
        if step.get("lib"):
            who += f"·{step['lib']}模拟库"
        return f"{who} {step['q']}"
    if "inspect" in step:
        return f"{who} 查看申请列表"
    target = f"单{step['ref'] + 1}" if "ref" in step else "最近一单"
    expired = "设置单据过期后" if step.get("expire") else ""
    return f"{who} {expired}{ACTIONS[step['action']]}{target}"


def compact(answer):
    """Keep the authored answer. Only condense long inline policy quotations."""
    lines = answer.splitlines()
    quotes = [s[2:] for s in lines if s.startswith("> ")]
    if not quotes or not any(".md · " in s for s in quotes):
        return " ".join(answer.split())
    # For policy-only answers keep the first source in full. For repeated
    # supplementary quotations show the first sentence of each named source.
    policy_only = lines[-1].startswith("> ")
    excerpts = []
    for quote in quotes:
        if ".md · " in quote:
            if policy_only and not excerpts:
                excerpts.append(quote)
            else:
                excerpts.append(
                    quote.split("。", 1)[0] + ("。" if "。" in quote else "") + "…"
                )
        elif policy_only and len(excerpts) == 1:
            excerpts[0] += quote
    header = next(i for i, line in enumerate(lines) if line.startswith("> "))
    tail = [line for line in lines[header:] if not line.startswith("> ")]
    return " ".join([*lines[:header], *excerpts, *tail])


def describe_response(body, step, alias):
    """Explicit allowlist. Never serialize cookies, raw URLs, profiles or histories."""
    if "detail" in body:
        return body["detail"] if isinstance(body["detail"], str) else "未返回文本详情"
    if "inspect" in step:
        visible = []
        for field in ("applications", "drafts"):
            for record in body.get(field, []):
                status = record.get("state", "draft")
                visible.append(f"{alias(record['id'])} {STATES.get(status, status)}")
        return "可见 " + "、".join(visible) if visible else "申请与草稿列表为空"
    if "action" in step:
        status = body.get("state", "")
        return STATES.get(status, status) or "无状态回执"
    card = body.get("card") or {}
    answer = (body.get("answer") or card.get("answer") or "").strip()
    parts = [compact(answer) or "（空回复）"]
    draft = body.get("draft")
    if draft:
        parts.append(
            f"{alias(draft['id'])} {draft.get('title', '')} {draft.get('day', '')} {draft.get('reason', '')}".strip()
        )
    for i, source in enumerate(card.get("sources") or card.get("docs") or [], 1):
        if isinstance(source, dict):
            excerpt = (source.get("quote") or source.get("text") or "").strip()
            if "\n\n" in excerpt:
                excerpt = excerpt.split("\n\n", 1)[0] + "…"
            parts.append(f"[{i}] {source.get('name', '未命名')} {excerpt}".rstrip())
    return "\n".join(parts)


class Observer:
    """Pass through the original TestClient without replaying any requests."""

    def __init__(self, client, db):
        self.client = client
        self.cookies = client.cookies
        self.db = db
        self.start = {}
        self.bodies = []
        self.ids = {}

    def alias(self, ident):
        return self.ids.setdefault(ident, f"单{len(self.ids) + 1}")

    def request(self, method, *args, **kwargs):
        if not self.bodies:
            self.start = runner.balances(self.db)
        response = method(*args, **kwargs)
        self.bodies.append(response)
        return response

    def post(self, *args, **kwargs):
        return self.request(self.client.post, *args, **kwargs)

    def get(self, *args, **kwargs):
        return self.request(self.client.get, *args, **kwargs)

    def render(self, case, steps):
        queries, replies = [], []
        if case.get("fault"):
            queries.append(
                "模拟日历持续超时" if case["fault"] == "timeout" else "模拟日历首次超时"
            )
        for i, step in enumerate(case["steps"], 1):
            queries.append(f"{i}. {describe(step)}")
            if i > len(steps):
                replies.append(f"{i}. 未执行（回放提前结束）")
                continue
            if i > len(self.bodies):
                replies.append(f"{i}. 未收到 HTTP 响应")
                continue
            response = self.bodies[i - 1]
            reply = describe_response(response.json(), step, self.alias)
            for ident, label in self.ids.items():
                reply = reply.replace(ident, label)
            calls = [
                f"{call['tool']} {call.get('date') or ''}".strip()
                for call in steps[i - 1].get("mcp", [])
            ]
            if calls:
                reply += "\nMCP " + "、".join(calls)
            replies.append(f"{i}. [{response.status_code}] {reply}")
        records = []
        for ident, (who, kind, status, values) in runner.applications(self.db).items():
            records.append(
                f"{self.alias(ident)} {actor_name(who)} {KINDS.get(kind, kind)} {STATES.get(status, status)} "
                f"{values.get('day', '')} {values.get('reason', '')}".strip()
            )
        end = runner.balances(self.db)
        users = {
            "admin" if s.get("as") == "A001" else s.get("as", "E001")
            for s in case["steps"]
        }
        users.discard("admin")
        users.update(k for k, value in end.items() if value != self.start.get(k))
        if not users:
            users.add("admin")
        balance = "、".join(
            f"{actor_name(k)} {self.start.get(k, '?')}→{end.get(k, '?')}"
            for k in sorted(users)
        )
        return {
            "prompt": "\n".join(queries),
            "observed": "\n".join(replies),
            "state": "\n".join(
                (sorted(records) or ["无单据"]) + [f"年假（天） {balance}"]
            ),
        }


def capture():
    suites = runner.check_data()
    result = {
        "meta": {
            "captured_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "clock": runner.day(0),
            "source_sha256": {
                name: runner.digest(runner.DATA / f"{name}.jsonl") for name in SUITES
            },
            "runner_sha256": runner.digest(Path(runner.__file__)),
            "capture_sha256": runner.digest(Path(__file__)),
            "app_sha256": runner.fingerprints(),
            "generation": "Qwen3-1.7B",
            "embedding": "small",
            "tools": "本地 MCP，保留原测试的故障注入",
            "format": "模拟单号改用单1、单2等别名。独立段落以空格合并，长制度引文节选用…标记。",
            "scope": "已公开的模拟场景回放，跨语种资料为虚构测试片段。仅供人工复核，不是新盲测。",
        }
    }
    for name in SUITES:
        result[name] = {}
        with runner.isolated("local", "small", public=name == "dialogues") as env:
            from backend.models import local_model

            result["meta"]["device"] = local_model.device()
            client, db, logins, office = env
            for case in suites[name]:
                observer = Observer(client, db)
                row = runner.run_case((observer, db, logins, office), case, "local")
                result[name][case["id"]] = observer.render(case, row["steps"])
                print(case["id"], "已记录", len(observer.bodies), "步", flush=True)
    return result


def main():
    parser = argparse.ArgumentParser(
        description="用本机模型串行回放两组公开场景，保留人工观察记录。"
    )
    parser.add_argument(
        "--out", type=Path, default=DEFAULT, help="新建的 JSON 输出路径，拒绝覆盖"
    )
    args = parser.parse_args()
    if Path.cwd().resolve() != runner.ROOT:
        parser.error("请在知页项目根目录运行")
    if args.out.exists() or args.out.suffix != ".json":
        parser.error("请用 --out 指定未使用的 .json 文件名，不覆盖原回放")
    payload = json.dumps(capture(), ensure_ascii=False, indent=2)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("x", encoding="utf-8") as output:
        print(payload, file=output)
    print("已保存", args.out)


if __name__ == "__main__":
    main()
