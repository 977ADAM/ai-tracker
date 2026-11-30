"""Durable work remaining after a process restart (no credentials)."""

from dataclasses import dataclass

from app.domain.project_types import MeasurementSnapshot

ModelKey = tuple[int, str]


@dataclass(frozen=True)
class RecoveryPlan:
    snapshot: MeasurementSnapshot
    pending_models: frozenset[ModelKey]
    pending_sentiments: dict[ModelKey, str]
    # None means not submitted; a string is an existing Yandex operation ID.
    pending_search: dict[int, str | None]
