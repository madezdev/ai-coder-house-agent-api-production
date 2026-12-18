from unittest.mock import Mock

from app.config import Settings
from app.observability import configure_observability


def test_instrumentation_targets_langgraph_instead_of_http(monkeypatch) -> None:
    provider = Mock()
    register = Mock(return_value=provider)
    instrumentor = Mock()
    monkeypatch.setattr("app.observability.register", register)
    monkeypatch.setattr("app.observability.LangChainInstrumentor", lambda: instrumentor)
    settings = Settings(tracing_enabled=True)

    observability = configure_observability(settings)

    register.assert_called_once_with(
        project_name=settings.phoenix_project_name,
        endpoint=settings.phoenix_collector_endpoint,
        auto_instrument=False,
    )
    instrumentor.instrument.assert_called_once_with(tracer_provider=provider)
    assert observability.tracer is provider.get_tracer.return_value
