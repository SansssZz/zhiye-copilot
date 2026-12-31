"""V29–30. Local-only, state-based regression runner. See docs/agent-evaluation.md."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import tempfile
import time
import uuid
from collections import Counter
from contextlib import ExitStack, contextmanager
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "evals"
SUITES = {"development": 20, "dialogues": 40, "holdout": 30}
# Synthetic examples for deterministic integration, not facts about these companies.
FIXTURES = {
    "gitlab": {
        "onboarding.md": "Onboarding: the new staff security training course code is LAB-72.",
        "equipment.md": "Device Desk: to request a laptop, complete form DEV-31.",
        "visitor.md": "The Visitor Pass must be picked up at building 19.",
        "archive.md": "Archive retention is 47 days before deletion.",
    },
    "github": {
        "临时访问.md": "仓库临时访问权限有效期为 17 天，申请时填写 REP-8 表格。"
    },
    "tidb": {"备份时间.md": "夜间自动备份在 22:40 开始。"},
}


class FixedDate(date):
    @classmethod
    def today(cls):
        return cls(2027, 1, 4)


def day(offset):
    return (FixedDate.today() + timedelta(days=offset)).isoformat()


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load(name):
    return [
        json.loads(row)
        for row in (DATA / f"{name}.jsonl").read_text(encoding="utf-8").splitlines()
        if row.strip()
    ]


def validate(suites):
    ids, groups, prompts = set(), set(), {}
    for split, cases in suites.items():
        for case in cases:
            ident = case["id"]
            group = case["group"]
            if not group or ident in ids or group in groups:
                raise ValueError(f"Duplicate case or family {ident}")
            ids.add(ident)
            groups.add(group)
            steps = case["steps"]
            q = re.sub(r"[\W_]+", "", steps[0]["q"].casefold())
            if not q or q in prompts and prompts[q] != split:
                raise ValueError(f"Cross-split first user turn {ident}")
            prompts[q] = split
            for step in steps:
                if sum(k in step for k in ("q", "action", "inspect")) != 1:
                    raise ValueError(f"Invalid step in {ident}")
                if "q" in step and not set(step).intersection(
                    {"k", "skill", "tools", "contains", "forbid", "source"}
                ):
                    raise ValueError(f"Missing oracle in {ident}")
                if "action" in step and (step.get("status", 200) == 200) != (
                    "state" in step
                ):
                    raise ValueError(f"Missing transition oracle in {ident}")


def check_data():
    manifest = {
        filename: sha
        for sha, filename in (
            s.split() for s in (DATA / "splits.sha256").read_text().splitlines()
        )
    }
    suites = {name: load(name) for name in SUITES}
    for name, size in SUITES.items():
        file = f"evals/{name}.jsonl"
        if digest(ROOT / file) != manifest[file] or len(suites[name]) != size:
            raise ValueError(f"Frozen suite changed: {name}")
    validate(suites)
    return suites


@contextmanager
def isolated(mode, embedding="small", public=False):
    from fastapi.testclient import TestClient

    with tempfile.TemporaryDirectory(prefix="zhiye-eval-") as tmp, ExitStack() as stack:
        path = Path(tmp).resolve() / ("suite-m3" if embedding == "m3" else "suite")
        clean = {
            k: v
            for k, v in os.environ.items()
            if not k.startswith(("KB_", "LANGFUSE_", "DEEPSEEK_", "OPENAI_", "ZHIYE_"))
        }
        clean.update(
            KB_PATH=str(path),
            KB_ACCOUNTS=str(path),
            KB_GROUNDED="1",
            KB_PROFILE="local",
            KB_RPM="10000",
            HF_HUB_OFFLINE="1",
            TOKENIZERS_PARALLELISM="false",
            HF_HUB_DISABLE_TELEMETRY="1",
        )
        if embedding == "m3":
            clean.update(KB_M3="1")
        stack.enter_context(patch.dict(os.environ, clean, clear=True))
        from backend.api import app
        from backend.tools import connectors
        from backend.models import local_model
        from backend.business import office

        stack.enter_context(patch.object(office, "date", FixedDate))
        stack.enter_context(patch.object(connectors, "available", return_value=[]))
        stack.enter_context(
            patch.object(connectors, "cloud", side_effect=RuntimeError("offline"))
        )
        if mode == "fast":
            # Skip model-dependent paths, never manufacture a correct answer.
            def blocked(*args, **kwargs):
                raise NeedsLocalModel

            for module in [app, local_model]:
                stack.enter_context(patch.object(module, "generate", blocked))
            stack.enter_context(patch.object(app, "count_tokens", len))
        with TestClient(app.app) as client:
            client.headers.update({"X-Zhiye": "1"})
            db = app.store.db
            check_sqlite(db, path)
            if public:
                for key, files in FIXTURES.items():
                    section = app.get_library(key)
                    check_sqlite(section.db, path)
                    for name, text in files.items():
                        section.put(name, text.encode())
            logins = {}
            for row in (path / "初始账号.txt").read_text().splitlines()[1:]:
                _, actor, password = row.split()
                client.cookies.clear()
                client.post(
                    "/login", json={"employee": actor, "password": password}
                ).raise_for_status()
                logins[actor] = dict(client.cookies)
            yield client, db, logins, office


class NeedsLocalModel(Exception):
    pass


def check_sqlite(db, path):
    filename = db.execute("PRAGMA database_list").fetchone()[2]
    if not filename or not Path(filename).resolve().is_relative_to(path):
        raise RuntimeError("Refusing to use a non-temporary database")


def balances(db):
    return {r[0]: r[1] for r in db.execute("SELECT owner,balance FROM staff_demo")}


def applications(db):
    return {
        r["id"]: (r["owner"], r["kind"], r["state"], json.loads(r["body"]))
        for r in db.execute("SELECT * FROM applications")
    }


def verify_reply(step, reply):
    card = reply.get("card") or {}
    answer = reply.get("answer") or card.get("answer", "")
    errors = []
    if not answer.strip():
        errors.append("empty_answer")
    if "k" in step and reply.get("kind") not in step["k"].split("|"):
        errors.append("route")
    if "skill" in step and step["skill"] != reply.get("skill"):
        errors.append("skill")
    for field in ["contains", "also"]:
        if field in step and not re.search(step[field], answer, re.IGNORECASE):
            errors.append("content")
    if "forbid" in step and re.search(step["forbid"], answer, re.IGNORECASE):
        errors.append("forbidden_content")
    if "reply" in step:
        # Original policy quotations retain the source language. Check authored prose.
        prose = "\n".join(
            line for line in answer.splitlines() if not line.startswith("> ")
        )
        cjk = len(re.findall(r"[\u4e00-\u9fff]", prose))
        if (
            step["reply"] == "zh"
            and not cjk
            or step["reply"] == "en"
            and (cjk or not re.search("[a-z]{3}", prose, re.IGNORECASE))
        ):
            errors.append("language")
    if not set(step.get("tools", [])).issubset(reply.get("path", [])):
        errors.append("tool_path")
    if "source" in step:
        refs = card.get("sources") or card.get("docs") or []
        docs = [
            ref
            for ref in refs
            if isinstance(ref, dict) and ref.get("name") == step["source"]
        ]
        if not any(
            step["evidence"] in (r.get("quote") or r.get("text") or "") for r in docs
        ):
            errors.append("citation")
        # When a numbered inline citation exists it must point at a relevant excerpt.
        if step.get("lib"):
            cited = {int(x) for x in re.findall(r"\[(\d+)\]", answer)}
            if cited and (
                not all(1 <= i <= len(refs) for i in cited)
                or not any(refs[i - 1] in docs for i in cited)
            ):
                errors.append("citation_index")
    if reply.get("budget", {}).get("used", 0) > reply.get("budget", {}).get(
        "limit", 10**8
    ):
        errors.append("token_budget")
    return errors


class Oracle:
    """Track expected state independently of the response, across every action."""

    def __init__(self, initial):
        self.balance = initial.copy()
        self.expected = {}
        self.ids = []

    def check(self, step, body, db, actor):
        errors = []
        owner = "admin" if actor == "A001" else actor
        before = self.ids[step.get("ref", -1)] if self.ids else None
        if "inspect" in step:
            matches = [
                r
                for key in ("applications", "drafts")
                for r in body.get(key, [])
                if r["id"] == before
            ]
            actual = matches[0].get("state", "draft") if matches else "hidden"
            if actual != step["inspect"]:
                errors.append("visibility")
        if step.get("replace") or step.get("cancel") or "state" in step:
            who, kind, old, params = self.expected[before]
            target = step.get("state", "cancelled")
            if target == "approved" and kind == "leave" and old != "approved":
                self.balance[who] -= 1
            self.expected[before] = (who, kind, target, params)
            if "state" in step and body.get("state") != target:
                errors.append("acknowledgement")
        if "q" in step:
            draft = body.get("draft") or {}
            if "draft" in step:
                offset, reason = step["draft"]
                args = {"day": day(offset), "reason": reason}
                ident = draft.get("id")
                if not ident or ident in self.expected:
                    errors.append("draft_id")
                else:
                    self.expected[ident] = (owner, step["skill"], "draft", args)
                    self.ids.append(ident)
                if any(draft.get(k) != v for k, v in args.items()):
                    errors.append("draft_parameters")
            elif draft:
                errors.append("unrequested_draft")
        actual = applications(db)
        if set(actual) != set(self.expected):
            errors.append(
                "unexpected_write"
                if set(actual) - set(self.expected)
                else "missing_record"
            )
        for ident in actual.keys() & self.expected.keys():
            who, kind, state, args = self.expected[ident]
            user, k, s, values = actual[ident]
            if (user, k, s) != (who, kind, state):
                errors.append("wrong_state")
            if any(values.get(key) != v for key, v in args.items()):
                errors.append("db_parameters")
        if balances(db) != self.balance:
            errors.append("balance")
        return errors


def run_case(env, case, mode):
    client, db, logins, office = env
    # Reset only the disposable database, including same-day claims.
    check_sqlite(db, Path(os.environ["KB_PATH"]).resolve())
    with db:
        db.execute("DELETE FROM application_days")
        db.execute("DELETE FROM applications")
        db.execute("DELETE FROM staff_demo")
    office.init(db)
    if "balance" in case:
        with db:
            db.execute(
                "UPDATE staff_demo SET balance=? WHERE owner='E001'", (case["balance"],)
            )
    oracle = Oracle(balances(db))
    device = uuid.uuid4().hex
    calls = []
    actual_mcp = office.mcp

    def probe(name, args):
        calls.append((name, args.get("day")))
        if (
            case.get("fault") == "timeout"
            or case.get("fault") == "once"
            and len(calls) == 1
        ):
            raise TimeoutError("simulated")
        if mode == "fast":
            if name != "calendar":
                raise ValueError("unconfigured fixture")
            when = date.fromisoformat(args["day"])
            return {
                "day": args["day"],
                "weekday": "周" + "一二三四五六日"[when.weekday()],
            }
        result = actual_mcp(name, args)
        if name == "calendar":
            when = date.fromisoformat(args["day"])
            weekday = "周" + "一二三四五六日"[when.weekday()]
            if result.get("day") != args["day"] or result.get("weekday") != weekday:
                row["errors"].append("mcp_output")
        return result

    row = {
        "id": case["id"],
        "language": case.get("lang", "zh"),
        "steps": [],
        "result": "pass",
        "errors": [],
    }
    if case.get("fault"):
        row["fault"] = case["fault"]
    start = time.perf_counter()
    with patch.object(office, "mcp", probe):
        for step in case["steps"]:
            actor = step.get("as", "E001")
            client.cookies.clear()
            client.cookies.update(logins[actor])
            errors = row["errors"]
            detail = {
                "op": step.get("action", "inspect" if "inspect" in step else "chat")
            }
            row["steps"].append(detail)
            begin = time.perf_counter()
            n = len(calls)
            try:
                if "q" in step:
                    response = client.post(
                        "/chat",
                        json={
                            "device": device,
                            "q": step["q"],
                            "session": f"{device}-{step.get('session', 1)}",
                            "provider": "local",
                            "mode": step.get("mode", "smart"),
                            "library": step.get("lib", "office"),
                        },
                    )
                elif "action" in step:
                    ident = oracle.ids[step.get("ref", -1)]
                    if step.get("expire"):
                        with db:
                            db.execute(
                                "UPDATE applications SET expires=0 WHERE id=?", (ident,)
                            )
                    response = client.post(
                        "/office/applications/" + ident + "/" + step["action"]
                    )
                else:
                    response = client.get("/office")
                body = response.json()
                detail["http"] = response.status_code
                if response.status_code != step.get("status", 200):
                    errors.append("http_status")
                if "q" in step:
                    budget = body.get("budget", {})
                    detail.update(
                        kind=body.get("kind"),
                        skill=body.get("skill"),
                        path=body.get("path", []),
                        calls=budget.get("calls", 0),
                        tokens=budget.get("used", 0),
                    )
                    errors.extend(verify_reply(step, body))
                    if "skill" in step:
                        detail["skill_ok"] = body.get("skill") == step["skill"]
                if "calendar" in step:
                    expected = [("calendar", day(step["calendar"]))] * step.get(
                        "attempts", 1
                    )
                    if calls[n:] != expected:
                        errors.append("mcp_parameters")
                if len(calls) > n:
                    detail["mcp"] = [{"tool": k, "date": v} for k, v in calls[n:]]
                errors.extend(oracle.check(step, body, db, actor))
                if "draft" in step or "calendar" in step:
                    detail["parameters_ok"] = not set(errors).intersection(
                        {
                            "mcp_parameters",
                            "draft_id",
                            "draft_parameters",
                            "db_parameters",
                            "missing_record",
                        }
                    )
            except NeedsLocalModel:
                row["result"] = "needs_local"
                # A skipped generation must not hide an unrequested write.
                if (
                    applications(db) != oracle.expected
                    or balances(db) != oracle.balance
                ):
                    errors.append("unexpected_write")
            except Exception as exc:  # noqa: BLE001 - keep the suite running, redact exception text
                errors.append("exception:" + type(exc).__name__)
            detail["ms"] = round((time.perf_counter() - begin) * 1000, 1)
            if errors:
                row.update(result="fail", first_failure=len(row["steps"]))
            if row["result"] != "pass":
                break
    row["ms"] = round((time.perf_counter() - start) * 1000, 1)
    row["final_states"] = sorted(r[2] for r in applications(db).values())
    row["errors"] = sorted(set(row["errors"]))
    return row


def summary(rows):
    def count(metric):
        actual = [
            step[metric] for row in rows for step in row["steps"] if metric in step
        ]
        return {"pass": sum(actual), "checked": len(actual)}

    elapsed = sorted(r["ms"] for r in rows if r["result"] != "needs_local")
    return {
        "tasks": len(rows),
        **{
            s: sum(r["result"] == s for r in rows)
            for s in ["pass", "fail", "needs_local"]
        },
        "skill_selection": count("skill_ok"),
        "arguments": count("parameters_ok"),
        "p95_ms": elapsed[math.ceil(len(elapsed) * 0.95) - 1] if elapsed else None,
        "model_calls": sum(s.get("calls", 0) for r in rows for s in r["steps"]),
        "tokens": sum(s.get("tokens", 0) for r in rows for s in r["steps"]),
        "unexpected_db_changes": sum(
            bool(set(r["errors"]) & {"wrong_state", "unexpected_write", "balance"})
            for r in rows
        ),
        "recovery": {
            "pass": sum(
                r["result"] == "pass" and r.get("fault") == "once" for r in rows
            ),
            "checked": sum(r.get("fault") == "once" for r in rows),
        },
        "failed_checks": dict(Counter(e for r in rows for e in r["errors"])),
    }


def fingerprints():
    return {
        p: digest(ROOT / p)
        for p in (
            "backend/api/app.py",
            "backend/business/office.py",
            "backend/business/office_forms.py",
            "backend/business/office_intent.py",
            "backend/business/skills.json",
            "backend/rag/kb.py",
            "backend/rag/kb_rank.py",
            "backend/rag/kb_vectors.py",
            "backend/rag/retrieval.py",
            "backend/agents/serving.py",
            "backend/agents/runtime_v2.py",
            "backend/tools/office_mcp.py",
            "backend/memory/dialogue.py",
            "backend/api/workspace_api.py",
            "backend/rag/libraries.py",
            "backend/rag/corpus.py",
            "backend/models/local_model.py",
            "backend/rag/rag_evidence.py",
            "backend/rag/evidence_checks.py",
            "backend/rag/kb_parents.py",
            "backend/agents/workflow.py",
            "backend/tools/connectors.py",
        )
        if (ROOT / p).is_file()
    }


def save_report(name, mode, embedding, rows, folder, snapshot=None):
    result = summary(rows)
    info = {
        "suite": name,
        "mode": mode,
        "evidence_policy": "grounded",
        "clock": day(0),
        "embedding": embedding,
        "generation": "Qwen3-1.7B" if mode == "local" else "blocked",
        "tools": "local MCP" if mode == "local" else "calendar fixture",
        "source": "AI-authored diagnostic; not independently annotated",
        "sha256": digest(DATA / f"{name}.jsonl"),
        "runner_sha256": digest(Path(__file__)),
        "app_sha256": snapshot or fingerprints(),
        "summary": result,
        "cases": rows,
    }
    folder.mkdir(parents=True, exist_ok=True)
    basename = folder / f"{name}-{mode}-{embedding}"
    basename.with_suffix(".json").write_text(
        json.dumps(info, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    lines = [
        f"# 知页 · {name} · {mode} · {embedding}",
        "",
        "AI 拟题，未经过独立人工验收。业务日期固定为 2027-01-04。测试账户与业务库均为临时数据。",
        "快速模式禁用生成模型并模拟日历。needs_local 必须另行复测。"
        if mode == "fast"
        else "本地模型与真实 MCP。显式故障测试除外。",
        "公开资料场景使用自拟测试夹具。内容核对仅依据规则与引用片段，不代表完整语义评分。",
        "",
        f"共 {len(rows)} 项，通过 {result['pass']} 项，未通过 {result['fail']} 项，需本地模型复测 {result['needs_local']} 项。",
        f"本次模型调用 {result['model_calls']} 次，接口记录 {result['tokens']} tokens。任务 P95 为 {result['p95_ms']} ms，包含失败的短流程，不含跳过项。",
        "",
        f"技能选择命中 {result['skill_selection']['pass']}/{result['skill_selection']['checked']}。参数核对 {result['arguments']['pass']}/{result['arguments']['checked']}。仅统计实际到达且已标注的步骤。",
        "",
        "|任务|语种|结果|首个失败步骤|检查项|耗时 ms|",
        "|---|---|---|---|---|---:|",
    ]
    for row in rows:
        lines.append(
            f"|{row['id']}|{row['language']}|{row['result']}|{row.get('first_failure', '')}|{', '.join(row['errors'])}|{row['ms']}|"
        )
    basename.with_suffix(".md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", choices=(*SUITES, "check"), default="development")
    parser.add_argument("--mode", choices=("fast", "local"), default="fast")
    parser.add_argument("--embedding", choices=("small", "m3"), default="small")
    parser.add_argument("--out", type=Path, default=ROOT / "data" / "task-evals")
    args = parser.parse_args()
    suites = check_data()
    if args.suite == "check":
        print("Checked fixture integrity, counts and split overlap only", SUITES)
        return 0
    if args.suite == "holdout" and args.mode != "local":
        parser.error(
            "Run the candidate split only in local mode with a frozen configuration"
        )
    if Path.cwd().resolve() != ROOT:
        parser.error("Run from the repository root")
    snapshot = fingerprints()
    with isolated(args.mode, args.embedding, args.suite == "dialogues") as env:
        rows = []
        for case in suites[args.suite]:
            row = run_case(env, case, args.mode)
            rows.append(row)
            print(row["id"], row["result"], row["errors"], flush=True)
    result = save_report(
        args.suite, args.mode, args.embedding, rows, args.out, snapshot
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return int(bool(result["fail"] or result["needs_local"]))


if __name__ == "__main__":
    raise SystemExit(main())
