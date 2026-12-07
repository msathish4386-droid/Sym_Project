"""
Vector storage behind a small interface.

The database is the source of truth for chunk text and permissions; the vector
store only maps a vector id to an embedding (plus the document id, for deletion).
That keeps backends interchangeable: Chroma locally, an in-memory store in tests,
and e.g. pgvector later without touching the RAG code.
"""
from __future__ import annotations

import math
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass
from functools import lru_cache
from typing import Sequence

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured


@dataclass(frozen=True)
class VectorMatch:
    id: str
    score: float  # cosine similarity, higher is more similar


class VectorStore(ABC):
    @abstractmethod
    def upsert(self, ids: Sequence[str], embeddings: Sequence[Sequence[float]], document_id: int) -> None: ...

    @abstractmethod
    def query(self, embedding: Sequence[float], top_k: int) -> list[VectorMatch]: ...

    @abstractmethod
    def delete_document(self, document_id: int) -> None: ...

    @abstractmethod
    def count(self) -> int: ...


def collection_name_for(base: str, signature: str) -> str:
    """One collection per embedding model: vectors from different models can't be mixed."""
    slug = re.sub(r"[^a-zA-Z0-9._-]+", "-", f"{base}__{signature}").strip("-._")
    return slug[:63]


class ChromaVectorStore(VectorStore):
    BATCH_SIZE = 500

    def __init__(self, path, collection_name: str, base_name: str | None = None):
        import chromadb  # imported lazily so tests and tooling don't need it loaded

        path.mkdir(parents=True, exist_ok=True)
        self._client = chromadb.PersistentClient(path=str(path))
        self._base_name = base_name or collection_name
        self._collection = self._client.get_or_create_collection(
            name=collection_name, metadata={"hnsw:space": "cosine"}
        )

    def upsert(self, ids, embeddings, document_id):
        for start in range(0, len(ids), self.BATCH_SIZE):
            batch_ids = list(ids[start : start + self.BATCH_SIZE])
            self._collection.upsert(
                ids=batch_ids,
                embeddings=[list(e) for e in embeddings[start : start + self.BATCH_SIZE]],
                metadatas=[{"document_id": int(document_id)} for _ in batch_ids],
            )

    def query(self, embedding, top_k):
        total = self._collection.count()
        if total == 0:
            return []
        result = self._collection.query(
            query_embeddings=[list(embedding)], n_results=min(top_k, total), include=["distances"]
        )
        return [
            VectorMatch(id=vid, score=1.0 - float(distance))
            for vid, distance in zip(result["ids"][0], result["distances"][0])
        ]

    def delete_document(self, document_id):
        # Also clear collections from previously used embedding models, so no orphans remain.
        for item in self._client.list_collections():
            name = item if isinstance(item, str) else item.name
            if name.startswith(self._base_name):
                self._client.get_collection(name).delete(where={"document_id": int(document_id)})

    def count(self):
        return self._collection.count()


class InMemoryVectorStore(VectorStore):
    """Exact cosine search in memory. Used by tests; fine for tiny demos."""

    def __init__(self):
        self._items: dict[str, tuple[list[float], int]] = {}

    @staticmethod
    def _normalise(vector: Sequence[float]) -> list[float]:
        norm = math.sqrt(sum(v * v for v in vector)) or 1.0
        return [v / norm for v in vector]

    def upsert(self, ids, embeddings, document_id):
        for vid, emb in zip(ids, embeddings):
            self._items[vid] = (self._normalise(emb), int(document_id))

    def query(self, embedding, top_k):
        query = self._normalise(embedding)
        scored = [
            VectorMatch(id=vid, score=sum(a * b for a, b in zip(query, vec)))
            for vid, (vec, _doc) in self._items.items()
        ]
        return sorted(scored, key=lambda m: m.score, reverse=True)[:top_k]

    def delete_document(self, document_id):
        self._items = {k: v for k, v in self._items.items() if v[1] != int(document_id)}

    def count(self):
        return len(self._items)


class DatabaseVectorStore(VectorStore):
    """Embeddings stored in the main database (VectorEntry), searched in memory with numpy.

    For hosts without a persistent disk: everything lives in PostgreSQL, so restarts lose
    nothing. Exact cosine search over a few thousand vectors takes milliseconds. The cache
    is rebuilt whenever the table changes (checked with a cheap count/max query), so writes
    made by another process are picked up on the next search.
    """

    def __init__(self, space: str, using: str = "default"):
        self.space = space
        self.using = using
        self._cache_key = None
        self._ids: list[str] = []
        self._matrix = None

    def _rows(self):
        from .models import VectorEntry

        return VectorEntry.objects.using(self.using).filter(space=self.space)

    def upsert(self, ids, embeddings, document_id):
        from .models import VectorEntry

        ids = list(ids)
        self._rows().filter(vector_id__in=ids).delete()
        VectorEntry.objects.using(self.using).bulk_create(
            [VectorEntry(space=self.space, vector_id=vid, document_id=int(document_id), embedding=[float(x) for x in emb])
             for vid, emb in zip(ids, embeddings)],
            batch_size=200,
        )
        self._cache_key = None

    def _load(self):
        import numpy as np
        from django.db.models import Count, Max

        stats = self._rows().aggregate(n=Count("pk"), last=Max("pk"))
        key = (stats["n"], stats["last"])
        if key != self._cache_key:
            rows = list(self._rows().values_list("vector_id", "embedding"))
            self._ids = [vid for vid, _ in rows]
            if rows:
                matrix = np.asarray([emb for _, emb in rows], dtype=np.float32)
                norms = np.linalg.norm(matrix, axis=1, keepdims=True)
                norms[norms == 0] = 1.0
                self._matrix = matrix / norms
            else:
                self._matrix = None
            self._cache_key = key

    def query(self, embedding, top_k):
        import numpy as np

        self._load()
        if self._matrix is None or not self._ids:
            return []
        query = np.asarray(embedding, dtype=np.float32)
        query /= (np.linalg.norm(query) or 1.0)
        scores = self._matrix @ query
        best = np.argsort(-scores)[:top_k]
        return [VectorMatch(id=self._ids[i], score=float(scores[i])) for i in best]

    def delete_document(self, document_id):
        self._rows().filter(document_id=int(document_id)).delete()
        self._cache_key = None

    def count(self):
        return self._rows().count()


@lru_cache(maxsize=1)
def get_vector_store() -> VectorStore:
    backend = settings.VECTOR_STORE_BACKEND
    if backend in {"chroma", "database"}:
        from assistant.llm import get_llm

        signature = get_llm().embedding_signature
        if backend == "database":
            return DatabaseVectorStore(signature)
        name = collection_name_for(settings.CHROMA_COLLECTION, signature)
        return ChromaVectorStore(settings.CHROMA_DIR, name, base_name=settings.CHROMA_COLLECTION)
    if backend == "memory":
        return InMemoryVectorStore()
    raise ImproperlyConfigured(f"Unknown VECTOR_STORE_BACKEND: {backend!r} (use chroma, database or memory)")
