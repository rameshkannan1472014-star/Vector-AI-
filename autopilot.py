"""Vector Autopilot: safe first-stage website reconnaissance.

This module performs an HTTP preview audit. It inventories interactive elements and
checks same-origin links. It does NOT click controls, deploy projects, or modify code;
those require a provisioned browser runner and deployment credentials.
"""
from __future__ import annotations

import ipaddress
import socket
import urllib.error
import urllib.parse
import urllib.request
from html.parser import HTMLParser
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, HttpUrl

router = APIRouter(prefix="/api/autopilot", tags=["Autopilot"])
MAX_HTML_BYTES = 1_500_000
MAX_LINK_CHECKS = 12
TIMEOUT_SECONDS = 10


class InspectRequest(BaseModel):
    url: HttpUrl


def _validate_public_url(value: str) -> urllib.parse.ParseResult:
    parsed = urllib.parse.urlparse(value)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("Only public HTTP or HTTPS websites can be inspected.")
    if parsed.username or parsed.password:
        raise ValueError("URLs containing credentials are not accepted.")
    host = parsed.hostname.rstrip(".").lower()
    if host in {"localhost", "localhost.localdomain"} or host.endswith(".local"):
        raise ValueError("Private or local network addresses cannot be inspected.")
    try:
        addresses = {item[4][0] for item in socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80), type=socket.SOCK_STREAM)}
    except OSError as exc:
        raise ValueError("The website hostname could not be resolved.") from exc
    if not addresses:
        raise ValueError("The website hostname has no public address.")
    for address in addresses:
        ip = ipaddress.ip_address(address)
        if not ip.is_global:
            raise ValueError("Private, local, and reserved network addresses cannot be inspected.")
    return parsed


class _SafeRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        try:
            _validate_public_url(newurl)
        except ValueError as exc:
            raise urllib.error.URLError(str(exc)) from exc
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class _Inventory(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.title_parts: list[str] = []
        self.in_title = False
        self.links: list[str] = []
        self.buttons: list[str] = []
        self.forms = 0
        self.inputs = 0
        self._button_label: list[str] | None = None

    def handle_starttag(self, tag: str, attrs):
        attrs = dict(attrs)
        if tag == "title":
            self.in_title = True
        elif tag == "a" and attrs.get("href"):
            self.links.append(attrs["href"])
        elif tag == "button":
            self.buttons.append(attrs.get("aria-label") or attrs.get("title") or attrs.get("type") or "button")
            self._button_label = []
        elif tag == "form":
            self.forms += 1
        elif tag in {"input", "textarea", "select"}:
            self.inputs += 1

    def handle_endtag(self, tag: str):
        if tag == "title":
            self.in_title = False
        elif tag == "button" and self._button_label is not None:
            label = " ".join(" ".join(self._button_label).split())
            if label:
                self.buttons[-1] = label[:100]
            self._button_label = None

    def handle_data(self, data: str):
        if self.in_title:
            self.title_parts.append(data)
        if self._button_label is not None:
            self._button_label.append(data)


def _request(url: str):
    _validate_public_url(url)
    opener = urllib.request.build_opener(_SafeRedirect())
    request = urllib.request.Request(
        url,
        headers={"User-Agent": "Vector-Autopilot-PreviewAudit/1.0", "Accept": "text/html,*/*;q=0.8"},
    )
    try:
        response = opener.open(request, timeout=TIMEOUT_SECONDS)
        final_url = response.geturl()
        _validate_public_url(final_url)
        data = response.read(MAX_HTML_BYTES + 1)
        if len(data) > MAX_HTML_BYTES:
            raise ValueError("The page is too large for this preview audit (limit 1.5 MB).")
        return response.status, response.headers.get_content_type(), final_url, data
    except urllib.error.HTTPError as exc:
        return exc.code, exc.headers.get_content_type() if exc.headers else "", url, b""
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise ValueError("The website could not be reached: " + str(exc.reason if isinstance(exc, urllib.error.URLError) else exc)) from exc


@router.post("/inspect")
def inspect_preview(payload: InspectRequest) -> dict[str, Any]:
    """Inspect a deployed preview and return evidence-based reconnaissance."""
    url = str(payload.url)
    try:
        status, content_type, final_url, body = _request(url)
        if not 200 <= status < 400:
            raise HTTPException(status_code=502, detail=f"The preview returned HTTP {status}.")
        if "html" not in (content_type or "").lower():
            raise HTTPException(status_code=415, detail="The preview URL did not return an HTML page.")
        text = body.decode("utf-8", errors="replace")
        inventory = _Inventory()
        inventory.feed(text)
        base = urllib.parse.urlparse(final_url)
        origin = (base.scheme, base.netloc)
        candidates: list[str] = []
        for href in inventory.links:
            absolute = urllib.parse.urljoin(final_url, href)
            parsed = urllib.parse.urlparse(absolute)
            if parsed.scheme not in {"http", "https"} or (parsed.scheme, parsed.netloc) != origin:
                continue
            clean = urllib.parse.urlunparse((parsed.scheme, parsed.netloc, parsed.path or "/", "", parsed.query, ""))
            if clean not in candidates and clean != final_url:
                candidates.append(clean)
            if len(candidates) >= MAX_LINK_CHECKS:
                break

        events = [
            {"phase": "launch", "label": "Preview endpoint reached", "detail": f"HTTP {status} · {final_url}", "status": "passed"},
            {"phase": "map", "label": "Page structure mapped", "detail": f"{len(inventory.links)} links · {len(inventory.buttons)} buttons · {inventory.forms} forms · {inventory.inputs} input controls", "status": "passed"},
        ]
        link_results = []
        for target in candidates:
            try:
                link_status, _, resolved, _ = _request(target)
                ok = 200 <= link_status < 400
                link_results.append({"url": target, "status_code": link_status, "ok": ok, "resolved_url": resolved})
            except ValueError as exc:
                link_results.append({"url": target, "ok": False, "error": str(exc)})
        broken = [item for item in link_results if not item["ok"]]
        events.append({
            "phase": "links",
            "label": "Internal navigation checked",
            "detail": f"{len(link_results) - len(broken)} passed · {len(broken)} need attention",
            "status": "passed" if not broken else "warning",
        })
        events.append({
            "phase": "limits",
            "label": "Browser interaction capability",
            "detail": "Not run in this first stage: real click, typing, screenshot, console and network inspection need a provisioned browser runner.",
            "status": "pending",
        })
        return {
            "status": "completed_with_limits",
            "url": final_url,
            "http_status": status,
            "title": " ".join(" ".join(inventory.title_parts).split())[:200],
            "inventory": {
                "links": len(inventory.links),
                "buttons": inventory.buttons[:50],
                "forms": inventory.forms,
                "input_controls": inventory.inputs,
            },
            "checked_links": link_results,
            "events": events,
            "limitations": [
                "This audit does not deploy a project.",
                "It inventories controls but does not click or submit them.",
                "It does not change source code or publish fixes.",
            ],
        }
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
