"""Optional local coding model for builds when Groq is rate-limited."""
import json
import os
import urllib.error
import urllib.request

from coding_quality import CODING_SYSTEM


def local_coding_response(prompt, max_tokens, json_mode, *, opener=urllib.request.urlopen):
    """Use a configured local OpenAI-compatible server without another API key."""
    base = os.getenv("LOCAL_CODING_MODEL_URL", "").strip().rstrip("/")
    model = os.getenv("LOCAL_CODING_MODEL", "").strip()
    if not base or not model:
        raise RuntimeError("Local coding fallback is not configured.")
    payload = {
        "model": model,
        "messages": [{"role": "system", "content": CODING_SYSTEM},
                     {"role": "user", "content": prompt}],
        "max_tokens": max_tokens,
        "temperature": 0.2,
    }
    if json_mode:
        payload["response_format"] = {"type": "json_object"}
    request = urllib.request.Request(
        base + "/chat/completions", data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"}, method="POST")
    with opener(request, timeout=180) as response:
        result = json.load(response)
    choice = result["choices"][0]
    if choice.get("finish_reason") == "length":
        raise RuntimeError("Local coding output was truncated. Split the task into smaller files.")
    answer = choice.get("message", {}).get("content")
    if not isinstance(answer, str) or not answer.strip():
        raise RuntimeError("Local coding model returned no text.")
    return answer.strip()
