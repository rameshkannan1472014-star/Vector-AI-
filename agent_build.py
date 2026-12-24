"""Safe GitHub-backed build workflow for Vector AI.

Generated changes are committed to an isolated branch and proposed as a PR.
This module never executes generated code or shell commands on the web server.
"""
import base64
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from typing import Any

MAX_FILES = 12
MAX_FILE_CHARS = 100_000
MAX_TOTAL_CHARS = 300_000
BLOCKED_PARTS = {".git", ".github/workflows", "__pycache__", "node_modules"}
BLOCKED_NAMES = {".env", ".env.local", ".env.production", "secrets.json", "id_rsa"}


def is_chat_build_request(prompt: str) -> bool:
    """Identify a software build request that explicitly asks for a branch or PR."""
    text = prompt or ""
    has_action = bool(re.search(r"\b(build|create|generate|implement|make)\b", text, re.I))
    has_target = bool(re.search(r"\b(app|application|website|web\s+app|project|calculator|game|software|tool)\b", text, re.I))
    has_delivery = bool(re.search(r"\b(pull\s+request|pull-request|\bpr\b|new\s+branch|create\s+(?:a\s+)?branch)\b", text, re.I))
    return has_action and has_target and has_delivery


def extract_repository_from_context(context: str) -> str:
    """Read the explicitly selected owner/repository from Vector's workspace context."""
    match = re.search(r"CURRENT_REPO\s*:\s*([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)", context or "", re.I)
    return match.group(1) if match else ""


def parse_build_spec(raw: str) -> dict[str, Any]:
    text = (raw or "").strip()
    fence = chr(96) * 3
    if text.startswith(fence):
        lines = text.splitlines()
        if lines and lines[0].startswith(fence):
            lines = lines[1:]
        if lines and lines[-1].strip() == fence:
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("The coding model did not return a JSON build specification.")
    try:
        spec = json.loads(text[start:end + 1])
    except json.JSONDecodeError as exc:
        raise ValueError("The coding model returned invalid JSON; no repository changes were made.") from exc
    if not isinstance(spec, dict):
        raise ValueError("Build specification must be a JSON object.")
    files = spec.get("files")
    if not isinstance(files, list) or not files:
        raise ValueError("The coding model did not provide any files.")
    if len(files) > MAX_FILES:
        raise ValueError(f"A build may contain at most {MAX_FILES} files.")
    normalized, seen, total = [], set(), 0
    for item in files:
        if not isinstance(item, dict):
            raise ValueError("Each generated file must contain a path and content.")
        path = str(item.get("path") or "").replace("\\", "/").strip()
        body = item.get("content")
        if not path or path.startswith("/") or any(p in ("", ".", "..") for p in path.split("/")):
            raise ValueError("A generated file has an unsafe repository path.")
        lower = path.lower()
        if lower in BLOCKED_NAMES or lower.split("/")[-1].startswith(".env") or lower.startswith(".github/workflows/") or any(part in BLOCKED_PARTS for part in lower.split("/")):
            raise ValueError("The build attempted to modify a protected path.")
        if not re.fullmatch(r"[A-Za-z0-9._/@+-]+", path):
            raise ValueError("A generated file path contains unsupported characters.")
        if path in seen:
            raise ValueError("The build contains a duplicate file path.")
        if not isinstance(body, str) or not body.strip():
            raise ValueError(f"Generated file {path} is empty.")
        if len(body) > MAX_FILE_CHARS:
            raise ValueError(f"Generated file {path} exceeds the size limit.")
        total += len(body)
        if total > MAX_TOTAL_CHARS:
            raise ValueError("The generated build exceeds the total size limit.")
        seen.add(path)
        normalized.append({"path": path, "content": body})
    return {
        "title": str(spec.get("title") or "Vector AI generated project update").strip()[:120],
        "summary": str(spec.get("summary") or "").strip()[:4000],
        "files": normalized,
        "tests_summary": str(spec.get("tests_summary") or "")[:2000],
    }


def _github_call(token: str, method: str, endpoint: str, payload: dict | None = None) -> dict:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {
        "Accept": "application/vnd.github+json",
        "Authorization": "Bearer " + token,
        "User-Agent": "Vector-AI",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(
        "https://api.github.com" + endpoint, data=data, headers=headers, method=method
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as response:
            raw = response.read().decode("utf-8")
            return json.loads(raw) if raw.strip() else {}
    except urllib.error.HTTPError as exc:
        detail = "GitHub rejected the request (HTTP " + str(exc.code) + ")."
        try:
            message = json.loads(exc.read().decode("utf-8", errors="replace")).get("message")
            if message:
                detail += " " + str(message)[:180]
        except Exception:
            pass
        raise RuntimeError(detail) from exc
    except Exception as exc:
        raise RuntimeError("GitHub request failed: " + type(exc).__name__) from exc


def publish_build_as_pull_request(repository: str, base_branch: str, spec: dict[str, Any], token: str) -> dict[str, Any]:
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repository or ""):
        raise ValueError("Repository must use owner/name format.")
    if not token:
        raise ValueError("Sign in with GitHub before asking Vector to edit a repository.")
    repo_info = _github_call(token, "GET", "/repos/" + repository)
    default_branch = repo_info.get("default_branch") or "main"
    base = (base_branch or default_branch).strip()
    if not re.fullmatch(r"[A-Za-z0-9._/-]{1,120}", base) or ".." in base:
        raise ValueError("The base branch name is invalid.")
    ref = _github_call(token, "GET", "/repos/" + repository + "/git/ref/heads/" + urllib.parse.quote(base, safe="/"))
    base_sha = (ref.get("object") or {}).get("sha")
    if not base_sha:
        raise RuntimeError("GitHub did not return the base branch commit.")
    branch = "vector-agent/build-" + str(int(time.time())) + "-" + uuid.uuid4().hex[:6]
    _github_call(token, "POST", "/repos/" + repository + "/git/refs", {
        "ref": "refs/heads/" + branch, "sha": base_sha
    })
    for item in spec["files"]:
        path = urllib.parse.quote(item["path"], safe="/")
        endpoint = "/repos/" + repository + "/contents/" + path
        existing_sha = None
        try:
            existing = _github_call(token, "GET", endpoint + "?ref=" + urllib.parse.quote(branch, safe=""))
            existing_sha = existing.get("sha")
        except RuntimeError as exc:
            if "HTTP 404" not in str(exc):
                raise
        payload = {
            "message": ("Vector AI: update " if existing_sha else "Vector AI: add ") + item["path"],
            "content": base64.b64encode(item["content"].encode("utf-8")).decode("ascii"),
            "branch": branch,
        }
        if existing_sha:
            payload["sha"] = existing_sha
        _github_call(token, "PUT", endpoint, payload)
    body = (
        "## Vector AI build proposal\n\n" + (spec.get("summary") or "Generated implementation changes.")
        + "\n\n### Files changed\n"
        + "\n".join("- " + item["path"] for item in spec["files"])
        + "\n\n### Validation\n"
        + (spec.get("tests_summary") or "Configured GitHub Actions checks will run on this pull request.")
        + "\n\nSafety: this is an isolated branch. Review the diff and CI results before merging."
    )
    pr = _github_call(token, "POST", "/repos/" + repository + "/pulls", {
        "title": spec["title"], "head": branch, "base": base, "body": body
    })
    return {
        "status": "pull_request_created",
        "branch": branch,
        "pull_request_url": pr.get("html_url", ""),
        "pull_request_number": pr.get("number"),
        "files_changed": len(spec["files"]),
        "tests_executed": False,
        "message": "Changes are proposed for review. GitHub Actions results must be checked before merging.",
    }
