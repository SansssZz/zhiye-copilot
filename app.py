import contextvars
import json
import os
import re
import secrets
import threading
import time
from collections import OrderedDict
from contextlib import asynccontextmanager
from functools import partial
from pathlib import Path
from queue import Queue
from typing import Literal

import jwt
from fastapi import Depends, FastAPI, Header, HTTPException, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field

from corpus import seed
from insights import record, report
from kb import Encoder, Store
from local_model import device, generate
from monitoring import install, request_id
from serving import Engine
from workflow import build

lock = threading.RLock()
secret = secrets.token_bytes(32)
keys = {
    role: os.getenv(role.upper() + "_TOKEN") or secrets.token_urlsafe(18)
    for role in ["admin", "member"]
}
if keys["admin"] == keys["member"]:
    raise RuntimeError("请分别设置两个不同的令牌")
history = OrderedDict()
usage = []


@asynccontextmanager
async def lifespan(app):
    global store, graph, engine
    if os.getenv("KB_M3") == "1" and not os.getenv("KB_PATH", "").endswith("suite-m3"):
        raise RuntimeError("BGE-M3 需要独立的 suite-m3 索引")
    store = Store(
        os.getenv("KB_PATH", "data/v2"),
        Encoder("data/m3" if os.getenv("KB_M3") == "1" else "data/bge"),
        mysql_root=os.getenv("KB_MYSQL_ROOT"),
    )
    seed(store)
    graph = build(store, partial(generate, usage=usage))
    engine = Engine(store, graph, usage)
    history.clear()
    try:
        if os.getenv("KB_WARMUP") == "1":
            print("正在预热 Qwen · " + device() + "，首次加载请稍候", flush=True)
            generate("请回复好", 3)
        yield
    finally:
        store.close()


app = FastAPI(lifespan=lifespan, title="知页 API", version="13")
install(app)


def auth(authorization: str = Header("")):
    for role, key in keys.items():
        if secrets.compare_digest(authorization.encode(), ("Bearer " + key).encode()):
            return role
    if authorization.startswith("Bearer "):
        try:
            claims = jwt.decode(
                authorization[7:],
                secret,
                algorithms=["HS256"],
                issuer="zhiye",
                options={"require": ["sub", "exp", "iat"]},
            )
            if claims["sub"] in keys:
                return claims["sub"]
        except jwt.InvalidTokenError:
            pass
    raise HTTPException(401, "访问令牌无效或已过期")


identity = Depends(auth)


def admin(user=identity):
    if user != "admin":
        raise HTTPException(403, "需要管理员权限")


@app.get("/evaluation")
def evaluation():
    return FileResponse("versions/retrieval.json")


@app.get("/")
def home():
    return FileResponse("studio.html", headers={"Cache-Control": "no-store"})


@app.post("/session")
def session(user=identity):
    now = int(time.time())
    return {
        "access": jwt.encode(
            {"sub": user, "iss": "zhiye", "iat": now, "exp": now + 3600},
            secret,
            algorithm="HS256",
        ),
        "jobs": bool(os.getenv("KB_REDIS")),
    }


@app.post("/jobs/{kind}")
def enqueue(kind: Literal["snapshot", "warehouse"], user=identity):
    import jobs

    if not jobs.client:
        raise HTTPException(503, "请启动完整版")
    with lock:
        return {"id": jobs.submit(store.db, user, kind)}


@app.get("/jobs/{job_id}")
def inspect_job(job_id: str, user=identity):
    import jobs

    if not jobs.client or jobs.client.get("owner:" + job_id) != user.encode():
        raise HTTPException(404)
    task = jobs.queue.AsyncResult(job_id)
    return {"state": task.state, "result": task.result if task.successful() else None}


@app.get("/documents")
def listing(user=identity):
    with lock:
        return [
            dict(r)
            for r in store.db.execute(
                "SELECT name,version,scope FROM docs WHERE active=1 AND (scope='public' OR ?='admin') ORDER BY name",
                (user,),
            )
        ]


@app.post("/documents", dependencies=[Depends(admin)])
def upload(file: UploadFile, scope: Literal["public", "admin"] = "admin"):
    if (
        not file.filename
        or len(file.filename) > 160
        or any(c in file.filename for c in ("/", "\\", "\x00"))
    ):
        raise HTTPException(422, "文件名无效")
    raw = file.file.read(5000001)
    if len(raw) > 5000000:
        raise HTTPException(413, "最大 5 MB")
    with lock:
        try:
            return {"version": store.put(file.filename, raw, scope)}
        except Exception as exc:
            raise HTTPException(422, "导入失败，请检查文件格式、大小与文本层") from exc


@app.delete("/documents/{name}", dependencies=[Depends(admin)])
def remove(name: str):
    with lock, store.db:
        store.delete(name)
    return {"deleted": name}


class Query(BaseModel):
    q: str = Field(min_length=1, max_length=300)
    mode: Literal["dual", "single", "rag", "extract", "auto"] = "auto"
    session: str = Field(default="default", max_length=80)


@app.post("/search")
def search(body: Query, user=identity):
    with lock:
        return store.search(body.q, user, "rerank")


def execute(body, user, emit=lambda _: None):
    start = time.perf_counter()
    with lock:
        key = (user, body.session)
        q = body.q.strip()
        if not q:
            raise HTTPException(422, "请输入问题")
        if (
            key in history
            and q.startswith(("那", "它", "还", "需要多久", "多久", "进度", "状态"))
            and not re.search(r"IT-\d+|工单", q, re.IGNORECASE)
        ):
            q = history[key] + "。追问：" + q
        else:
            history[key] = q
            history.move_to_end(key)
            if len(history) > 512:
                history.popitem(last=False)
        usage.clear()
        try:
            result = engine.run(q, user, body.mode, emit)
        except OSError as exc:
            raise HTTPException(
                503, "本地模型不可用，请检查模型缓存或选择仅查看原文"
            ) from exc
        result["elapsed_ms"] = round((time.perf_counter() - start) * 1000)
        summary = {
            k: result[k]
            for k in (
                "mode",
                "status",
                "steps",
                "attempt",
                "usage",
                "cached",
                "elapsed_ms",
            )
        }
        summary["request_id"] = request_id.get()
        record(store.db, user, result, summary)
        return result


slots = threading.BoundedSemaphore(6)


@app.post("/ask")
def answer(body: Query, user=identity):
    if not slots.acquire(blocking=False):
        raise HTTPException(429, "队列已满，请稍后再试")
    try:
        return execute(body, user)
    finally:
        slots.release()


@app.post("/ask/stream")
def stream(body: Query, user=identity):
    if not slots.acquire(blocking=False):
        raise HTTPException(429, "队列已满，请稍后再试")
    events = Queue()

    def work():
        try:
            result = execute(body, user, lambda event: events.put({"progress": event}))
            events.put({"result": result})
        except HTTPException as exc:
            events.put({"error": exc.detail})
        except Exception:
            import logging

            logging.getLogger(__name__).exception("inference failed")
            events.put({"error": "推理失败，请检查本地服务日志或使用 CPU 模式。"})
        finally:
            slots.release()
            events.put(None)

    context = contextvars.copy_context()
    threading.Thread(target=context.run, args=(work,), daemon=True).start()

    def read():
        yield '{"progress":{"step":"已进入队列"}}\n'
        for event in iter(events.get, None):
            yield json.dumps(event, ensure_ascii=False) + "\n"

    return StreamingResponse(
        read(), media_type="application/x-ndjson", headers={"Cache-Control": "no-store"}
    )


class Analysis(BaseModel):
    q: str = Field(min_length=1, max_length=240)
    limit: Literal[20, 100, 1000] = 100


@app.post("/data/query")
def data_query(body: Analysis, user=identity):
    from jobs import cached_plan
    from nlquery import query

    with lock:
        try:
            plan, attempt = cached_plan(user, body.q, generate)
            from report import describe

            data = query(store.db, user, plan, body.limit)
            return dict(planner=attempt, summary=describe(data), **data)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc


class Collaboration(Query):
    approval: str = Field(default="", max_length=80)


@app.post("/assistant")
def assistant(body: Collaboration, user=identity):
    from agents import memory, pending, supervisor
    from jobs import cached_plan
    from nlquery import query
    from workflow import ticket

    def metrics(q):
        p, n = cached_plan(user, q, generate)
        data = query(store.db, user, p, 100)
        return dict(planner=n, **data)

    def manual(q):
        a = execute(Query(q=q, mode="dual", session=body.session), user)
        return {"answer": a["answer"], "sources": [d["name"] for d in a["docs"]]}

    def lookup(q):
        status, answer = ticket(q, user)
        return {"status": status, "answer": answer}

    with lock:
        k = (user, body.session)
        state = {"question": body.q, "previous": memory.get(k, ""), "gate": True}
        if body.approval:
            old = pending.get(body.approval)
            if not old or old[:2] != (k, body.q) or time.monotonic() > old[2]:
                raise HTTPException(409, "确认已失效")
            state.update(approved=True, plan=old[3], strategy=old[4], results=[])
            del pending[body.approval]
        try:
            a = supervisor(generate, metrics, manual, lookup).invoke(
                state, {"recursion_limit": 45}
            )
            if a["pending"]:
                token = secrets.token_urlsafe(24)
                pending[token] = (
                    k,
                    body.q,
                    time.monotonic() + 300,
                    a["plan"],
                    a["strategy"],
                )
                if len(pending) > 128:
                    pending.popitem(last=False)
                return {
                    "approval": token,
                    "plan": a["plan"],
                    "strategy": a["strategy"],
                    "results": [],
                    "path": a["path"],
                }
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        memory[k] = " ".join(c["question"] for c in a["plan"])
        if len(memory) > 128:
            memory.popitem(last=False)
        return {field: a[field] for field in ("strategy", "results", "path", "answer")}


@app.get("/analytics")
def analytics(limit: int = 100, user=identity):
    if limit not in (20, 100, 1000):
        raise HTTPException(422, "统计范围仅支持 20、100 或 1000")
    with lock:
        return dict(backend=store.backend, **report(store.db, user, limit))


@app.get("/overview")
def overview(user=identity):
    with lock:
        recent = [
            json.loads(x[0])
            for x in store.db.execute(
                (
                    "SELECT r.details FROM run_stats s JOIN runs r ON r.trace=s.trace WHERE s.role_name=? ORDER BY s.seq DESC LIMIT 100"
                    if store.backend == "MySQL"
                    else "SELECT details FROM runs WHERE user=? ORDER BY rowid DESC LIMIT 100"
                ),
                (user,),
            )
        ]
        durations = sorted(r["elapsed_ms"] for r in recent if "elapsed_ms" in r)
        return {
            "role": user,
            "backend": store.backend,
            "device": device(),
            "ocr": Path("data/tools/recognize").exists(),
            "count": len(recent),
            "p50": durations[(len(durations) - 1) // 2] if durations else None,
            "cached": sum(bool(r.get("cached")) for r in recent),
            "refusals": sum(r["status"] == "insufficient" for r in recent),
            "feedback": store.db.execute(
                "SELECT count(*) FROM feedback WHERE user=?", (user,)
            ).fetchone()[0],
        }


@app.get("/versions", dependencies=[Depends(admin)])
def versions():
    with lock:
        return [
            dict(row)
            for row in store.db.execute(
                "SELECT name,version,active,scope FROM docs ORDER BY name,version DESC"
            )
        ]


@app.post("/restore", dependencies=[Depends(admin)])
def restore(name: str, version: int):
    with lock:
        try:
            return {"version": store.restore(name, version)}
        except KeyError as exc:
            raise HTTPException(404, "版本不存在") from exc


@app.get("/traces/{trace_id}")
def trace(trace_id: str, user=identity):
    with lock:
        row = store.db.execute(
            "SELECT details FROM runs WHERE trace=? AND user=?", (trace_id, user)
        ).fetchone()
        if not row:
            raise HTTPException(404)
        return json.loads(row[0])


@app.get("/sources/{chunk_id}")
def source(chunk_id: str, user=identity):
    with lock:
        for row in store.visible(user):
            if row["id"] == chunk_id:
                return row
        raise HTTPException(404)


@app.post("/media/search")
def media_search(body: Query, user=identity):
    with lock:
        return store.search(body.q, user, "dense", 5, media_only=True)


@app.get("/regions/{chunk_id}")
def region(chunk_id: str, user=identity):
    import base64

    from media import render

    with lock:
        row = source(chunk_id, user)
        digest = store.db.execute(
            "SELECT digest FROM docs WHERE name=? AND version=?",
            (row["name"], row["version"]),
        ).fetchone()["digest"]
        data = store.media / (digest + ".json")
        if not data.exists():
            raise HTTPException(404, "此片段没有原图")
        meta = json.loads(data.read_text()).get(row["section"])
        if not meta:
            raise HTTPException(404)
        png = render((store.media / digest).read_bytes(), row["page"], meta["bbox"])
        return dict(**meta, page=row["page"], png=base64.b64encode(png).decode())


@app.post("/regions/{chunk_id}/ask")
def pictorial(chunk_id: str, body: Query, user=identity):
    import base64

    from media import vision

    with lock:
        detail = region(chunk_id, user)
        try:
            return {
                "answer": vision(base64.b64decode(detail["png"]), body.q),
                "page": detail["page"],
                "bbox": detail["bbox"],
            }
        except ValueError as e:
            raise HTTPException(503, str(e)) from e


@app.post("/feedback")
def feedback(trace_id: str, helpful: bool, user=identity):
    with lock, store.db:
        if not store.db.execute(
            "SELECT 1 FROM runs WHERE trace=? AND user=?", (trace_id, user)
        ).fetchone():
            raise HTTPException(404)
        store.db.execute(
            "DELETE FROM feedback WHERE trace=? AND user=?", (trace_id, user)
        )
        store.db.execute(
            "INSERT INTO feedback VALUES(?,?,?)", (trace_id, user, helpful)
        )
    return {"saved": True}


if __name__ == "__main__":
    import uvicorn

    for role, token in keys.items():
        if not os.getenv(role.upper() + "_TOKEN"):
            print("本次本机演示令牌", role, token, flush=True)
    uvicorn.run(
        app,
        host=os.getenv("KB_BIND", "127.0.0.1"),
        port=int(os.getenv("KB_PORT", "8766")),
    )
