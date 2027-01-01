"""API-free deterministic code selection from Vector's PostgreSQL knowledge brain.

This component retrieves stored code examples and ranks them with transparent
lexical/metadata rules. It never calls an LLM, embedding service, or other
external AI API, and it never executes selected code.
"""
import re
from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from coding_knowledge import _connect, _ensure_schema

router = APIRouter(prefix="/api/code-agent", tags=["api-free-code-agent"])

_STOP_WORDS = {
    "add", "and", "app", "application", "build", "create", "for", "from",
    "implement", "into", "make", "me", "please", "endpoint", "the", "this", "to", "using",
    "use", "with", "write", "code", "feature", "function", "work",
}


class CodeSelectionRequest(BaseModel):
    task: str = Field(min_length=3, max_length=3000)
    language: Optional[str] = Field(default=None, max_length=80)
    framework: Optional[str] = Field(default=None, max_length=120)
    limit: int = Field(default=5, ge=1, le=15)


def _terms(value: str) -> list[str]:
    """Keep useful programming identifiers while dropping common task words."""
    found = re.findall(r"[A-Za-z][A-Za-z0-9_+#.-]{1,}", value or "")
    return list(dict.fromkeys(
        token.lower() for token in found
        if token.lower() not in _STOP_WORDS
    ))[:18]


def _rank_example(row: dict, terms: list[str], language: str, framework: str,
                  task: str) -> tuple[float, list[str]]:
    title = str(row.get("title") or "").lower()
    topic = str(row.get("topic") or "").lower()
    code = str(row.get("code") or "").lower()
    row_language = str(row.get("language") or "").lower()
    row_framework = str(row.get("framework") or "").lower()
    explanation = str(row.get("explanation") or "").lower()
    corpus = " ".join((title, topic, code, row_language, row_framework, explanation))
    matched = [term for term in terms if term in corpus]
    title_matches = [term for term in terms if term in title or term in topic]
    score = (len(matched) / max(1, len(terms))) * 60
    score += min(24, len(title_matches) * 8)
    if language and row_language == language.lower():
        score += 12
    if framework and row_framework == framework.lower():
        score += 16
    if task.strip().lower() in title:
        score += 20
    return round(min(score, 100), 2), matched


def select_code_examples(task: str, language: str = "", framework: str = "",
                         limit: int = 5) -> dict:
    """Return ranked, attributed code examples without generating new code."""
    terms = _terms(task)
    if not terms:
        return {
            "engine": "vector_postgresql_code_selector",
            "external_ai_api_used": False,
            "query_terms": [],
            "count": 0,
            "selected": [],
            "message": "The task did not contain searchable programming terms.",
        }

    clauses = []
    params = []
    searchable_fields = ("title", "topic", "code", "language", "framework", "explanation")
    for term in terms:
        pattern = f"%{term}%"
        clauses.append("(" + " OR ".join(f"COALESCE({field}, '') ILIKE %s" for field in searchable_fields) + ")")
        params.extend([pattern] * len(searchable_fields))

    sql = """
        SELECT id, title, language, framework, topic, code, explanation,
               source_url, license_name, verification_status, updated_at
        FROM code_examples
        WHERE """ + " OR ".join(clauses) + """
        ORDER BY updated_at DESC
        LIMIT %s
    """
    params.append(max(20, min(int(limit) * 8, 120)))

    try:
        with _connect() as conn:
            _ensure_schema(conn)
            rows = conn.execute(sql, params).fetchall()
    except Exception as exc:
        raise HTTPException(
            status_code=503,
            detail="Vector's PostgreSQL code-example store is unavailable.",
        ) from exc

    ranked = []
    for row in rows:
        score, matched = _rank_example(row, terms, language, framework, task)
        code = str(row.get("code") or "").strip()
        if not code:
            continue
        ranked.append((score, len(matched), row, matched))
    ranked.sort(key=lambda item: (item[0], item[1]), reverse=True)

    selected = []
    seen_hashes = set()
    for score, _, row, matched in ranked:
        code = str(row.get("code") or "").strip()
        fingerprint = re.sub(r"\s+", "", code)
        if fingerprint in seen_hashes:
            continue
        seen_hashes.add(fingerprint)
        selected.append({
            "id": row.get("id"),
            "title": row.get("title") or "Untitled code example",
            "language": row.get("language") or "",
            "framework": row.get("framework") or "",
            "topic": row.get("topic") or "",
            "code": code[:12000],
            "explanation": str(row.get("explanation") or "")[:1200],
            "source_url": row.get("source_url") or "",
            "license": row.get("license_name") or "unspecified",
            "verification_status": row.get("verification_status") or "unverified",
            "relevance_score": score,
            "matched_terms": matched,
        })
        if len(selected) >= limit:
            break

    return {
        "engine": "vector_postgresql_code_selector",
        "external_ai_api_used": False,
        "code_generated_by_model": False,
        "query_terms": terms,
        "count": len(selected),
        "selected": selected,
        "message": (
            "These are existing database examples ranked by deterministic matching. "
            "They have not been rewritten, combined, or executed by this selector."
            if selected else
            "No matching stored code examples were found. No external AI fallback was called."
        ),
    }


@router.post("/select")
def select_code(request: CodeSelectionRequest):
    """Select relevant stored code examples for a coding task."""
    return select_code_examples(
        request.task,
        language=request.language or "",
        framework=request.framework or "",
        limit=request.limit,
    )
