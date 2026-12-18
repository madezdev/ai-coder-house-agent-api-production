import json
import re
from collections.abc import Awaitable, Callable
from typing import Any, Literal, Protocol

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from app.config import Settings
from app.models import ApprovalDecision
from app.state import AgentState
from app.tools import compare_markets, search_knowledge_base

Synthesizer = Callable[[AgentState], Awaitable[str]]

CRITICAL_PATTERNS = (
    r"\b(delete|remove|publish|send|purchase|transfer|execute|deploy)\b",
    r"\b(elimin\w*|borr\w*|public\w*|envi\w*|compr\w*|transfer\w*|ejecut\w*|despleg\w*)\b",
    r"\b(payment|pago|production|producci[oó]n)\b",
)


class Checkpointer(Protocol):
    pass


def _content_as_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = [part.get("text", "") for part in content if isinstance(part, dict)]
        return "\n".join(part for part in parts if part)
    return str(content)


class OpenAISynthesizer:
    def __init__(self, settings: Settings) -> None:
        self._model: ChatOpenAI | None = None
        if settings.openai_api_key:
            self._model = ChatOpenAI(
                model=settings.openai_model,
                api_key=settings.openai_api_key.get_secret_value(),
                temperature=0,
            )

    async def __call__(self, state: AgentState) -> str:
        if self._model is None:
            raise RuntimeError("OPENAI_API_KEY is required to synthesize the final response")

        evidence = state.get("evidence", [])
        sources = sorted({(item["source_title"], item["source_url"]) for item in evidence})
        payload = {
            "task": state["task"],
            "analysis": state["analysis"],
            "sources": [{"title": title, "url": url} for title, url in sources],
        }
        response = await self._model.ainvoke(
            [
                SystemMessage(
                    content=(
                        "You are the synthesis specialist in a supervised research workflow. "
                        "Write a concise answer in Spanish. Preserve numeric results, explain the "
                        "recommendation and finish with the supplied source links. "
                        "Do not invent data."
                    )
                ),
                HumanMessage(content=json.dumps(payload, ensure_ascii=False)),
            ]
        )
        return _content_as_text(response.content)


def _is_critical(task: str, force_approval: bool) -> bool:
    if force_approval:
        return True
    normalized = task.casefold()
    return any(re.search(pattern, normalized, flags=re.IGNORECASE) for pattern in CRITICAL_PATTERNS)


def build_graph(
    checkpointer: Checkpointer,
    settings: Settings,
    *,
    synthesizer: Synthesizer | None = None,
):
    synthesize = synthesizer or OpenAISynthesizer(settings)

    async def researcher(state: AgentState) -> dict[str, Any]:
        records = await search_knowledge_base.ainvoke({"query": state["task"]})
        evidence = [
            {
                key: record[key]
                for key in (
                    "country",
                    "metric",
                    "value",
                    "unit",
                    "year",
                    "source_title",
                    "source_url",
                )
            }
            for record in records
        ]
        if not evidence:
            raise ValueError("No evidence matched the requested task")
        return {
            "evidence": evidence,
            "contributions": [
                {
                    "agent": "researcher",
                    "summary": f"Recovered {len(evidence)} structured evidence records.",
                }
            ],
            "routing_history": ["researcher"],
        }

    async def analyst(state: AgentState) -> dict[str, Any]:
        analysis = await compare_markets.ainvoke({"evidence": state["evidence"]})
        return {
            "analysis": analysis,
            "contributions": [
                {
                    "agent": "analyst",
                    "summary": f"Ranked {len(analysis['ranking'])} markets.",
                }
            ],
            "routing_history": ["analyst"],
        }

    async def risk_assessor(state: AgentState) -> dict[str, Any]:
        requires_approval = _is_critical(
            state["task"],
            state.get("force_approval", False),
        )
        return {
            "requires_approval": requires_approval,
            "approval_status": "pending" if requires_approval else "not_required",
            "contributions": [
                {
                    "agent": "risk_assessor",
                    "summary": (
                        "Human approval required."
                        if requires_approval
                        else "No critical action detected."
                    ),
                }
            ],
            "routing_history": ["risk_assessor"],
        }

    def human_approval(
        state: AgentState,
    ) -> Command[Literal["synthesizer", "__end__"]]:
        decision = interrupt(
            {
                "question": "Approve execution of this critical task?",
                "task": state["task"],
                "reason": "The risk policy detected a potentially consequential action.",
                "analysis_preview": state["analysis"],
            },
            response_schema=ApprovalDecision,
        )
        if decision.approved:
            return Command(
                update={
                    "approval_status": "approved",
                    "approval_note": decision.note,
                    "routing_history": ["human_approval:approved"],
                },
                goto="synthesizer",
            )
        return Command(
            update={
                "approval_status": "rejected",
                "approval_note": decision.note,
                "routing_history": ["human_approval:rejected"],
            },
            goto=END,
        )

    async def synthesizer_node(state: AgentState) -> dict[str, Any]:
        final_answer = await synthesize(state)
        return {
            "final_answer": final_answer,
            "contributions": [
                {"agent": "synthesizer", "summary": "Produced the final sourced response."}
            ],
            "routing_history": ["synthesizer"],
        }

    def route_after_risk(state: AgentState) -> Literal["human_approval", "synthesizer"]:
        return "human_approval" if state["requires_approval"] else "synthesizer"

    builder = StateGraph(AgentState)
    builder.add_node("researcher", researcher)
    builder.add_node("analyst", analyst)
    builder.add_node("risk_assessor", risk_assessor)
    builder.add_node("human_approval", human_approval)
    builder.add_node("synthesizer", synthesizer_node)
    builder.add_edge(START, "researcher")
    builder.add_edge("researcher", "analyst")
    builder.add_edge("analyst", "risk_assessor")
    builder.add_conditional_edges("risk_assessor", route_after_risk)
    builder.add_edge("synthesizer", END)
    return builder.compile(checkpointer=checkpointer)
