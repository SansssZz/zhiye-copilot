"""Optional, metadata-only OTLP export. No prompt, response or personal IDs."""

import base64
import os
from functools import lru_cache


@lru_cache
def tracer():
    base = os.getenv("ZHIYE_LANGFUSE_URL", "").rstrip("/")
    if not base:
        return
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    auth = base64.b64encode(
        (
            os.environ["LANGFUSE_PUBLIC_KEY"] + ":" + os.environ["LANGFUSE_SECRET_KEY"]
        ).encode()
    ).decode()
    exporter = OTLPSpanExporter(
        endpoint=base + "/api/public/otel/v1/traces",
        headers={"Authorization": "Basic " + auth},
        timeout=5,
    )
    provider = TracerProvider()
    provider.add_span_processor(BatchSpanProcessor(exporter))
    return provider.get_tracer("zhiye")


def emit(result, state, ms):
    try:
        t = tracer()
        if t:
            with t.start_as_current_span("office.chat") as span:
                span.set_attributes(
                    {
                        "kind": result["kind"],
                        "steps": ",".join(result.get("path", [])),
                        "tokens": state["used"],
                        "calls": state["calls"],
                        "duration_ms": ms,
                    }
                )
    except (ImportError, KeyError, ValueError, RuntimeError):
        import logging

        logging.getLogger(__name__).warning("检查可选 OTLP 依赖和环境变量")
