"""Domain errors mapped to HTTP responses by the app factory."""
from __future__ import annotations


class DedupError(Exception):
    status_code = 400
    code = "dedup_error"

    def __init__(self, message: str, *, code: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        if code is not None:
            self.code = code


class NotFoundError(DedupError):
    status_code = 404
    code = "not_found"


class ConflictError(DedupError):
    status_code = 409
    code = "conflict"


class ForbiddenError(DedupError):
    status_code = 403
    code = "forbidden"


class UpstreamError(DedupError):
    status_code = 502
    code = "upstream_error"
