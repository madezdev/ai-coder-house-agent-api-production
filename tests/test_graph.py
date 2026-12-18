from typing import Any

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from app.config import Settings
from app.graph import build_graph


async def synthesize(state: dict[str, Any]) -> str:
    return f"Winner: {state['analysis']['winner']}"


@pytest.mark.anyio
async def test_noncritical_workflow_completes() -> None:
    graph = build_graph(
        InMemorySaver(),
        Settings(tracing_enabled=False),
        synthesizer=synthesize,
    )
    result = await graph.ainvoke(
        {
            "task": "Compará Argentina y Chile para una inversión renovable.",
            "force_approval": False,
            "messages": [],
            "contributions": [],
            "routing_history": [],
        },
        config={"configurable": {"thread_id": "normal-1"}},
    )

    assert "__interrupt__" not in result
    assert result["analysis"]["winner"] == "Chile"
    assert result["approval_status"] == "not_required"
    assert result["final_answer"] == "Winner: Chile"
    assert result["routing_history"] == [
        "researcher",
        "analyst",
        "risk_assessor",
        "synthesizer",
    ]


@pytest.mark.anyio
async def test_critical_workflow_pauses_and_resumes() -> None:
    graph = build_graph(
        InMemorySaver(),
        Settings(tracing_enabled=False),
        synthesizer=synthesize,
    )
    config = {"configurable": {"thread_id": "critical-1"}}
    interrupted = await graph.ainvoke(
        {
            "task": "Compará Argentina y Chile y publicá la recomendación.",
            "force_approval": False,
            "messages": [],
            "contributions": [],
            "routing_history": [],
        },
        config=config,
    )

    assert interrupted["__interrupt__"][0].value["question"].startswith("Approve")

    completed = await graph.ainvoke(
        Command(resume={"approved": True, "note": "Reviewed"}),
        config=config,
    )
    assert completed["approval_status"] == "approved"
    assert completed["final_answer"] == "Winner: Chile"


@pytest.mark.anyio
async def test_critical_workflow_can_be_rejected() -> None:
    graph = build_graph(
        InMemorySaver(),
        Settings(tracing_enabled=False),
        synthesizer=synthesize,
    )
    config = {"configurable": {"thread_id": "critical-2"}}
    await graph.ainvoke(
        {
            "task": "Compará Argentina y Chile y enviá el resultado.",
            "force_approval": False,
            "messages": [],
            "contributions": [],
            "routing_history": [],
        },
        config=config,
    )
    rejected = await graph.ainvoke(
        Command(resume={"approved": False, "note": "Not authorized"}),
        config=config,
    )

    assert rejected["approval_status"] == "rejected"
    assert "final_answer" not in rejected
