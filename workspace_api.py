import json
import time
import uuid
from typing import Literal

from fastapi import HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

import connectors
import office


class Note(BaseModel):
    text: str = Field(min_length=2, max_length=120)


def save(db, user, body, result, state, start):
    card = result.get("card", {})
    metadata = {
        "path": result.get("path", []),
        "budget": state,
        "strategy": result.get("strategy", "本地"),
        "kind": result["kind"],
        "trace": card.get("trace_id"),
        "ms": round((time.perf_counter() - start) * 1000),
    }
    result["ms"] = metadata["ms"]
    if (
        body.save_history
        and "记忆" not in body.q
        and not body.q.startswith("记住")
        and not result.get("approval")
    ):
        with db:
            db.execute(
                "DELETE FROM conversations WHERE owner=? AND created<?",
                (user, int(time.time()) - 30 * 86400),
            )
            db.execute(
                "INSERT INTO conversations VALUES(?,?,?,?,?,?,?)",
                (
                    uuid.uuid4().hex,
                    user,
                    body.session,
                    body.q,
                    (result.get("answer") or card.get("answer", ""))[:4000],
                    json.dumps(metadata, ensure_ascii=False),
                    int(time.time()),
                ),
            )


def install(app, get, identity, lock):
    @app.get("/classic")
    def classic():
        return FileResponse("studio.html")

    @app.get("/workspace.js")
    def js():
        return FileResponse(
            "web/dist/workspace.js",
            media_type="application/javascript",
            headers={"Cache-Control": "no-cache"},
        )

    @app.get("/workspace.css")
    def css():
        return FileResponse("web/style.css", media_type="text/css")

    @app.get("/office")
    def home(user=identity):
        with lock:
            db = get().db
            return {
                "admin": user == "admin",
                "models": ["local"]
                + (connectors.available() if user == "admin" else []),
                "skills": office.skills,
                "applications": office.applications(db, user),
                "history": office.rows(
                    db,
                    "SELECT * FROM conversations WHERE owner=? AND created>? ORDER BY created DESC LIMIT 100",
                    (user, int(time.time()) - 30 * 86400),
                ),
                "notes": office.rows(
                    db,
                    "SELECT * FROM notes WHERE owner=? AND expires>?",
                    (user, int(time.time())),
                ),
            }

    @app.get("/office/tools")
    def tools(user=identity):
        try:
            return connectors.mcp()
        except Exception as exc:
            raise HTTPException(503, "MCP 暂不可用") from exc

    @app.post("/office/applications/{ident}/{action}")
    def update(
        ident: str,
        action: Literal["submit", "cancel", "approve", "reject", "close"],
        user=identity,
    ):
        with lock:
            return office.transition(get().db, user, ident, action)

    @app.post("/office/notes")
    def add(body: Note, user=identity):
        with lock:
            return {"id": office.note(get(), user, body.text)}

    @app.delete("/office/notes/{ident}")
    def remove(ident: str, user=identity):
        with lock:
            office.discard(get(), user, ident)
        return {"ok": True}

    @app.delete("/office/history")
    def clear(user=identity):
        with lock, get().db as db:
            db.execute("DELETE FROM conversations WHERE owner=?", (user,))
        return {"ok": True}

    @app.get("/office/benchmark")
    def benchmark(user=identity):
        return FileResponse("versions/benchmark.json")


def cache_turn(user, body, result=None):
    """Only cache short sessions for people who elected to save history."""
    import hashlib

    from redis import RedisError

    from dialogue import context, threads
    from jobs import client

    if client is None:
        return
    sid = hashlib.sha256((body.device + ":" + body.session).encode()).hexdigest()
    key = user, sid
    name = "office:turns:" + user + ":" + sid
    try:
        if body.q.strip() == "清除记忆" or not body.save_history:
            client.delete(name)
        elif result is None and key not in threads:
            raw = client.get(name)
            if raw:
                data = json.loads(raw)
                state = context(key)
                state["recent"].extend(data.pop("recent"))
                state.update(data)
        elif result and key in threads:
            t = threads[key]
            client.setex(
                name,
                1800,
                json.dumps({**t, "recent": list(t["recent"])}, ensure_ascii=False),
            )
    except RedisError:
        return
