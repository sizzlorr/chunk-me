"""ChunkMe package root and CLI entrypoint."""

from chunk_me.main import run


def main() -> None:
    """Start the ChunkMe API server."""
    run()


__all__ = ["main"]
