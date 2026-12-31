from prometheus_client import Counter, Histogram, generate_latest, CollectorRegistry
from fastapi import Response
from time import perf_counter


def enable(app):
    registry = CollectorRegistry()
    total = Counter(
        "zhiye_requests", "Completed local chat requests", ["status"], registry=registry
    )
    latency = Histogram("zhiye_chat_seconds", "Local chat duration", registry=registry)

    @app.middleware("http")
    async def measure(request, call_next):
        if request.url.path != "/api/chat":
            return await call_next(request)
        start = perf_counter()
        code = 500
        try:
            response = await call_next(request)
            code = response.status_code
            return response
        finally:
            total.labels(str(code)).inc()
            latency.observe(perf_counter() - start)

    @app.get("/metrics", include_in_schema=False)
    def metrics():
        return Response(
            generate_latest(registry), media_type="text/plain; version=0.0.4"
        )
