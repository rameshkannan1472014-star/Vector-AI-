"""Keyless, deterministic ingestion and retrieval for Vector's structured brain.

Only approved knowledge_documents are transformed. Extracted concepts/examples stay
unverified until reviewed; no model or embedding provider is called.
"""
import hashlib
import os
import re
import secrets
from typing import Optional

from fastapi import APIRouter, Header, HTTPException, Query
from pydantic import BaseModel, Field

from coding_knowledge import _connect, _ensure_schema

router = APIRouter(prefix="/api/knowledge/brain", tags=["knowledge-brain"])

_STOP = {"about", "after", "again", "also", "because", "before", "being", "between",
         "could", "does", "from", "have", "into", "more", "other", "should", "their",
         "there", "these", "those", "using", "what", "when", "where", "which", "with"}
_CONCEPTS = {
    "python": ("language", "Python programming language"),
    "javascript": ("language", "JavaScript programming language"),
    "typescript": ("language", "TypeScript programming language"),
    "fastapi": ("framework", "FastAPI web framework"),
    "django": ("framework", "Django web framework"),
    "flask": ("framework", "Flask web framework"),
    "react": ("framework", "React UI library"),
    "nextjs": ("framework", "Next.js web framework"),
    "express": ("framework", "Express.js web framework"),
    "postgresql": ("database", "PostgreSQL relational database"),
    "sql": ("database", "SQL query language"),
    "docker": ("tool", "Docker container platform"),
    "git": ("tool", "Git version control"),
    "pytest": ("testing", "pytest testing framework"),
    "pydantic": ("library", "Pydantic data validation library"),
    "asyncio": ("concept", "Python asynchronous programming"),
    "api": ("concept", "Application programming interface"),
    "dependency injection": ("concept", "Dependency injection"),
    "authentication": ("security", "Authentication"),
    "authorization": ("security", "Authorization"),
    "testing": ("testing", "Software testing"),
    "database": ("database", "Database design and access"),
}

def _auth(value: str) -> None:
    expected = os.getenv("VECTOR_COLLECTOR_KEY", "").strip()
    if not expected or not secrets.compare_digest(value or "", expected):
        raise HTTPException(status_code=401, detail="Collector authentication failed.")

def _slug(value: str) -> str:
    value = re.sub(r"[^a-z0-9]+", "-", (value or "").lower()).strip("-")
    return value[:100] or "knowledge-concept"

def _hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8", "ignore")).hexdigest()

def _extract_code_blocks(content: str):
    pattern = re.compile(r"```([a-zA-Z0-9_+#.-]*)\s*\n(.*?)\n```", re.S)
    for match in pattern.finditer(content or ""):
        code = match.group(2).strip()
        if len(code) >= 20 and len(code) <= 12000:
            yield (match.group(1).strip().lower(), code)

def _extract_error_sections(content: str):
    """Extract only explicit cause + fix sections; never invent a diagnosis."""
    text = content or ""
    cause = re.search(r"(?:cause|root cause)\s*:\s*(.{20,1200}?)(?=\n\s*(?:fix|solution|resolution)\s*:)", text, re.I | re.S)
    fix = re.search(r"(?:fix|solution|resolution)\s*:\s*(.{20,1800}?)(?=\n\s*(?:notes|references|example)\s*:|\Z)", text, re.I | re.S)
    if not (cause and fix):
        return None
    error_match = re.search(r"((?:error|exception|failed|failure)[^\n]{0,180})", text, re.I)
    error_message = error_match.group(1).strip() if error_match else "Documented software error"
    return error_message, cause.group(1).strip(), fix.group(1).strip()

def _candidate_concepts(doc):
    haystack = " ".join(str(doc.get(k) or "") for k in ("title", "topic", "language", "framework", "content")).lower()
    found = []
    for term, (category, description) in _CONCEPTS.items():
        if re.search(r"(?<![a-z0-9])" + re.escape(term) + r"(?![a-z0-9])", haystack):
            found.append((term, category, description))
    # Metadata tags provide a useful concept even when the body has no known term.
    for key in ("language", "framework", "topic"):
        value = str(doc.get(key) or "").strip()
        if value and len(value) <= 80:
            term = value.lower()
            if not any(x[0] == term for x in found):
                found.append((term, "topic" if key == "topic" else key, f"Reference material about {value}"))
    return found[:16]

def ingest_existing_documents(limit: int = 50, after_id: int = 0):
    """Idempotently enrich a bounded page of approved source documents."""
    stats = {"documents_scanned": 0, "sources_upserted": 0, "concepts_upserted": 0,
             "examples_upserted": 0, "errors_upserted": 0, "relationships_upserted": 0,
             "next_after_id": max(0, int(after_id)), "has_more": False}
    with _connect() as conn:
        _ensure_schema(conn)
        docs = conn.execute("""
            SELECT id, source_type, title, url, content, language, framework, topic, license_name
            FROM knowledge_documents
            WHERE permission_status='approved' AND id > %s
            ORDER BY id
            LIMIT %s
        """, (max(0, int(after_id)), max(1, min(int(limit), 200)))).fetchall()
        for doc in docs:
            stats["documents_scanned"] += 1
            stats["next_after_id"] = int(doc["id"])
            source_type = str(doc.get("source_type") or "reference")
            source_name = str(doc.get("title") or source_type)[:300]
            conn.execute("""
                INSERT INTO knowledge_sources
                    (source_type, source_name, base_url, license_name, permission_status, last_fetched_at)
                VALUES (%s,%s,%s,%s,'approved',NOW())
                ON CONFLICT (source_type, base_url) DO UPDATE SET
                    source_name=EXCLUDED.source_name, license_name=EXCLUDED.license_name,
                    last_fetched_at=NOW(), updated_at=NOW()
            """, (source_type, source_name, str(doc["url"]), str(doc.get("license_name") or "unspecified")))
            stats["sources_upserted"] += 1

            concept_ids = []
            for term, category, description in _candidate_concepts(doc):
                slug = _slug(term)
                row = conn.execute("""
                    INSERT INTO programming_concepts
                        (slug, name, category, description, language, framework,
                         source_document_id, source_url, verification_status)
                    VALUES (%s,%s,%s,%s,%s,%s,%s,%s,'needs_review')
                    ON CONFLICT (slug) DO UPDATE SET
                        updated_at=NOW(),
                        source_document_id=COALESCE(programming_concepts.source_document_id, EXCLUDED.source_document_id),
                        source_url=COALESCE(programming_concepts.source_url, EXCLUDED.source_url)
                    RETURNING id
                """, (slug, term, category, description, doc.get("language"),
                      doc.get("framework"), doc["id"], doc["url"])).fetchone()
                if row:
                    concept_ids.append(row["id"])
                    stats["concepts_upserted"] += 1

            for lang, code in _extract_code_blocks(doc.get("content") or ""):
                language = lang or str(doc.get("language") or "text")
                digest = _hash(language + "\n" + code)
                conn.execute("""
                    INSERT INTO code_examples
                        (title, language, framework, topic, code, explanation,
                         source_document_id, source_url, license_name,
                         verification_status, content_hash)
                    VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,'unverified',%s)
                    ON CONFLICT (content_hash) DO UPDATE SET updated_at=NOW()
                """, (str(doc.get("title") or "Code example")[:300], language,
                      doc.get("framework"), str(doc.get("topic") or "general")[:120],
                      code, "Extracted from an approved source document; requires testing.",
                      doc["id"], doc["url"], str(doc.get("license_name") or "unspecified"), digest))
                stats["examples_upserted"] += 1

            extracted_error = _extract_error_sections(doc.get("content") or "")
            if extracted_error:
                error_message, cause, solution = extracted_error
                fingerprint = _hash((doc.get("language") or "") + "|" + error_message.lower())
                conn.execute("""
                    INSERT INTO error_solutions
                        (fingerprint, error_name, language, framework, error_message, cause,
                         solution, source_document_id, source_url, verification_status)
                    VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,'needs_review')
                    ON CONFLICT (fingerprint) DO UPDATE SET updated_at=NOW()
                """, (fingerprint, error_message[:180], doc.get("language"), doc.get("framework"),
                      error_message[:1000], cause, solution, doc["id"], doc["url"]))
                stats["errors_upserted"] += 1

            # Only connect concepts that co-occur in the same source document.
            # These are suggestions, not asserted semantic equivalence.
            unique_ids = list(dict.fromkeys(concept_ids))[:8]
            for i, left in enumerate(unique_ids):
                for right in unique_ids[i + 1:]:
                    conn.execute("""
                        INSERT INTO knowledge_relationships
                            (from_concept_id, to_concept_id, relationship_type, weight, source_document_id)
                        VALUES (%s,%s,'co_mentioned',0.25,%s)
                        ON CONFLICT (from_concept_id, to_concept_id, relationship_type) DO NOTHING
                    """, (left, right, doc["id"]))
                    stats["relationships_upserted"] += 1
        stats["has_more"] = len(docs) == max(1, min(int(limit), 200))
    return stats

class ProjectMemoryInput(BaseModel):
    project_key: str = Field(min_length=2, max_length=160)
    repository: Optional[str] = Field(default=None, max_length=200)
    memory_type: str = Field(min_length=2, max_length=60)
    title: str = Field(min_length=2, max_length=300)
    content: str = Field(min_length=3, max_length=12000)
    metadata: dict = Field(default_factory=dict)

class LearningFeedbackInput(BaseModel):
    subject_type: str = Field(min_length=2, max_length=60)
    subject_id: Optional[int] = None
    outcome: str = Field(pattern="^(passed|failed|corrected|useful|not_useful)$")
    feedback: str = Field(min_length=3, max_length=6000)
    test_output: Optional[str] = Field(default=None, max_length=12000)
    project_key: Optional[str] = Field(default=None, max_length=160)

@router.post("/ingest-existing")
def ingest_existing(limit: int = Query(default=50, ge=1, le=200),
                    after_id: int = Query(default=0, ge=0),
                    x_vector_collector_key: str = Header(default="", alias="X-Vector-Collector-Key")):
    _auth(x_vector_collector_key)
    try:
        return {"ok": True, **ingest_existing_documents(limit, after_id)}
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Brain ingestion failed; no source records were deleted.") from exc

@router.post("/project-memory")
def save_project_memory(item: ProjectMemoryInput,
                        x_vector_collector_key: str = Header(default="", alias="X-Vector-Collector-Key")):
    _auth(x_vector_collector_key)
    try:
        from psycopg.types.json import Jsonb
        with _connect() as conn:
            _ensure_schema(conn)
            row = conn.execute("""
                INSERT INTO project_memory (project_key, repository, memory_type, title, content, metadata)
                VALUES (%s,%s,%s,%s,%s,%s)
                RETURNING id, created_at
            """, (item.project_key, item.repository, item.memory_type, item.title,
                  item.content, Jsonb(item.metadata))).fetchone()
        return {"saved": True, "id": row["id"], "created_at": row["created_at"]}
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Project memory could not be saved.") from exc

@router.post("/feedback")
def save_learning_feedback(item: LearningFeedbackInput,
                           x_vector_collector_key: str = Header(default="", alias="X-Vector-Collector-Key")):
    _auth(x_vector_collector_key)
    try:
        with _connect() as conn:
            _ensure_schema(conn)
            row = conn.execute("""
                INSERT INTO learning_feedback
                    (subject_type, subject_id, outcome, feedback, test_output, project_key, approval_status)
                VALUES (%s,%s,%s,%s,%s,%s,'pending')
                RETURNING id, approval_status
            """, (item.subject_type, item.subject_id, item.outcome, item.feedback,
                  item.test_output, item.project_key)).fetchone()
        return {"saved": True, "id": row["id"], "approval_status": row["approval_status"]}
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Learning feedback could not be saved.") from exc

def retrieve_structured_brain_context(query: str, limit: int = 5, max_chars: int = 5000) -> str:
    """Rank matching structured records across kinds before assembling context."""
    from coding_quality import rank_references

    terms = list(dict.fromkeys(
        x for x in re.findall(r"[A-Za-z0-9_+#.-]{2,}", (query or "").lower())
        if x not in _STOP and x not in {"explain", "show", "give", "please", "tell", "me", "how", "what"}
    ))[:12]
    if not terms:
        return ""
    patterns = ["%" + term + "%" for term in terms]
    results = []
    with _connect() as conn:
        _ensure_schema(conn)
        for kind, table, fields in [
            ("concept", "programming_concepts", ["name", "description", "category", "framework", "language"]),
            ("code_example", "code_examples", ["title", "topic", "code", "framework", "language"]),
            ("error_solution", "error_solutions", ["error_name", "error_message", "cause", "solution", "framework", "language"]),
            ("source_document", "knowledge_documents", ["title", "content", "framework", "topic", "language"]),
        ]:
            clauses = ["COALESCE(" + field + ",'') ILIKE ANY(%s)" for field in fields]
            approved = (" AND permission_status='approved'" if table == "knowledge_documents"
                        else " AND verification_status NOT IN ('failed','rejected','retired','needs_review')")
            # All identifiers below come from the fixed table/field lists above.
            order = (" ORDER BY (CASE WHEN COALESCE(" + fields[0] +
                     ",'') ILIKE ANY(%s) THEN 4 ELSE 0 END + "
                     "CASE WHEN COALESCE(language,'') ILIKE ANY(%s) OR "
                     "COALESCE(framework,'') ILIKE ANY(%s) THEN 2 ELSE 0 END) DESC, updated_at DESC")
            rows = conn.execute(
                "SELECT * FROM " + table + " WHERE (" + " OR ".join(clauses) + ")" +
                approved + order + " LIMIT %s",
                [patterns] * len(fields) + [patterns, patterns, patterns, max(8, min(limit * 3, 36))],
            ).fetchall()
            for row in rows:
                title = row.get("title") or row.get("name") or row.get("error_name") or "Untitled"
                content = row.get("content") or row.get("description") or row.get("code") or row.get("error_message") or ""
                if table == "error_solutions":
                    content = str(content) + "\nCause: " + str(row.get("cause") or "") + "\nSolution: " + str(row.get("solution") or "")
                results.append({
                    "kind": kind, "id": row.get("id"), "title": title, "content": content,
                    "language": row.get("language"), "framework": row.get("framework"), "topic": row.get("topic"),
                    "url": row.get("source_url") or row.get("url") or "",
                    "status": row.get("verification_status") or row.get("permission_status") or "unspecified",
                })

    parts = ["STRUCTURED BRAIN REFERENCES RETRIEVED FROM VECTOR POSTGRESQL:"]
    used = len(parts[0])
    for record in rank_references(results, terms, max(1, min(limit, 12))):
        excerpt = str(record["content"])
        if len(excerpt) > 1200:
            excerpt = excerpt[:1200] + " [excerpt shortened]"
        item = (f"\n\n[{record['kind']} #{record['id']}] {record['title']}\n"
                f"Status: {record['status']}\nSource: {record['url'] or 'URL unavailable'}\nExcerpt: {excerpt}")
        if used + len(item) <= max_chars:
            parts.append(item)
            used += len(item)
    return "".join(parts) if len(parts) > 1 else ""


@router.get("/search")
def search_brain(q: str = Query(min_length=2, max_length=240),
                 limit: int = Query(default=10, ge=1, le=30)):
    terms = [x for x in re.findall(r"[A-Za-z0-9_+#.-]{2,}", q.lower()) if x not in _STOP][:10]
    if not terms:
        return {"query": q, "count": 0, "results": []}
    pattern = "%" + "%".join(terms[:3]) + "%"
    try:
        with _connect() as conn:
            _ensure_schema(conn)
            rows = conn.execute("""
                SELECT 'concept' AS kind, id, name AS title, description AS content,
                       source_url, verification_status AS status
                FROM programming_concepts
                WHERE (name ILIKE %s OR description ILIKE %s OR category ILIKE %s
                       OR COALESCE(language,'') ILIKE %s OR COALESCE(framework,'') ILIKE %s)
                UNION ALL
                SELECT 'code_example', id, title, LEFT(code,1800), source_url, verification_status
                FROM code_examples
                WHERE (title ILIKE %s OR topic ILIKE %s OR code ILIKE %s OR language ILIKE %s)
                UNION ALL
                SELECT 'error_solution', id, error_name, LEFT(error_message || E'\nCause: ' || cause || E'\nSolution: ' || solution,2200),
                       source_url, verification_status
                FROM error_solutions
                WHERE (error_name ILIKE %s OR error_message ILIKE %s OR cause ILIKE %s OR solution ILIKE %s)
                ORDER BY kind, title
                LIMIT %s
            """, (pattern, pattern, pattern, pattern, pattern,
                  pattern, pattern, pattern, pattern,
                  pattern, pattern, pattern, pattern, limit)).fetchall()
        return {"query": q, "count": len(rows), "results": rows,
                "keyless": True, "note": "Unverified and needs_review records are reference candidates, not validated fixes."}
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Structured brain search is unavailable.") from exc
