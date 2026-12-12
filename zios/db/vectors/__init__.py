"""Pacote vetorial MNEMOS do ZIOS (consolidação semântica offline-safe)."""

from .store import SemanticHit, SemanticMemoryStore, consolidate_semantic_memory

__all__ = [
    "SemanticHit",
    "SemanticMemoryStore",
    "consolidate_semantic_memory",
]
