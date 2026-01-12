"""Custom exceptions for gmail-auto-cleanup."""

from typing import Optional


class GmailCleanupError(Exception):
    """Base exception for gmail-cleanup."""

    pass


class ConfigurationError(GmailCleanupError):
    """Invalid or missing configuration."""

    pass


class AuthenticationError(GmailCleanupError):
    """OAuth authentication failed."""

    pass


class TokenExpiredError(AuthenticationError):
    """Token expired and refresh failed."""

    pass


class TokenNotFoundError(AuthenticationError):
    """Token file not found - auth command needs to be run first."""

    pass


class RateLimitError(GmailCleanupError):
    """API rate limit exceeded."""

    def __init__(self, retry_after: Optional[int] = None):
        self.retry_after = retry_after
        super().__init__(f"Rate limit exceeded. Retry after: {retry_after}s")


class LabelNotFoundError(GmailCleanupError):
    """Specified keep label doesn't exist."""

    def __init__(self, label_name: str):
        self.label_name = label_name
        super().__init__(f"Label not found: {label_name}")


class ContactGroupNotFoundError(GmailCleanupError):
    """Specified contact group doesn't exist."""

    def __init__(self, group_name: str):
        self.group_name = group_name
        super().__init__(f"Contact group not found: {group_name}")


class ApiError(GmailCleanupError):
    """General API error."""

    def __init__(self, message: str, status_code: Optional[int] = None):
        self.status_code = status_code
        super().__init__(message)
