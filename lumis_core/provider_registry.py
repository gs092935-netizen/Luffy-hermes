"""Provider registry and deterministic capability-aware fallback selection."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Set


@dataclass(frozen=True)
class ModelProfile:
    id: str
    provider: str
    model: str
    capabilities: Set[str] = field(default_factory=set)
    priority: int = 100
    enabled: bool = True

    def supports(self, required: Iterable[str]) -> bool:
        return set(required).issubset(self.capabilities)


class ProviderRegistry:
    def __init__(self) -> None:
        self._models: Dict[str, ModelProfile] = {}

    def register(self, profile: ModelProfile) -> None:
        self._models[profile.id] = profile

    def remove(self, model_id: str) -> None:
        self._models.pop(model_id, None)

    def list(self) -> List[ModelProfile]:
        return sorted((m for m in self._models.values() if m.enabled), key=lambda m: (m.priority, m.id))

    def choose(self, preferred_id: Optional[str] = None, required: Iterable[str] = ()) -> Optional[ModelProfile]:
        required_set = set(required)
        preferred = self._models.get(preferred_id or "")
        if preferred and preferred.enabled and preferred.supports(required_set):
            return preferred
        for profile in self.list():
            if profile.supports(required_set):
                return profile
        return None

    @classmethod
    def from_rows(cls, rows: Iterable[dict]) -> "ProviderRegistry":
        registry = cls()
        for row in rows:
            registry.register(ModelProfile(
                id=str(row["id"]), provider=str(row.get("provider", "custom")),
                model=str(row.get("model", "")), capabilities=set(row.get("capabilities", {})),
                priority=int(row.get("priority", 100)), enabled=bool(row.get("enabled", True)),
            ))
        return registry
