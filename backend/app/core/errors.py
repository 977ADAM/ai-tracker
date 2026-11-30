"""Errors whose messages are safe to show to the app user.

The API layer maps these types to HTTP statuses; every other layer raises them
instead of inventing ad-hoc exceptions. Messages never contain keys, response
bodies, or local paths.
"""

from __future__ import annotations


class AppError(Exception):
    """Base class for expected, user-readable application errors."""


class ValidationError(AppError):
    """Request input is missing, malformed, or outside the allowed limits."""


class ConfigurationError(AppError):
    """A connection could not be configured, stored, or prepared for a call."""


class StorageError(AppError):
    """Local metadata storage could not be read or written."""


class ProviderError(AppError):
    """A provider call failed with a safe message and a machine-readable kind."""

    def __init__(self, message: str = "", *, kind: str = "provider",
                 status_code: int | None = None, retry_after: float | None = None) -> None:
        super().__init__(message)
        self.kind = kind
        self.status_code = status_code
        self.retry_after = retry_after


class RunNotFound(AppError):
    """A saved run ID is unknown or was deleted."""


class ProjectRevisionConflict(AppError):
    """The project was changed since the editor loaded it."""


class RunConflict(AppError):
    """An operation needs a terminal run but the run is still active."""


class ScheduleRevisionConflict(AppError):
    """The schedule was edited since the client loaded it."""


class PricingRevisionConflict(AppError):
    """The tariff was edited since the client loaded it."""


class BudgetExceeded(AppError):
    """New measurement admission was denied by a project budget."""


class BudgetRevisionConflict(AppError):
    """The budget was edited since the client loaded it."""
