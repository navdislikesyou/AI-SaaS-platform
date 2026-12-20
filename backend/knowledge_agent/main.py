"""Run a standalone document Q&A demo with a disposable tenant index."""

from __future__ import annotations

import os
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING

from app.core.config import get_settings
from knowledge_agent.local_cli import parse_local_arguments

if TYPE_CHECKING:
    from knowledge_agent.knowledge_agent import KnowledgeAgent


def main(argv: Sequence[str] | None = None) -> None:
    """Index the local document and answer questions within the specified scope."""
    document, context = parse_local_arguments(__doc__ or "", argv)
    os.environ["HF_HUB_DISABLE_SYMLINKS_WARNING"] = "1"
    from knowledge_agent.knowledge_agent import KnowledgeAgent
    from knowledge_agent.llm.local_llm import LocalLLM

    settings = get_settings()
    agent = KnowledgeAgent(
        chroma_path=None,
        embedding_model=settings.knowledge_embedding_model,
        llm=LocalLLM(model=settings.ollama_model, base_url=settings.ollama_base_url),
    )
    print("\nLoading Knowledge Base...\n")
    agent.ingest(str(document), user_context=context)
    _ask_questions(agent, context)


def _ask_questions(agent: KnowledgeAgent, context: dict[str, str]) -> None:
    print("Knowledge Base Ready!")
    print("=" * 60)

    while True:
        question = input("\nQuestion (type 'exit' to quit): ")

        if question.lower() == "exit":
            print("\nThank you for using the Knowledge Agent!\n")
            break

        answer, sources = agent.ask(question, user_context=context)

        print("\n" + "=" * 60)
        print("QUESTION")
        print("-" * 60)
        print(question)

        print("\nANSWER")
        print("-" * 60)
        print(answer)

        print("\nSOURCES")
        print("-" * 60)

        shown = set()

        for source in sources:
            key = (
                source["source"],
                source["page"],
            )

            if key in shown:
                continue

            shown.add(key)

            print(f"{Path(source['source']).name} (Page {source['page']})")

        print("=" * 60)


if __name__ == "__main__":
    main()
