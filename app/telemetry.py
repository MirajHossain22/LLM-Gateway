"""OpenTelemetry tracing. A no-op unless OTEL_ENABLED=true."""
from __future__ import annotations

import logging

from opentelemetry import trace

tracer = trace.get_tracer("llm-gateway")
log = logging.getLogger("llm_gateway")


def setup_tracing(enabled: bool, endpoint: str, service_name: str) -> None:
    if not enabled:
        return
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    provider = TracerProvider(resource=Resource.create({"service.name": service_name}))
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=endpoint.rstrip("/") + "/v1/traces")))
    trace.set_tracer_provider(provider)
    log.info("OpenTelemetry tracing enabled -> %s", endpoint)
