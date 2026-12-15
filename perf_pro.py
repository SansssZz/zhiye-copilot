"""Only ephemeral services and generated, non-personal records."""

import csv
import json
import secrets
import statistics
import subprocess
import tempfile
import time
from pathlib import Path

import httpx

from mysql_local import connection
from stack import managed, services


def median(fn, n=20):
    times = []
    for _ in range(n):
        t = time.perf_counter()
        fn()
        times.append((time.perf_counter() - t) * 1000)
    return round(statistics.median(times), 3)


def run(env):
    output = {}
    with connection(env["KB_MYSQL_ROOT"]) as db, db.cursor() as cur:
        cur.execute(
            "CREATE TABLE sample(seq INT PRIMARY KEY, role_name VARCHAR(16), elapsed_ms INT)"
        )
        cur.executemany(
            "INSERT INTO sample VALUES (%s,%s,%s)",
            [(i, "admin" if i % 100 == 0 else "member", i % 20) for i in range(50000)],
        )
        sql = "SELECT seq,elapsed_ms FROM sample WHERE role_name='admin' ORDER BY seq DESC LIMIT 100"
        for stage in ["before", "after"]:
            cur.execute("EXPLAIN " + sql)
            output[stage] = {
                "plan": dict(zip([c[0] for c in cur.description], cur.fetchone())),
                "median_ms": median(lambda: cur.execute(sql)),
            }
            if stage == "before":
                cur.execute("CREATE INDEX idx_role_seq ON sample(role_name,seq)")
    env.update(
        KB_PORT="18777",
        MEMBER_TOKEN=secrets.token_hex(),
        ADMIN_TOKEN=secrets.token_hex(),
    )
    with (
        managed([".venv/bin/python", "app.py"], env) as proc,
        httpx.Client(
            base_url="http://127.0.0.1:18777",
            headers={"Authorization": "Bearer " + env["MEMBER_TOKEN"]},
            timeout=90,
            trust_env=False,
        ) as client,
    ):
        for _ in range(150):
            if proc.poll() != None:
                raise RuntimeError("startup")
            try:
                if client.get("/health").is_success:
                    break
            except httpx.ConnectError:
                time.sleep(1)

        def query():
            return (
                client.post("/data/query", json={"q": "按模式统计请求量"})
                .raise_for_status()
                .json()["planner"]
            )

        for i in range(2):
            t = time.perf_counter()
            planner = query()
            print("planner", planner, flush=True)
            if planner > 0:
                break
        assert planner > 0
        output["cold_ms"] = round((time.perf_counter() - t) * 1000, 2)
        assert query() == -1
        output["cached_median_ms"] = median(query)
        ids = [
            client.post("/jobs/snapshot").raise_for_status().json()["id"]
            for i in range(2)
        ]
        assert ids[0] == ids[1]
        output["idempotent"] = True
        subprocess.run(
            [
                "data/lab/bin/locust",
                "--headless",
                "--host",
                "http://127.0.0.1:18777",
                "-u",
                "10",
                "-r",
                "5",
                "-t",
                "15s",
                "--csv",
                "data/readers",
                "--only-summary",
            ],
            env=env,
            check=True,
        )
        with open("data/readers_stats.csv") as file:
            output["load"] = next(csv.DictReader(file))
        assert (
            int(output["load"]["Request Count"]) > 0
            and int(output["load"]["Failure Count"]) == 0
        )
        assert "kb_requests_total" in client.get("/metrics").text
        Path("versions/performance.json").write_text(
            json.dumps(output, indent=2, default=str)
        )


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(dir="/tmp") as d, services(d) as env:
        run(env)
