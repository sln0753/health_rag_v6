# health_rag_v6/models/tool_result.py
# Structured tool execution result (for future planner loop).

from dataclasses import dataclass, field
from typing import Any


@dataclass
class ToolResult:
    ok: bool
    text: str
    data: dict[str, Any] = field(default_factory=dict)
    error_code: str = ""

    @classmethod
    def success(cls, text: str, **data: Any) -> "ToolResult":
        return cls(ok=True, text=text, data=dict(data))

    @classmethod
    def failure(cls, text: str, error_code: str = "error", **data: Any) -> "ToolResult":
        return cls(ok=False, text=text, data=dict(data), error_code=error_code)
