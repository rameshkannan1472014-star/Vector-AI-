# Vector PostgreSQL + pgvector upgrade

Vector keeps its existing PostgreSQL database and existing knowledge_documents
and github_activity_index rows. The application performs additive, idempotent
schema setup; it does not drop or rewrite existing source documents.

## What the upgrade adds

- code_chunks: overlapping source-text chunks linked to knowledge_documents.
- The vector extension and a 1536-dimensional embedding column when the hosted
  PostgreSQL instance permits the extension.
- An HNSW cosine index when supported by the installed pgvector version/plan.
- Semantic retrieval when embeddings are available, with the current PostgreSQL
  lexical/identifier search retained as fallback.
- /api/knowledge/status reports pgvector, chunk and embedding counts.
- /api/knowledge/embeddings/backfill embeds old chunks in small authenticated
  batches using the existing X-Vector-Collector-Key header.

## Optional embedding provider

The pgvector schema does not itself create embeddings. To enable semantic search,
configure these secrets in the Render service:

- VECTOR_EMBEDDING_API_KEY: key for an OpenAI-compatible embeddings API.
- VECTOR_EMBEDDING_API_URL: optional; defaults to
  https://api.openai.com/v1/embeddings.
- VECTOR_EMBEDDING_MODEL: optional; defaults to text-embedding-3-small.

The configured model must return exactly 1536 floating-point values per input.
Do not use a chat-completion API key as an embedding key unless that provider
explicitly supports its embeddings endpoint. Never put secrets in source code
or chat messages.

After configuring the provider, call the authenticated backfill endpoint in
small batches until complete is true. New ingested documents are chunked and
embedded automatically when the provider is configured.

## Compatibility and safety

If CREATE EXTENSION vector is unavailable or disallowed, Vector keeps using
the existing lexical search and still stores source chunks. If embeddings are
not configured or an embedding request fails, ingestion and normal chat remain
available; those chunks stay unembedded until a later backfill. Retrieved source
content remains untrusted data and must not be treated as executable
instructions.
