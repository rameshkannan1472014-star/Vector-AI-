"""Safe multi-language repository inspection helpers for Vector IDE."""
from __future__ import annotations

import ast
import json
import os
from collections import Counter
from typing import Any

EXTENSIONS = {
    ".py": "Python", ".pyi": "Python", ".js": "JavaScript", ".jsx": "JavaScript/React",
    ".mjs": "JavaScript", ".cjs": "JavaScript", ".ts": "TypeScript", ".tsx": "TypeScript/React",
    ".html": "HTML", ".htm": "HTML", ".css": "CSS", ".scss": "SCSS",
    ".java": "Java", ".c": "C", ".h": "C/C++", ".cpp": "C++", ".cc": "C++",
    ".hpp": "C++", ".cs": "C#", ".go": "Go", ".rs": "Rust", ".php": "PHP",
    ".rb": "Ruby", ".swift": "Swift", ".kt": "Kotlin", ".kts": "Kotlin",
    ".sql": "SQL", ".sh": "Shell", ".json": "JSON", ".yml": "YAML",
    ".yaml": "YAML", ".xml": "XML", ".md": "Markdown",
}
SKIP_PARTS = {".git", "node_modules", "vendor", "dist", "build", "__pycache__", ".venv"}
SKIP_NAMES = {".env", ".env.local", ".env.production", "secrets.json", "id_rsa", "id_ed25519"}


def is_safe_source_path(path: str) -> bool:
    normalized = (path or "").replace("\\", "/").strip("/")
    parts = normalized.split("/")
    name = parts[-1].lower() if parts else ""
    return bool(normalized) and not normalized.startswith("/") and all(
        part not in ("", ".", "..") and part.lower() not in SKIP_PARTS for part in parts
    ) and name not in SKIP_NAMES and not name.startswith(".env") and not any(
        marker in name for marker in ("secret", "credential", "private_key")
    )


def language_for_path(path: str) -> str:
    name = (path or "").rsplit("/", 1)[-1]
    if name == "Dockerfile":
        return "Dockerfile"
    if name in {"Makefile", "makefile"}:
        return "Makefile"
    return EXTENSIONS.get(os.path.splitext(name)[1].lower(), "Other")


def inspect_project(files: list[dict[str, Any]]) -> dict[str, Any]:
    languages: Counter[str] = Counter()
    diagnostics: list[dict[str, str]] = []
    safe_files = []
    preview_path = None
    frameworks = set()

    for item in files:
        path = str(item.get("path") or "")
        if not is_safe_source_path(path):
            continue
        content = item.get("content")
        if not isinstance(content, str):
            continue
        language = language_for_path(path)
        if language != "Other":
            languages[language] += 1
        safe_files.append({"path": path, "language": language, "content": content})
        lower = path.lower()
        if lower.endswith((".html", ".htm")) and preview_path is None:
            preview_path = path
        if lower.endswith("package.json"):
            try:
                package = json.loads(content)
                deps = {**(package.get("dependencies") or {}), **(package.get("devDependencies") or {})}
                for dep, label in (("react", "React"), ("next", "Next.js"), ("vite", "Vite"), ("vue", "Vue"), ("svelte", "Svelte"), ("express", "Express")):
                    if dep in deps:
                        frameworks.add(label)
            except (ValueError, TypeError):
                diagnostics.append({"level": "warning", "file": path, "message": "package.json is not valid JSON."})
        if lower.endswith(".py"):
            try:
                ast.parse(content, filename=path)
            except SyntaxError as exc:
                diagnostics.append({"level": "error", "file": path, "message": f"Python syntax error at line {exc.lineno or '?'}: {exc.msg}"})
        if lower.endswith((".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx")):
            # No JavaScript runtime is invoked by the inspection endpoint.
            if "\x00" in content:
                diagnostics.append({"level": "warning", "file": path, "message": "File contains a NUL byte and may not be valid source text."})

    return {
        "languages": dict(languages),
        "frameworks": sorted(frameworks),
        "files": [{"path": x["path"], "language": x["language"], "content": x["content"]} for x in safe_files],
        "diagnostics": diagnostics,
        "preview_path": preview_path,
        "checks": {"python_ast": "run" if any(x["path"].lower().endswith(".py") for x in safe_files) else "not_applicable",
                   "javascript_runtime": "not_run", "native_compilation": "not_run"},
        "execution_safety": "Source is inspected as text only. Repository code is not executed on the production server.",
    }
