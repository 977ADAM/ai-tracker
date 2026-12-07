"""Shared provider call lifecycle and sanitized external errors."""
import logging
from threading import Lock

from app.core import diagnostics
from app.core.errors import AppError, ProviderError

log = logging.getLogger(__name__)

def safe_error(error, fallback):
    return str(error) if isinstance(error, AppError) else fallback


def external_error(error, kind, fallback):
    """Log only bounded, non-sensitive classifications, never upstream bodies."""
    category = error.kind if isinstance(error, ProviderError) else (
        "timeout" if isinstance(error, TimeoutError) else "external"
    )
    if category not in {"provider", "timeout", "rate_limit", "authorization", "unavailable",
                        "transport", "payload", "rejected", "external"}:
        category = "external"
    log.warning("prompt_external_error operation=%s category=%s request_id=%s",
                kind, category, diagnostics.request_id.get())
    if category == "timeout" and not isinstance(error, AppError):
        return f"{fallback}: превышено время ожидания"
    return safe_error(error, fallback)


def close_provider(provider):
    try:
        provider.close()
    except Exception:  # noqa: BLE001 - safe external boundary
        log.warning("Не удалось закрыть клиент провайдера")


class ProviderCall:
    """Hand deferred close to the actual thread, not its cancellable task."""

    def __init__(self, provider):
        self.provider = provider
        self.lock = Lock()
        self.finished = False
        self.deferred = False

    def answer(self, text):
        try:
            return self.provider.answer(text)
        finally:
            with self.lock:
                self.finished = True
                close = self.deferred
            if close:
                close_provider(self.provider)

    def defer_close(self):
        with self.lock:
            self.deferred = True
            close = self.finished
        if close:
            close_provider(self.provider)


def consume_result(task):
    if not task.cancelled():
        task.exception()
