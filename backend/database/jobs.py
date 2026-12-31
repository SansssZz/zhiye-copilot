import hashlib
import json
import logging
import os
import uuid

from celery import Celery
from redis import Redis, RedisError

from backend.tools.nlquery import Intent, understand

url = os.getenv("KB_REDIS")
client = (
    Redis.from_url(url, socket_timeout=1, socket_connect_timeout=0.6) if url else None
)
queue = Celery("zhiye", broker=url, backend=url)
queue.conf.update(
    result_expires=3600,
    worker_prefetch_multiplier=1,
    task_track_started=True,
    accept_content=["json"],
    broker_connection_timeout=3,
)


def cached_plan(role, q, llm):
    key = "plan:v1:" + role + ":" + hashlib.sha256(q.encode()).hexdigest()
    if client:
        try:
            hit = client.get(key)
            if hit:
                return Intent.model_validate_json(hit), -1
        except (RedisError, ValueError):
            pass
    intent, n = understand(q, llm)
    if client and n > 0:
        try:
            client.setex(key, 900, intent.model_dump_json())
        except RedisError:
            pass
    return intent, n


@queue.task(
    autoretry_for=(TimeoutError, ConnectionError, RedisError),
    retry_backoff=True,
    max_retries=2,
)
def batch(rows, kind):
    logging.getLogger(__name__).info(
        "job=%s request=%s",
        batch.request.id,
        (batch.request.headers or {}).get("kb_request"),
    )
    if kind == "warehouse":
        from experiments.warehouse import transform

        return transform(rows)
    return {
        "kind": "snapshot",
        "count": len(rows),
        "tokens": sum(r["tokens"] for r in rows),
        "refusals": sum(r["outcome"] == "insufficient" for r in rows),
        "calls": sum(r["calls"] for r in rows),
    }


def submit(db, role, kind):
    rows = [
        dict(r)
        for r in db.execute(
            """SELECT seq,mode,outcome,cached,elapsed_ms,calls,tokens,created_at FROM run_stats WHERE role_name=? ORDER BY seq DESC LIMIT 10000""",
            (role,),
        )
    ]
    for row in rows:
        row["created_at"] = str(row["created_at"])
    fingerprint = hashlib.sha256(
        json.dumps([role, kind, rows], sort_keys=True).encode()
    ).hexdigest()
    key = "submit:" + fingerprint
    task_id = uuid.uuid4().hex
    with client.lock("guard:" + key, timeout=30, blocking_timeout=3):
        existing = client.get(key)
        if existing and queue.AsyncResult(existing.decode()).state != "FAILURE":
            return existing.decode()
        client.setex("owner:" + task_id, 3600, role)
        from backend.api.monitoring import request_id

        batch.apply_async(
            args=[rows, kind],
            task_id=task_id,
            retry=False,
            headers={"kb_request": request_id.get()},
        )
        client.setex(key, 300, task_id)
        return task_id
