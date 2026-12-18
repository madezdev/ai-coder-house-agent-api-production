import operator
from typing import Annotated, Any, Literal, TypedDict

from langgraph.graph import MessagesState

ApprovalStatus = Literal["not_required", "pending", "approved", "rejected"]


class Evidence(TypedDict):
    country: str
    metric: str
    value: float
    unit: str
    year: int
    source_title: str
    source_url: str


class Contribution(TypedDict):
    agent: str
    summary: str


class AgentState(MessagesState, total=False):
    task: str
    force_approval: bool
    evidence: list[Evidence]
    analysis: dict[str, Any]
    requires_approval: bool
    approval_status: ApprovalStatus
    approval_note: str | None
    final_answer: str
    contributions: Annotated[list[Contribution], operator.add]
    routing_history: Annotated[list[str], operator.add]
