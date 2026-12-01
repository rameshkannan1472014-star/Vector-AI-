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


import asyncio
import os
import re
from urllib.parse import urlparse

from fastapi import Request


def _require_signed_in(request: Request) -> dict:
    """Only signed-in Vector users may start browser sessions."""
    try:
        from github_auth import current_user
        user = current_user(request)
    except Exception:
        user = None
    if not user or not user.get("login"):
        raise HTTPException(status_code=401, detail="Sign in to Vector before running browser checks.")
    return user


_SAFE_BUTTON_LABEL = re.compile(
    r"^(open|close|menu|home|settings|tab|next|previous|back|expand|collapse|show|hide|toggle|"
    r"navigation|profile|help|about|overview|dashboard)(\b|$)",
    re.IGNORECASE,
)
_UNSAFE_BUTTON_LABEL = re.compile(
    r"\b(delete|remove|erase|submit|send|publish|post|purchase|buy|pay|checkout|"
    r"transfer|invite|logout|log out|sign out|confirm|save changes)\b",
    re.IGNORECASE,
)


@router.post("/browser-check")
async def browser_check(payload: InspectRequest, request: Request) -> dict[str, Any]:
    """Run a bounded, read-only browser smoke test using a configured remote Chromium."""
    _require_signed_in(request)
    ws_endpoint = os.getenv("AUTOPILOT_BROWSER_WS", "").strip()
    ws_headers: dict[str, str] = {}
    if not ws_endpoint:
        cf_account = os.getenv("CLOUDFLARE_ACCOUNT_ID", "").strip()
        cf_token = os.getenv("CLOUDFLARE_API_TOKEN", "").strip()
        if cf_account and cf_token:
            ws_endpoint = (
                "wss://api.cloudflare.com/client/v4/accounts/"
                + cf_account
                + "/browser-run/devtools/browser?keep_alive=600000"
            )
            ws_headers["Authorization"] = "Bearer " + cf_token
    if not ws_endpoint:
        raise HTTPException(
            status_code=503,
            detail="Browser Run is not connected. Add CLOUDFLARE_ACCOUNT_ID and CLOUDFLARE_API_TOKEN as Render environment variables, or configure AUTOPILOT_BROWSER_WS.",
        )
    try:
        from playwright.async_api import async_playwright
    except Exception as exc:
        raise HTTPException(status_code=503, detail="The Playwright browser client is not installed.") from exc

    target = str(payload.url)
    try:
        _validate_public_url(target)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    events: list[dict[str, str]] = []
    errors: list[str] = []
    click_results: list[dict[str, str]] = []
    screenshot_b64 = ""
    final_url = target
    title = ""
    async with async_playwright() as p:
        browser = None
        try:
            browser = await p.chromium.connect_over_cdp(ws_endpoint, headers=ws_headers, timeout=15000)
            context = await browser.new_context(
                viewport={"width": 1280, "height": 800},
                ignore_https_errors=False,
            )
            page = await context.new_page()
            page.set_default_timeout(3500)
            page.on("pageerror", lambda error: errors.append(str(error)[:500]))
            page.on("console", lambda msg: errors.append("Console error: " + msg.text[:400]) if msg.type == "error" else None)

            async def guard_route(route):
                try:
                    _validate_public_url(route.request.url)
                    await route.continue_()
                except Exception:
                    await route.abort()

            await page.route("**/*", guard_route)
            events.append({"phase": "browser", "label": "Remote browser connected", "detail": "Chromium session established.", "status": "passed"})
            response = await page.goto(target, wait_until="domcontentloaded", timeout=20000)
            final_url = page.url
            _validate_public_url(final_url)
            title = (await page.title())[:200]
            events.append({
                "phase": "navigate",
                "label": "Preview loaded in Chromium",
                "detail": f"HTTP {response.status if response else 'unknown'} · {final_url}",
                "status": "passed" if response and response.status < 400 else "warning",
            })

            candidates = await page.locator("button, [role='button'], a").evaluate_all(
                """els => els.map((el, i) => ({
                    i, tag: el.tagName.toLowerCase(),
                    label: (el.getAttribute('aria-label') || el.innerText || el.getAttribute('title') || '').trim().replace(/\\s+/g, ' ').slice(0, 90),
                    disabled: !!el.disabled || el.getAttribute('aria-disabled') === 'true',
                    href: el.tagName.toLowerCase() === 'a' ? el.getAttribute('href') : null
                })).slice(0, 100)"""
            )
            safe = [
                item for item in candidates
                if item["label"]
                and _SAFE_BUTTON_LABEL.search(item["label"])
                and not _UNSAFE_BUTTON_LABEL.search(item["label"])
                and not item["disabled"]
            ][:5]
            events.append({
                "phase": "controls",
                "label": "Safe interface controls identified",
                "detail": f"{len(candidates)} controls inspected · {len(safe)} low-risk navigation controls selected.",
                "status": "passed",
            })
            for item in safe:
                try:
                    locator = page.locator("button, [role='button'], a").nth(item["i"])
                    await locator.click(timeout=2500)
                    await page.wait_for_timeout(250)
                    _validate_public_url(page.url)
                    click_results.append({"label": item["label"], "result": "clicked", "url": page.url})
                except Exception as exc:
                    click_results.append({"label": item["label"], "result": "not completed", "detail": str(exc)[:180]})
            events.append({
                "phase": "interaction",
                "label": "Low-risk navigation controls exercised",
                "detail": f"{sum(x['result'] == 'clicked' for x in click_results)} clicked · {sum(x['result'] != 'clicked' for x in click_results)} not completed. Destructive and submit actions were skipped.",
                "status": "passed" if all(x["result"] == "clicked" for x in click_results) else "warning",
            })
            screenshot = await page.screenshot(type="jpeg", quality=55, full_page=False)
            import base64
            screenshot_b64 = base64.b64encode(screenshot).decode("ascii")
            events.append({
                "phase": "diagnostics",
                "label": "Browser diagnostics captured",
                "detail": f"{len(errors)} JavaScript or console error(s) · screenshot captured.",
                "status": "warning" if errors else "passed",
            })
            await context.close()
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(status_code=502, detail="Browser test could not complete: " + str(exc)[:300]) from exc
        finally:
            if browser:
                try:
                    await browser.close()
                except Exception:
                    pass

    return {
        "status": "browser_test_completed",
        "url": final_url,
        "title": title,
        "events": events,
        "click_results": click_results,
        "javascript_errors": errors[:30],
        "screenshot_jpeg_base64": screenshot_b64,
        "limitations": [
            "Only clearly labeled, low-risk navigation controls are clicked.",
            "Forms, purchases, publishing, sending, deleting, and other consequential actions are never submitted.",
            "This test diagnoses issues but does not edit source code or deploy a repair.",
        ],
    }
