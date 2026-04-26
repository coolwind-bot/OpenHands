from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from openhands.core.schema import ObservationType
from openhands.events.observation.observation import Observation


@dataclass
class RAGObservation(Observation):
    """Structured result of a RAG query."""

    query: str = ''
    hits: list[dict[str, Any]] = field(default_factory=list)
    observation: str = ObservationType.RAG

    @property
    def message(self) -> str:
        return self.content

