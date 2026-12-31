"""Single-process /chat burst tests using only temporary employee accounts.

Without --real, compare a simulated legacy critical section with current locking.
With --real, use the actual local generation path; never add an artificial delay.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import secrets
import statistics
import tempfile
import threading
import time
from collections import Counter, OrderedDict
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, nullcontext
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
READ = "我的工号"
GENERATE = "讲个笑话"
DEVICE = "a" * 32


@contextmanager
def isolated(count):
    """One app event loop, independent authenticated cookies, no production data."""
    with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ):
        for name in list(os.environ):
            if name == "KB_DEVICE" and os.environ[name] == "cpu":
                continue
            if name.startswith(("KB_", "ZHIYE_", "LANGFUSE_")) or name in (
                "ADMIN_TOKEN",
                "MEMBER_TOKEN",
            ):
                os.environ.pop(name)
        os.environ.update(
            KB_PATH=tmp,
            KB_ACCOUNTS=tmp,
            KB_RPM="100000",
            HF_HUB_OFFLINE="1",
            HF_HUB_DISABLE_TELEMETRY="1",
        )
        from backend.business import accounts
        from backend.api import app
        from backend.database import jobs
        from backend.api import monitoring

        # Isolate the IP limiter; keep the service's real simultaneous request cap.
        with (
            patch.object(jobs, "client", None),
            patch.object(app.observability, "tracer", return_value=None),
            patch.object(monitoring, "buckets", OrderedDict()),
            TestClient(app.app, raise_server_exceptions=False) as client,
        ):
            if accounts.folder() != Path(tmp) or app.store.backend != "SQLite":
                raise RuntimeError("测试环境未隔离")
            clients = []
            for i in range(count):
                name = f"E{i + 101:03d}"
                pwd = secrets.token_urlsafe(18)
                salt = secrets.token_bytes(16)
                with accounts.database() as db:
                    db.execute(
                        "INSERT INTO staff(id,salt,digest) VALUES(?,?,?)",
                        (name, salt, accounts.derive(pwd, salt)),
                    )
                with app.store.db:
                    app.store.db.execute(
                        "INSERT INTO staff_demo VALUES(?,?,?)", (name, "09:00", i + 1)
                    )
                client.cookies.clear()
                login = client.post(
                    "/login",
                    json={"employee": name, "password": pwd},
                    headers={"X-Zhiye": "1"},
                )
                login.raise_for_status()
                clients.append(
                    (
                        name,
                        {
                            "X-Zhiye": "1",
                            "Cookie": "zhiye15=" + login.cookies["zhiye15"],
                        },
                    )
                )
            client.cookies.clear()
            yield client, clients, app


def body(q=READ, session="shared"):
    # Re-use the same device and session ID between employees on purpose.
    return {
        "q": q,
        "session": session,
        "device": DEVICE,
        "mode": "smart",
        "provider": "local",
        "library": "office",
        "save_history": False,
    }


def request(client, who, q, session):
    name, headers = who
    started = time.perf_counter()
    try:
        res = client.post("/chat", json=body(q, session), headers=headers)
    except httpx.HTTPError as exc:
        return {
            "status": 0,
            "ms": round(1000 * (time.perf_counter() - started), 3),
            "error": type(exc).__name__,
            "ok": False,
        }
    elapsed = round(1000 * (time.perf_counter() - started), 3)
    try:
        data = res.json()
    except ValueError:
        data = {}
    if not isinstance(data, dict):
        data = {}
    usage = data.get("budget", {})
    if not isinstance(usage, dict):
        usage = {}
    text = data.get("answer", "")
    if not isinstance(text, str):
        text = ""
    if q == READ:
        valid = (
            data.get("kind") == "office"
            and data.get("skill") == "employee"
            and re.findall(r"[AE]\d{3}", text) == [name]
            and usage.get("calls") == 0
        )
    else:
        valid = bool(
            data.get("kind") == "talk" and text.strip() and usage.get("calls", 0) > 0
        )
    return {
        "status": res.status_code,
        "ok": res.status_code == 200 and valid,
        "ms": elapsed,
        "session_queue_ms": usage.get("session_queue_ms", 0),
        "control_queue_ms": usage.get("control_queue_ms", 0),
        "model_queue_ms": usage.get("model_queue_ms", 0),
        "model_ms": usage.get("model_ms", 0),
        "calls": usage.get("calls", 0),
        "tokens": usage.get("used", 0),
    }


def delayed(fn, delay_ms, serialized):
    control = threading.Lock()

    def run(query, user, state):
        start = time.perf_counter()
        with control if serialized else nullcontext():
            state["control_queue_ms"] = round((time.perf_counter() - start) * 1000, 3)
            time.sleep(delay_ms / 1000)
            return fn(query, user, state)

    return run


def summarize(rows, duration):
    accepted = [r for r in rows if r["ok"]]

    def percentile(key, p):
        if not accepted:
            return None
        values = sorted(r[key] for r in accepted)
        return round(
            statistics.median(values)
            if p == 50
            else values[math.ceil(len(values) * p / 100) - 1],
            3,
        )

    throttled = sum(r["status"] == 429 for r in rows)
    return {
        "sent": len(rows),
        "success": len(accepted),
        "http_429": throttled,
        "other_failures": len(rows) - len(accepted) - throttled,
        "status_counts": dict(Counter(str(r["status"]) for r in rows)),
        "send_to_finish_s": round(duration, 4),
        "success_per_second": round(len(accepted) / duration, 3),
        "success_p50_ms": percentile("ms", 50),
        "success_p95_ms": percentile("ms", 95),
        "control_queue_p95_ms": percentile("control_queue_ms", 95),
        "session_queue_p95_ms": percentile("session_queue_ms", 95),
        "model_queue_p95_ms": percentile("model_queue_ms", 95),
        "model_p95_ms": percentile("model_ms", 95),
        "successful_calls": sum(r["calls"] for r in accepted),
        "successful_tokens": sum(r["tokens"] for r in accepted),
    }


def measure(client, people, question, rounds, tag):
    duration = 0.0
    measurements = []
    with ThreadPoolExecutor(max_workers=len(people)) as pool:
        for turn in range(rounds):
            started = []
            gate = threading.Barrier(
                len(people) + 1,
                action=lambda started=started: started.append(time.perf_counter()),
                timeout=30,
            )

            def one(person, gate=gate, turn=turn):
                gate.wait()
                return request(client, person, question, f"{tag}-{turn}")

            batch = [pool.submit(one, person) for person in people]
            gate.wait()
            results = [item.result() for item in batch]
            duration += time.perf_counter() - started[0]
            measurements.extend(results)
    return summarize(measurements, duration), measurements


def run(args):
    levels = [1, 2, 4, 8] if args.real else [1, 2, 4, 8, 16, 32]
    rounds = args.rounds or (1 if args.real else 3)
    q = GENERATE if args.real else READ
    variants = (
        ["actual_qwen"] if args.real else ["simulated_global", "current_sessions"]
    )
    result = {
        "environment": "FastAPI TestClient, single app process, temporary SQLite, separate employees",
        "workload": q,
        "provider": "Qwen/Qwen3-1.7B"
        if args.real
        else "fixed delay then employee ID; no generation",
        "control": "No historical checkout. Only the simulated_global variant serializes converse().",
        "rounds": rounds,
        "injected_delay_ms": 0 if args.real else args.delay_ms,
        "ip_rpm": 100000,
        "levels": levels,
        "runs": [],
    }
    with isolated(max(levels)) as (client, people, app):
        if args.real:
            result["model_device"] = app.device()
        warm = request(client, people[0], q, "warmup")
        if not warm["ok"]:
            raise RuntimeError(f"预热未通过，停止测试 {warm}")
        for n in levels:
            for variant in variants:
                active = (
                    nullcontext()
                    if args.real
                    else patch.object(
                        app,
                        "converse",
                        delayed(
                            app.converse, args.delay_ms, variant == "simulated_global"
                        ),
                    )
                )
                with active:
                    summary, rows = measure(
                        client, people[:n], q, rounds, f"{variant}-{n}"
                    )
                result["runs"].append(
                    {"variant": variant, "users": n, **summary, "requests": rows}
                )
                print(variant, n, summary, flush=True)
    out = args.output or ROOT / "versions/v2" / (
        "concurrency-real.json" if args.real else "concurrency-simulated.json"
    )
    out.parent.mkdir(exist_ok=True, parents=True)
    out.write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(out)
    return int(
        any(not row["success"] or row["other_failures"] for row in result["runs"])
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--real", action="store_true", help="本地 Qwen 真实运行，默认每档一轮"
    )
    parser.add_argument("--rounds", type=int, help="每个并发档位的突发请求轮数")
    parser.add_argument(
        "--delay-ms", type=int, default=100, help="仅模拟路径，默认延时 100 毫秒"
    )
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.delay_ms <= 0 or (args.rounds is not None and not 1 <= args.rounds <= 100):
        parser.error("延时需大于 0，轮数为 1 到 100")
    raise SystemExit(run(args))
