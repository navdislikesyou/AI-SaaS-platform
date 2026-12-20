"""Check the standalone Knowledge utilities without opening the application index."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from langchain_core.documents import Document
from langchain_core.embeddings import DeterministicFakeEmbedding

from knowledge_agent import knowledge_agent, main
from knowledge_agent.checks import check_vectordb
from knowledge_agent.embeddings import embedding_model
from knowledge_agent.llm import local_llm
from knowledge_agent.loaders import loader
from knowledge_agent.splitter import splitter
from knowledge_agent.vectordb import chroma_store

ORG = "f85d97e9-0750-4d18-ad4a-e9e5db7b3690"


@pytest.mark.parametrize("entry", [main.main, check_vectordb.main])
@pytest.mark.parametrize("org_args", [[], ["--organization-id", " "], ["--organization-id", "bad"]])
def test_local_tools_reject_missing_or_invalid_tenant(
    entry: Callable[[list[str]], None],
    org_args: list[str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Reject invalid arguments before constructing an agent or loading a model."""
    document = tmp_path / "sample.pdf"
    document.touch()
    build = Mock()
    monkeypatch.setattr(knowledge_agent, "KnowledgeAgent", build)
    monkeypatch.setattr(embedding_model, "EmbeddingModel", build)
    with pytest.raises(SystemExit) as error:
        entry(["--document", str(document), *org_args])
    assert error.value.code == 2
    build.assert_not_called()


def test_demo_scopes_ingest_and_query(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Give both operations the same normalized tenant and use an in-memory index."""
    document = tmp_path / "sample.pdf"
    document.touch()
    agent = Mock()
    agent.ask.return_value = ("Answer", [])
    build = Mock(return_value=agent)
    monkeypatch.setattr(knowledge_agent, "KnowledgeAgent", build)
    monkeypatch.setattr(local_llm, "LocalLLM", Mock())
    monkeypatch.setattr(
        main,
        "get_settings",
        lambda: SimpleNamespace(
            knowledge_embedding_model="fixture", ollama_model="fixture", ollama_base_url="fixture"
        ),
    )
    monkeypatch.setenv("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
    responses = iter(["Question?", "exit"])
    monkeypatch.setattr("builtins.input", lambda _: next(responses))

    main.main(["--organization-id", ORG.upper(), "--document", str(document)])

    context = {"organization_id": ORG}
    agent.ingest.assert_called_once_with(str(document), user_context=context)
    agent.ask.assert_called_once_with("Question?", user_context=context)
    assert build.call_args.kwargs["chroma_path"] is None


def test_vector_check_stamps_chunks_and_scopes_search(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Pass the explicit scope to Chroma without opening a persistent index."""
    document = tmp_path / "sample.pdf"
    document.touch()
    chunk = SimpleNamespace(metadata={}, page_content="Fixture")
    monkeypatch.setattr(loader, "DocumentLoader", Mock())
    document_splitter = Mock()
    document_splitter.return_value.split.return_value = [chunk]
    monkeypatch.setattr(splitter, "DocumentSplitter", document_splitter)
    embedding = Mock()
    monkeypatch.setattr(embedding_model, "EmbeddingModel", embedding)
    store = Mock()
    store.search.return_value = [chunk]
    build = Mock(return_value=store)
    monkeypatch.setattr(chroma_store, "ChromaStore", build)

    check_vectordb.main(["--organization-id", ORG, "--document", str(document)])

    assert chunk.metadata == {"organization_id": ORG}
    store.index_documents.assert_called_once_with([chunk], organization_id=ORG)
    assert store.search.call_args.kwargs["user_context"] == {"organization_id": ORG}
    assert build.call_args.kwargs["persist_directory"] is None


def test_local_scope_does_not_fabricate_owner_metadata() -> None:
    """A local demo still stamps its tenant but does not invent an authenticated user."""
    agent = knowledge_agent.KnowledgeAgent.__new__(knowledge_agent.KnowledgeAgent)
    chunk = SimpleNamespace(metadata={"owner_id": "stale"})
    agent._stamp_ownership([chunk], {"organization_id": ORG})
    assert chunk.metadata == {"organization_id": ORG}


def test_local_chroma_stores_have_separate_collections(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Exercise real Chroma with fixture embeddings and no on-disk index."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("IS_PERSISTENT", "true")
    embedding = DeterministicFakeEmbedding(size=16)
    first = chroma_store.ChromaStore(embedding, persist_directory=None)
    second = chroma_store.ChromaStore(embedding, persist_directory=None)
    document = Document(page_content="Fixture", metadata={"organization_id": ORG})
    first.index_documents([document], organization_id=ORG)
    assert len(first.search("Fixture", user_context={"organization_id": ORG})) == 1
    assert first.search("Fixture", user_context={"organization_id": "different"}) == []
    assert second.search("Fixture", user_context={"organization_id": ORG}) == []
    assert not list(tmp_path.iterdir())
