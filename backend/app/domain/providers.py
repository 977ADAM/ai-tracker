"""The contract every model adapter implements."""

from __future__ import annotations

from enum import StrEnum
from typing import Literal, Protocol

from app.domain.models import Connection


class CatalogProvider(StrEnum):
    OPENAI = "openai"
    GOOGLE = "google"
    DEEPSEEK = "deepseek"
    ANTHROPIC = "anthropic"
    XAI = "xai"
    PERPLEXITY = "perplexity"
    YANDEX = "yandex"
    MISTRAL = "mistral"

    @property
    def requires_folder_id(self) -> bool:
        return self is CatalogProvider.YANDEX


SearchMode = Literal["optional", "unsupported", "always"]


class AnswerProvider(Protocol):
    """One configured connection, ready to answer prompts."""

    def answer(self, prompt: str) -> str: ...

    def close(self) -> None: ...


class ProviderFactory(Protocol):
    """Builds an adapter from a saved connection and its API key."""

    def __call__(self, connection: Connection, key: str) -> AnswerProvider: ...
