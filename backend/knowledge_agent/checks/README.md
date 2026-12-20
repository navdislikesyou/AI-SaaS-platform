# Knowledge Agent developer checks

These standalone checks use local documents or real models. They are not the
AXON application adapter and are not collected by default pytest. Install the
[agent dependencies](../../requirements-agents.txt) in the backend environment
and run from `backend/`. Only use documents you are authorized to read.

| Command module | What it checks |
| --- | --- |
| `knowledge_agent.checks.check_loader` | Loads `knowledge_agent/data/documents/sample.pdf`, prints page count, metadata, and a content excerpt |
| `knowledge_agent.checks.check_splitter` | Loads the same local PDF and prints chunk information |
| `knowledge_agent.checks.check_embeddings` | Loads the BGE embedding model and prints its vector dimension |
| `knowledge_agent.checks.check_vectordb` | Loads an explicit local document, embeds and indexes it, then runs a tenant-scoped Chroma search |
| `knowledge_agent.main` | Interactive Q&A demo with an explicit document and Ollama generation |

The loader and splitter scripts require the indicated PDF to be supplied
locally; it is not a tracked fixture. Model-based checks need model downloads
or a populated cache. For the Chroma check and Q&A demo, pass a valid non-nil
organization UUID and an existing local document. There is no default tenant.
Each creates a distinct in-memory collection, passes the same tenant scope
to indexing and queries, and never opens or writes the application's persistent
Chroma index. The UUID labels the isolated demo data; it is not authentication
to AXON or authorization to read files.

Use your own organization UUID and document path in place of these example values:

```bash
python -m knowledge_agent.checks.check_vectordb --organization-id 12345678-1234-4234-8234-123456789abc --document ./sample.pdf
python -m knowledge_agent.main --organization-id 12345678-1234-4234-8234-123456789abc --document ./sample.pdf
```

The Q&A demo requires the configured Ollama server and generation model. For
repeatable tests without real inference:

```bash
python -m pytest tests/test_knowledge_local_tools.py tests/test_knowledge_chroma_isolation.py tests/test_knowledge_adapter.py tests/test_knowledge_documents_api.py
```

See the [backend agent guide](../../README.md#agents-and-optional-dependencies).
