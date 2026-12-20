"""Regression tests for tenant-scoped Knowledge Agent vector operations."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from knowledge_agent.vectordb.chroma_store import ChromaStore


class FakeVectorStore:
    """Capture tenant-scoped collection operations without Chroma I/O."""

    def __init__(self) -> None:
        self.get_calls: list[dict[str, object]] = []
        self.deleted: list[str] = []
        self.added: list[str] = []

    def get(self, *, where: dict[str, str] | None = None) -> dict[str, list[str]]:
        self.get_calls.append(where or {})
        return {"ids": ["a-1", "a-2"]}

    def delete(self, *, ids: list[str]) -> None:
        self.deleted.extend(ids)

    def add_documents(self, documents: list[object], *, ids: list[str]) -> None:
        self.added.extend(ids)


def _store() -> tuple[ChromaStore, FakeVectorStore]:
    store = ChromaStore.__new__(ChromaStore)
    store.collection_name = "knowledge_base"
    fake = FakeVectorStore()
    store.vector_store = fake
    return store, fake


def _document(organization_id: str, source: str = "policy.pdf") -> SimpleNamespace:
    return SimpleNamespace(
        page_content="tenant-specific policy",
        metadata={"organization_id": organization_id, "source": source, "page": 0},
    )


def test_chunk_ids_are_unique_across_organizations() -> None:
    """Identical filenames and content must not collide between tenants."""
    first = ChromaStore.build_chunk_id(_document("org-a"), 0)
    second = ChromaStore.build_chunk_id(_document("org-b"), 0)

    assert first != second


def test_reset_deletes_only_the_calling_organizations_chunks() -> None:
    """Reset removes matching tenant IDs without resetting the shared collection."""
    store, fake = _store()

    store.index_documents([_document("org-a")], reset=True, organization_id="org-a")

    assert fake.get_calls[0] == {"organization_id": "org-a"}
    assert fake.deleted == ["a-1", "a-2"]


def test_indexing_without_organization_context_fails_closed() -> None:
    """The lower-level vector store must not create unowned chunks."""
    store, _fake = _store()

    with pytest.raises(ValueError, match="organization context is required"):
        store.index_documents([_document("org-a")], organization_id=None)


def test_indexing_rejects_mixed_organization_documents() -> None:
    """A request cannot use one tenant context to index another tenant's chunks."""
    store, _fake = _store()

    with pytest.raises(ValueError, match="does not match"):
        store.index_documents(
            [_document("org-a"), _document("org-b")],
            organization_id="org-a",
        )
