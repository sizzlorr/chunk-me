"""Strategy factory dispatching a ``ChunkingConfig`` union to its splitter."""

from chunk_me.schemas.chunking import (
    ChunkingConfig,
    MarkdownConfig,
    ParentChildConfig,
    RecursiveConfig,
    SemanticConfig,
)
from chunk_me.services.chunkers.base import Chunker
from chunk_me.services.chunkers.markdown import MarkdownHeaderChunker
from chunk_me.services.chunkers.parent_child import ParentChildChunker
from chunk_me.services.chunkers.recursive import RecursiveCharacterChunker
from chunk_me.services.chunkers.semantic import SemanticChunker
from chunk_me.services.embeddings import EmbeddingProvider


def create_chunker(
    config: ChunkingConfig,
    *,
    embedding_provider: EmbeddingProvider | None = None,
) -> Chunker:
    """Instantiate the concrete ``Chunker`` matching ``config.strategy``."""
    match config:
        case RecursiveConfig():
            return RecursiveCharacterChunker(config)
        case ParentChildConfig():
            return ParentChildChunker(config)
        case SemanticConfig():
            if embedding_provider is None:
                raise ValueError("embedding_provider is required when strategy='semantic'")
            return SemanticChunker(config, embedding_provider=embedding_provider)
        case MarkdownConfig():
            return MarkdownHeaderChunker(config)
