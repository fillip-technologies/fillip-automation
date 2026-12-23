"""Package-level exceptions with clear, user-facing messages."""

from __future__ import annotations


class FillipError(Exception):
    """Base class for anticipated, user-facing failures."""


class ConfigurationRequiredError(FillipError):
    """Raised when a feature needs credentials/configuration that is absent."""


class AIProviderError(FillipError):
    """Raised when the selected AI provider fails or returns invalid output."""


class ClaudeError(AIProviderError):
    """Raised when the Claude API call or structured response fails."""


class CMSAuthError(FillipError):
    """Raised when the CMS rejects authentication/authorization."""


class CMSRequestError(FillipError):
    """Raised when a CMS request fails for any other reason."""


class CMSNotFoundError(CMSRequestError):
    """Raised when the requested blog does not exist in the CMS."""


class CMSConflictError(CMSRequestError):
    """Raised when the CMS reports a conflict, e.g. a duplicate slug."""


class CMSValidationError(CMSRequestError):
    """Raised when the CMS rejects a payload as invalid (HTTP 400/422)."""


class CMSRateLimitError(CMSRequestError):
    """Raised when the CMS rate limit is reached (HTTP 429)."""

    def __init__(self, message: str, retry_after: float | None = None) -> None:
        super().__init__(message)
        self.retry_after = retry_after


class StorageError(FillipError):
    """Raised when a local persistent store cannot be read or written."""


class ContentValidationError(FillipError):
    """Raised when content fails validation before publishing."""


class ProviderError(FillipError):
    """Raised when a research or image provider fails."""


class SocialError(FillipError):
    """Base class for anticipated social-platform failures."""


class SocialAuthError(SocialError):
    """Raised when a platform rejects or expires authorization."""


class SocialPermissionError(SocialError):
    """Raised when the app/account lacks a required platform permission."""


class SocialRateLimitError(SocialError):
    """Raised when a platform rate limit is reached."""

    def __init__(self, message: str, retry_after: int | None = None) -> None:
        super().__init__(message)
        self.retry_after = retry_after


class SocialRequestError(SocialError):
    """Raised when a social platform request fails for any other reason."""

class AuthError(FillipError):
    """Base class for administrator authentication/authorization failures."""


class InvalidCredentialsError(AuthError):
    """Raised when a login identifier or password is incorrect."""


class AuthLockedError(AuthError):
    """Raised when repeated failed logins temporarily lock an account/key."""

    def __init__(self, message: str, retry_after: int = 60) -> None:
        super().__init__(message)
        self.retry_after = max(1, int(retry_after))


class AdminValidationError(AuthError):
    """Raised when an administrator account operation is invalid."""


class DatabaseUnavailableError(FillipError):
    """Raised when the MySQL database cannot be reached or queried."""
