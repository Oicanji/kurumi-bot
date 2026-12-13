from __future__ import annotations


class KurumiError(Exception):
    """Base domain exception for all expected Kurumi errors."""

    def __init__(self, user_message: str, *, log_message: str | None = None) -> None:
        super().__init__(log_message or user_message)
        self.user_message = user_message
        self.log_message = log_message or user_message


class ValidationError(KurumiError):
    """Raised when user input or domain parameters fail validation."""


class PermissionDeniedError(KurumiError):
    """Raised when a member lacks required permissions for an action."""


class ResourceNotFoundError(KurumiError):
    """Raised when a requested entity does not exist."""


class ConflictError(KurumiError):
    """Raised when an operation conflicts with existing state."""


class InsufficientFundsError(KurumiError):
    """Raised when a member does not have enough currency for a transaction."""


class CooldownActiveError(KurumiError):
    """Raised when an action is still on cooldown."""

    def __init__(self, retry_after: float, *, user_message: str | None = None) -> None:
        self.retry_after = max(0.1, float(retry_after))
        msg = user_message or f"aguarde `{self.retry_after:.1f}s` antes de tentar novamente."
        super().__init__(msg)
