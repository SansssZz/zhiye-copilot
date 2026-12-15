import logging
import os
import time
import uuid
from collections import OrderedDict, deque
from contextvars import ContextVar

from fastapi.responses import JSONResponse, Response
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest
from redis import RedisError

request_id = ContextVar("request_id", default="")
hits = Counter("kb_requests", "HTTP responses", ["route", "status"])
duration = Histogram("kb_seconds", "HTTP time to response headers", ["route"])
buckets = OrderedDict()


def install(app):
    @app.get("/metrics", include_in_schema=False)
    def metrics():
        return Response(
            generate_latest(), headers={"Content-Type": CONTENT_TYPE_LATEST}
        )

    @app.get("/health")
    def health():
        return {"status": "up"}

    @app.middleware("http")
    async def observe(request, call_next):
        start = time.monotonic()
        rid = uuid.uuid4().hex
        request_id.set(rid)
        ip = request.client.host if request.client else "local"
        blocked = False
        if request.method in ("POST", "DELETE"):
            bucket = buckets.setdefault(ip, deque())
            buckets.move_to_end(ip)
            if len(buckets) > 2048:
                buckets.popitem(last=False)
            while bucket and start - bucket[0] >= 60:
                bucket.popleft()
            blocked = len(bucket) >= int(os.getenv("KB_RPM", "120"))
            if not blocked:
                bucket.append(start)
        try:
            if blocked:
                response = JSONResponse(
                    {"detail": "请求频繁，请稍后重试"},
                    429,
                    headers={"Retry-After": "60"},
                )
            else:
                response = await call_next(request)
        except RedisError:
            response = JSONResponse({"detail": "队列不可用，可继续同步查询"}, 503)
        finally:
            path = getattr(request.scope.get("route"), "path", "other")
            elapsed = time.monotonic() - start
            status = response.status_code if "response" in locals() else 500
            hits.labels(path, status).inc()
            duration.labels(path).observe(elapsed)
            logging.getLogger("uvicorn.error").info(
                "request=%s route=%s status=%d ms=%.1f",
                rid,
                path,
                status,
                elapsed * 1000,
            )
        response.headers["X-Request-ID"] = rid
        return response
