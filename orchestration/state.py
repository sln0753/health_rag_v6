# health_rag_v6/orchestration/state.py
# Typed orchestration state for v6 sessions.

from dataclasses import dataclass, field
from typing import Any, Literal

Mode = Literal["ask", "research", "collect", "canonize"]


@dataclass
class AgentState:
    mode: Mode = "ask"
    step_count: int = 0
    last_answer: str | None = None
    last_provenance: dict[str, Any] | None = None
    draft_id: str | None = None
    validation: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "step_count": self.step_count,
            "last_answer": self.last_answer,
            "last_provenance": self.last_provenance,
            "draft_id": self.draft_id,
            "validation": self.validation,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "AgentState":
        if not data:
            return cls()
        return cls(
            mode=data.get("mode", "ask"),
            step_count=int(data.get("step_count", 0)),
            last_answer=data.get("last_answer"),
            last_provenance=data.get("last_provenance"),
            draft_id=data.get("draft_id"),
            validation=data.get("validation"),
        )


@dataclass
class SessionRecord:
    session_id: str
    created_at: str
    updated_at: str
    messages: list[dict] = field(default_factory=list)
    agent_state: AgentState = field(default_factory=AgentState)

    def to_dict(self) -> dict[str, Any]:
        return {
            "session_id": self.session_id,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "messages": self.messages,
            "agent_state": self.agent_state.to_dict(),
        }
