"""The Windows shell supplies a one-use process key and owns this loopback server."""

import os
import secrets
import sys
import threading
from pathlib import Path

from fastapi import HTTPException, Request, Response
from fastapi.responses import JSONResponse


def protect(app, key):
    """Desktop shortcut only for a personal, isolated copy of the demo database."""
    if len(key) < 32:
        raise ValueError("Missing desktop key")
    from backend.business import accounts

    app.state.desktop_login = True
    login = next(route.endpoint for route in app.routes if route.path == "/login")

    @app.middleware("http")
    async def restrict(request: Request, call_next):
        header = request.headers.get("X-Zhiye-Desktop", "").encode()
        if not secrets.compare_digest(header, key.encode()):
            return JSONResponse({"detail": "请从知页桌面窗口使用。"}, status_code=403)
        result = await call_next(request)
        result.headers["Cache-Control"] = "no-store"
        result.headers["Referrer-Policy"] = "no-referrer"
        result.headers["Content-Security-Policy"] = (
            "default-src 'self'; connect-src 'self'; frame-ancestors 'none'; "
            "img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; "
            "script-src 'self' 'unsafe-inline'; object-src 'none'; base-uri 'none'"
        )
        return result

    @app.post("/desktop/session/{employee}", include_in_schema=False)
    def local_login(employee: str, request: Request, response: Response):
        accounts.check(request)
        if employee not in ("A001", "E001", "E002", "E003", "E004"):
            raise HTTPException(404)
        try:
            rows = (
                (accounts.folder() / "初始账号.txt")
                .read_text(encoding="utf-8")
                .splitlines()
            )
        except OSError:
            rows = []
        for line in rows[1:]:
            fields = line.split()
            if len(fields) == 3 and fields[1] == employee:
                return login(
                    accounts.Login(employee=employee, password=fields[2]),
                    request,
                    response,
                )
        raise HTTPException(409, "找不到本机演示账号，请用工号和密码登录。")


def prepare():
    from launch import configure

    root = Path(os.environ["ZHIYE_DATA"]).resolve()
    use_model = os.environ.pop("ZHIYE_LOCAL", "0") == "1"
    for name in tuple(os.environ):
        if name.startswith(
            ("KB_", "LANGFUSE_", "OPENAI_", "DEEPSEEK_", "LANGCHAIN_", "LANGSMITH_")
        ) or name in (
            "ZHIYE_LANGFUSE_URL",
            "MEMBER_TOKEN",
            "ADMIN_TOKEN",
            "OTEL_EXPORTER_OTLP_ENDPOINT",
        ):
            os.environ.pop(name, None)
    os.environ.update(
        KB_DESKTOP="1",
        KB_PATH=str(root),
        KB_ACCOUNTS=str(root / "accounts"),
        KB_DEVICE="cpu",
        KB_WARMUP="0",
        TOKENIZERS_PARALLELISM="false",
        HF_HUB_DISABLE_TELEMETRY="1",
        HF_HUB_OFFLINE="1",
        LANGSMITH_TRACING="false",
    )
    configure("local" if use_model else "preview")


def main():
    import uvicorn

    key = os.environ.pop("ZHIYE_KEY")
    prepare()
    from backend.api.app import app

    protect(app, key)

    class DesktopServer(uvicorn.Server):
        async def startup(self, sockets=None):
            await super().startup(sockets)
            if self.started:
                print("READY", self.servers[0].sockets[0].getsockname()[1], flush=True)

    server = DesktopServer(
        uvicorn.Config(
            app,
            host="127.0.0.1",
            port=0,
            proxy_headers=False,
            access_log=False,
            ws="none",
            timeout_graceful_shutdown=2,
        )
    )

    def wait_for_parent():
        sys.stdin.buffer.readline()
        server.should_exit = True
        timer = threading.Timer(6, lambda: os._exit(0))
        timer.daemon = True
        timer.start()

    threading.Thread(target=wait_for_parent, daemon=True).start()
    server.run()


if __name__ == "__main__":
    main()
