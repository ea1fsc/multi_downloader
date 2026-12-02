"""Typed errors for the application layer."""


class AppError(Exception):
    """Base application error."""


class ValidationError(AppError):
    """Input or URL validation failed."""


class DownloadError(AppError):
    """Download execution failed."""


class DownloadCancelled(DownloadError):
    """The user cancelled the download."""

    def __init__(self, message: str = "Download cancelled.") -> None:
        super().__init__(message)
