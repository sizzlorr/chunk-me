"""Domain exceptions for ChunkMe's benchmark HTTP/SSE client and runner."""


class BenchClientError(Exception):
    """Base error raised by ``RagBenchClient`` operations."""


class BenchAuthError(BenchClientError):
    """Raised when authentication credentials are missing or rejected."""


class BenchPublishError(BenchClientError):
    """Raised when publishing an experiment report fails validation or HTTP submission."""
