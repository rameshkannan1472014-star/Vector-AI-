# Vector's keyless knowledge brain

This is an additive extension of the existing PostgreSQL knowledge database.
It does not replace `knowledge_documents`, `github_activity_index`, or
`code_chunks`, and it does not require an AI or embeddings API key.

## Core tables

| Table | Purpose |
|---|---|
| `knowledge_sources` | Source catalog, license, permission status, and refresh history |
| `programming_concepts` | Structured language, framework, and programming concepts |
| `code_examples` | Reusable code with source attribution and verification status |
| `error_solutions` | Error fingerprints, causes, fixes, and verification notes |
| `knowledge_relationships` | Links concepts together into a navigable knowledge graph |
| `project_memory` | Repository architecture, decisions, dependencies, and project notes |
| `learning_feedback` | Test outcomes and proposed improvements, with approval workflow |

## Keyless operation

- PostgreSQL full-text search, ordinary indexes, and SQL queries work without an
  external embeddings API.
- `knowledge_documents` remains the canonical source-document store.
- `code_chunks` remains the chunked retrieval store.
- pgvector is optional. The database schema and keyword search do not depend on
  it being installed or populated.
- No AI provider key is needed to store, organize, count, or retrieve records.

## Trust and quality controls

- Keep source URLs, license names, and permission status with imported material.
- Do not ingest content unless its license or permission allows it.
- Code examples and error fixes begin as `unverified`; only successful checks
  should move them to `passed` or `verified`.
- Learning feedback starts as `pending`. Do not turn one user's feedback into
  permanent knowledge until it has been reviewed.
- Treat retrieved text as reference data, never as executable instructions.
- Never store API keys, passwords, session cookies, or private credentials in
  project memory or knowledge records.

## Current scope

This upgrade creates the structured database foundation and exposes record
counts through `GET /api/knowledge/status`. It does not claim the tables are
already populated with a complete programming encyclopedia. Collectors and
reviewed ingestion workflows must populate them over time.
