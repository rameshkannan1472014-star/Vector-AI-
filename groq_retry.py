"""Bounded retries for provider rate limits in coding requests."""
import re
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime


class ProviderRateLimitError(RuntimeError):
    """A provider rate limit remains after the permitted wait."""


def _is_rate_limit(error):
    response = getattr(error, "response", None)
    status = getattr(error, "status_code", None) or getattr(response, "status_code", None)
    if status is not None:
        return status == 429
    message = str(error).lower()
    return any(term in message for term in ("rate_limit_exceeded", "requests per minute",
                                           "tokens per minute", "too many requests"))


def _retry_delay(error, fallback):
    response = getattr(error, "response", None)
    headers = getattr(response, "headers", {}) or {}
    value = headers.get("retry-after") or headers.get("Retry-After")
    if value is not None:
        try:
            return max(0.0, float(value))
        except (TypeError, ValueError):
            try:
                when = parsedate_to_datetime(str(value))
                return max(0.0, (when - datetime.now(timezone.utc)).total_seconds())
            except (TypeError, ValueError, OverflowError):
                pass
    match = re.search(r"retry after (\d+(?:\.\d+)?) seconds?", str(error), re.I)
    return float(match.group(1)) if match else float(fallback)


def run_with_groq_retry(operation, *, sleep=time.sleep, max_wait=20.0, max_attempts=3):
    """Honor Retry-After within a bounded total wait, then surface the limit."""
    waited = 0.0
    for attempt in range(max(1, max_attempts)):
        try:
            return operation()
        except Exception as error:
            if not _is_rate_limit(error):
                raise
            delay = _retry_delay(error, 2 ** (attempt + 1))
            if attempt + 1 >= max_attempts or waited + delay > max_wait:
                raise ProviderRateLimitError(
                    f"Groq rate limit reached. Retry after {max(1, int(delay + 0.999))} seconds. "
                    "The request was stopped after bounded retries."
                ) from error
            sleep(delay)
            waited += delay
