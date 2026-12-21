"""Domain exceptions for persisted RAG benchmark reports."""


class ReportNotFoundError(Exception):
    """Raised when a report does not exist or is invisible to the caller."""


class ReportPermissionError(Exception):
    """Raised when a caller lacks permission to publish, modify, or delete a report."""


class ReportSlugConflictError(Exception):
    """Raised when a requested report slug is already in use."""


class ReportPayloadTooLargeError(Exception):
    """Raised when a constructed report snapshot exceeds 10 MiB."""


class ReportRunsNotFoundError(Exception):
    """Raised when one or more requested ``arena_run_ids`` are inaccessible or missing."""


class ReportLimitExceededError(Exception):
    """Raised when a non-admin session exceeds ``max_demo_session_reports``."""
