"""ChunkMe package root and CLI entrypoint."""


def main() -> None:
    """Start the ChunkMe API server."""
    from chunk_me.main import run

    run()


__all__ = ["main"]
