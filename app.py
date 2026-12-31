"""Local single-process learning service. No cloud provider or employee credentials."""

import os
import secrets
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request, HTTPException
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware
from pydantic import BaseModel, Field

from kb import Store, Encoder
from office import Office

ROOT = Path(__file__).resolve().parent


class Message(BaseModel):
    text: str = Field(min_length=1, max_length=320)
    confirm: str = Field(default="", max_length=32)


def create_app(folder, local=False, *, desktop_key=None):
    @asynccontextmanager
    async def lifespan(app):
        folder.mkdir(exist_ok=True, parents=True)
        generate = None
        if local:
            import local_model

            local_model.load()
            generate = local_model.generate
        store = Store(
            folder, Encoder(os.environ.get("ZHIYE_BGE", "data/bge")) if local else None
        )
        try:
            for p in sorted((ROOT / "policies").glob("*.md")):
                store.put(p.name, p.read_bytes())
            office = Office(folder, store, generate)
            app.state.office = office
            try:
                yield
            finally:
                office.close()
        finally:
            store.close()

    app = FastAPI(lifespan=lifespan, title="知页 Core")
    app.add_middleware(
        TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "testserver"]
    )

    if desktop_key:
        @app.middleware("http")
        async def desktop_only(request, call_next):
            from fastapi.responses import Response
            key = request.headers.get("x-zhiye-desktop", "")
            if not secrets.compare_digest(key.encode(), desktop_key.encode()):
                return Response(status_code=403)
            response = await call_next(request)
            response.headers["Cache-Control"] = "no-store"
            response.headers["X-Frame-Options"] = "DENY"
            return response

    @app.get("/api/info")
    def info():
        return dict(local=local)

    @app.post("/api/chat")
    def chat(m: Message, request: Request):
        from fastapi.responses import JSONResponse

        origin = request.headers.get("origin")
        if origin and origin != str(request.base_url).rstrip("/"):
            raise HTTPException(403)
        if not m.text.strip():
            raise HTTPException(422)
        user = "desktop" if desktop_key else request.cookies.get("zy_session") or secrets.token_hex(24)
        result = request.app.state.office.run(user, m.text, m.confirm)
        response = JSONResponse(result)
        response.set_cookie("zy_session", user, httponly=True, samesite="strict")
        return response

    if os.getenv("ZHIYE_METRICS") == "1":
        from extensions.metrics import enable

        enable(app)
    app.mount("/", StaticFiles(directory=ROOT / "site", html=True), name="web")
    return app


app = create_app(
    Path(os.getenv("ZHIYE_DATA", "data/core")), os.getenv("ZHIYE_LOCAL") == "1"
)

if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=int(os.getenv("ZHIYE_PORT", "8767")))
