from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, ClassVar

from openhands.core.schema import ActionType
from openhands.events.action.action import Action, ActionSecurityRisk


@dataclass
class RAGAction(Action):
    """Retrieve relevant context from a knowledge base (local files or external index).

    The actual retrieval backend is implemented by the runtime.
    """

    query: str
    top_k: int = 5
    source_filter: list[str] | None = None
    thought: str = ''
    action: str = ActionType.RAG
    runnable: ClassVar[bool] = True
    security_risk: ActionSecurityRisk = ActionSecurityRisk.UNKNOWN

    # Optional room for backend-specific knobs without expanding the base schema too early.
    options: dict[str, Any] = field(default_factory=dict)

    @property
    def message(self) -> str:
        filt = self.source_filter if self.source_filter is not None else []
        return (
            f'Searching knowledge base for query:\n'
            f'```\n{self.query}\n```\n'
            f'top_k={self.top_k}\n'
            f'source_filter={filt}'
        )

