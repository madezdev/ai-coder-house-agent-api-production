from dataclasses import dataclass
from typing import Any

from openinference.instrumentation.langchain import LangChainInstrumentor
from opentelemetry import trace
from opentelemetry.trace import Tracer
from phoenix.otel import register

from app.config import Settings


@dataclass(slots=True)
class Observability:
    tracer: Tracer
    provider: Any | None = None

    def shutdown(self) -> None:
        if self.provider is not None:
            self.provider.force_flush()
            self.provider.shutdown()


def configure_observability(settings: Settings) -> Observability:
    if not settings.tracing_enabled:
        return Observability(tracer=trace.get_tracer(settings.phoenix_project_name))

    provider = register(
        project_name=settings.phoenix_project_name,
        endpoint=settings.phoenix_collector_endpoint,
        auto_instrument=False,
    )
    # Instrument graph execution without counting HTTP polling as separate runs.
    LangChainInstrumentor().instrument(tracer_provider=provider)
    return Observability(
        tracer=provider.get_tracer(settings.phoenix_project_name),
        provider=provider,
    )
