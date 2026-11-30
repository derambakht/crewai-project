"""Persian-aware RAG: hybrid (semantic + keyword) retrieval with reranking.

See docs/rag-design.md. The entry point is ``get_rag_service()`` in
``support_system.rag.service``; submodules are imported lazily so that the
Persian text utilities can be used without the vector store dependencies.
"""
