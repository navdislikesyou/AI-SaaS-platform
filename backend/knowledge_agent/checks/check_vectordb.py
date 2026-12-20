"""Manually check tenant-scoped Chroma indexing and retrieval."""

from __future__ import annotations

from collections.abc import Sequence

from knowledge_agent.local_cli import parse_local_arguments


def main(argv: Sequence[str] | None = None) -> None:
    """Index and query a local document in a disposable tenant-scoped store."""
    document, context = parse_local_arguments(__doc__ or "", argv)

    from knowledge_agent.embeddings.embedding_model import EmbeddingModel
    from knowledge_agent.loaders.loader import DocumentLoader
    from knowledge_agent.splitter.splitter import DocumentSplitter
    from knowledge_agent.vectordb.chroma_store import ChromaStore

    chunks = DocumentSplitter().split(DocumentLoader().load_document(str(document)))
    organization_id = context["organization_id"]
    for chunk in chunks:
        chunk.metadata["organization_id"] = organization_id

    embedding_model = EmbeddingModel().get_model()
    vector_store = ChromaStore(embedding_model, persist_directory=None)
    vector_store.index_documents(chunks, organization_id=organization_id)
    results = vector_store.search(
        "How many casual leaves are employees entitled to?", user_context=context
    )
    print("=" * 60)
    for i, result in enumerate(results, start=1):
        print(f"\nResult {i}\n")
        print(result.page_content[:500])
        print("\nMetadata:")
        print(result.metadata)
        print("=" * 60)


if __name__ == "__main__":
    main()
