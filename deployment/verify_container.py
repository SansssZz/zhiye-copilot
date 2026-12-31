"""Exercise the API inside a disposable full-stack Compose project. No model download."""

from contextlib import closing
import argparse
import os
from pathlib import Path
import time
import uuid
import httpx


def request(client, target, payload=None, expected=200):
    reply = client.get(target) if payload is None else client.post(target, json=payload)
    if reply.status_code != expected:
        raise RuntimeError(f"{target}: {reply.status_code}, expected {expected}")
    return reply.json()


def login(employee):
    entries = Path("data/db/full/初始账号.txt").read_text(encoding="utf-8").splitlines()
    pwd = next(line.split()[-1] for line in entries if f"  {employee}  " in line)
    client = httpx.Client(
        base_url="http://127.0.0.1:8766",
        headers={"X-Zhiye": "1"},
        trust_env=False,
        timeout=120,
    )
    request(client, "/login", {"employee": employee, "password": pwd})
    return client


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["fresh", "degraded", "restart"])
    args = parser.parse_args()
    if (
        os.environ.get("KB_PATH") != "data/db/full"
        or os.environ.get("KB_DEMO_TEST") != "temporary"
        or not __debug__
    ):
        raise SystemExit(
            "Use only in a disposable full Compose environment with KB_DEMO_TEST=temporary"
        )
    with closing(login("E004")) as emp, closing(login("A001")) as admin:
        ready = request(emp, "/ready")
        assert ready["database"] == "MySQL" and ready["queue"] == (
            "degraded" if args.mode == "degraded" else "up"
        ), ready
        assert len(request(emp, "/documents")) >= 20
        assert request(emp, "/search", {"q": "申请仓库权限由谁审批？"})
        case = {"device": uuid.uuid4().hex, "session": "probe", "save_history": True}
        rows = request(emp, "/office")
        if args.mode != "fresh":
            assert any(a["state"] == "approved" for a in rows["applications"])
            assert request(emp, "/chat", dict(case, q="你好"))["answer"]
            print(
                "PASS", args.mode, ready, "login, search, approval persisted and chat"
            )
            return
        assert (
            not rows["applications"]
            and not rows["drafts"]
            and not request(admin, "/office")["applications"]
        ), "Need empty test database"
        request(emp, "/chat", dict(case, q="帮我申请昨天补卡"))
        request(emp, "/chat", dict(case, q="地铁延误"))
        drafts = request(emp, "/office")["drafts"]
        assert len(drafts) == 1 and drafts[0]["reason"] == "地铁延误"
        route = "/office/applications/" + drafts[0]["id"] + "/"
        for _ in range(2):
            assert request(emp, route + "submit", {})["state"] == "pending"
        request(emp, route + "approve", {}, 403)
        assert request(admin, route + "approve", {})["state"] == "approved"
        assert len(request(emp, "/office")["applications"]) == 1
        print(
            "PASS login, search, draft, duplicate submit, denial, approval", flush=True
        )
        jid = request(emp, "/jobs/snapshot", {})["id"]
        for _ in range(90):
            job = request(emp, "/jobs/" + jid)
            if job["state"] in ("SUCCESS", "FAILURE"):
                break
            time.sleep(1)
        assert job["state"] == "SUCCESS", job["state"]
        print("PASS Redis and Celery snapshot", flush=True)


if __name__ == "__main__":
    main()
