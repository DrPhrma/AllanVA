"""Allow-listed, approval-gated browser UI automation through a local Chrome CDP port.

Requires optional Playwright and an already-running Chromium browser with remote
debugging bound to loopback. No remote CDP endpoint is accepted.
"""
from __future__ import annotations

import json
import os
import re
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlparse

CONFIG_DIR = Path.home() / ".allanva"
CONFIG_FILE = CONFIG_DIR / "browser_allowlist.json"
DEFAULT_CDP = "http://127.0.0.1:9222"
MAX_TEXT = 8000


class BrowserError(RuntimeError):
    pass


def _host(value: str) -> str:
    host = str(value or "").strip().lower().rstrip(".")
    if not host or len(host) > 253 or any(ch in host for ch in "/:@?#"):
        raise BrowserError("Enter a valid exact hostname, without a URL or wildcard.")
    if host in {"localhost", "localhost.localdomain"} or re.fullmatch(r"\d+(?:\.\d+){3}", host):
        raise BrowserError("Private, loopback and numeric IP hosts cannot be allow-listed.")
    if not re.fullmatch(r"(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)(?:\.(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?))*", host):
        raise BrowserError("Hostname format is invalid.")
    return host.encode("idna").decode("ascii")


def allowed_hosts() -> list[str]:
    try:
        if CONFIG_DIR.is_symlink() or CONFIG_FILE.is_symlink():
            return []
        data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        hosts = data.get("allowed_hosts", []) if isinstance(data, dict) else []
        return sorted({_host(item) for item in hosts if isinstance(item, str)})
    except FileNotFoundError:
        return []
    except (OSError, ValueError, TypeError, BrowserError):
        return []


def update_allowlist(host: str, allow: bool = True) -> dict:
    name = _host(host)
    hosts = set(allowed_hosts())
    if allow:
        hosts.add(name)
    else:
        hosts.discard(name)
    if CONFIG_DIR.exists() and CONFIG_DIR.is_symlink():
        raise BrowserError("Refusing to update a browser allow-list through a symlinked directory.")
    CONFIG_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(CONFIG_DIR, 0o700)
    if CONFIG_FILE.is_symlink():
        raise BrowserError("Refusing to replace a symlinked browser allow-list file.")
    temp = CONFIG_FILE.with_suffix(".tmp")
    if temp.is_symlink():
        raise BrowserError("Refusing to write through a symlinked browser allow-list temporary file.")
    temp.write_text(json.dumps({"allowed_hosts": sorted(hosts)}, indent=2) + "\n",
                    encoding="utf-8")
    os.chmod(temp, 0o600)
    temp.replace(CONFIG_FILE)
    os.chmod(CONFIG_FILE, 0o600)
    return {"ok": True, "allowed_hosts": sorted(hosts)}


def _endpoint() -> str:
    endpoint = os.environ.get("ALLANVA_BROWSER_CDP", DEFAULT_CDP).strip()
    parsed = urlparse(endpoint)
    if (parsed.scheme != "http" or parsed.username or parsed.password
            or parsed.path not in ("", "/") or parsed.query or parsed.fragment
            or parsed.hostname not in {"127.0.0.1", "localhost", "::1"}):
        raise BrowserError("Browser CDP must be an unauthenticated loopback HTTP endpoint.")
    try:
        port = parsed.port or 9222
    except ValueError as exc:
        raise BrowserError("Browser CDP port is invalid.") from exc
    if not 1 <= port <= 65535:
        raise BrowserError("Browser CDP port is invalid.")
    hostpart = "[" + parsed.hostname + "]" if ":" in parsed.hostname else parsed.hostname
    return f"http://{hostpart}:{port}"


def _playwright():
    try:
        from playwright.sync_api import sync_playwright
        return sync_playwright
    except ImportError as exc:
        raise BrowserError("Optional Playwright is not installed. Browser automation is unavailable until its supported Termux installation is configured.") from exc


def _page(browser, page_index: int = 0):
    pages = []
    for context in browser.contexts:
        pages.extend(context.pages)
    if not pages:
        raise BrowserError("No browser tabs are open.")
    if isinstance(page_index, bool) or not isinstance(page_index, int) or not 0 <= page_index < len(pages):
        raise BrowserError(f"page_index must be from 0 to {len(pages)-1}.")
    return pages[page_index], pages


@contextmanager
def _guarded_page(page, hosts: set[str]):
    def guard(route):
        url = route.request.url
        parsed = urlparse(url)
        if parsed.scheme in {"data", "blob"}:
            route.continue_()
            return
        host = (parsed.hostname or "").lower().rstrip(".")
        if parsed.scheme not in {"http", "https"} or host not in hosts:
            route.abort()
            return
        try:
            from nexus.webfiles import _public
            error = _public(url)
        except Exception:
            error = "Public destination validation failed."
        if error:
            route.abort()
        else:
            route.continue_()
    page.route("**/*", guard)
    try:
        yield
    finally:
        try:
            page.unroute("**/*", guard)
        except Exception:
            pass


def _connected(callback):
    hosts = set(allowed_hosts())
    if not hosts:
        raise BrowserError("No browser domains are allow-listed. Add one with /browser allow DOMAIN.")
    sync_playwright = _playwright()
    endpoint = _endpoint()
    with sync_playwright() as playwright:
        try:
            browser = playwright.chromium.connect_over_cdp(endpoint, timeout=5000)
        except Exception as exc:
            raise BrowserError("Could not connect to local Chrome CDP. Start a supported browser with loopback remote debugging enabled. " + type(exc).__name__) from exc
        try:
            return callback(browser, hosts)
        finally:
            try:
                browser.close()
            except Exception:
                pass


def browser_status(_: dict | None = None) -> dict:
    hosts = allowed_hosts()
    try:
        endpoint = _endpoint()
    except BrowserError as exc:
        return {"ok": False, "error": str(exc), "allowed_hosts": hosts}
    try:
        sync_playwright = _playwright()
    except BrowserError as exc:
        return {"ok": False, "error": str(exc), "endpoint": endpoint,
                "allowed_hosts": hosts}
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.connect_over_cdp(endpoint, timeout=2500)
            try:
                pages = []
                allowed = set(hosts)
                for context in browser.contexts:
                    for page in context.pages:
                        host = (urlparse(page.url).hostname or "").lower().rstrip(".")
                        if host in allowed:
                            pages.append({"url": page.url[:500], "title": page.title()[:200]})
                return {"ok": True, "connected": True, "endpoint": endpoint,
                        "allowed_hosts": hosts, "pages": pages[:20]}
            finally:
                browser.close()
    except Exception as exc:
        return {"ok": False, "connected": False, "endpoint": endpoint,
                "allowed_hosts": hosts, "error": type(exc).__name__}


def browser_navigate(args: dict) -> dict:
    url = str(args.get("url") or "").strip()
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower().rstrip(".")
    if parsed.scheme != "https" or host not in set(allowed_hosts()) or parsed.username or parsed.password:
        return {"ok": False, "error": "Navigation requires HTTPS to an exact allow-listed hostname."}
    page_index = args.get("page_index", 0)
    def action(browser, hosts):
        page, pages = _page(browser, page_index)
        with _guarded_page(page, hosts):
            response = page.goto(url, wait_until="domcontentloaded", timeout=20000)
            return {"ok": bool(response and response.ok), "url": page.url[:1000],
                    "title": page.title()[:200],
                    "status": response.status if response else None,
                    "pages_open": len(pages)}
    return _connected(action)


def browser_snapshot(args: dict) -> dict:
    page_index = args.get("page_index", 0)
    def action(browser, hosts):
        page, _ = _page(browser, page_index)
        with _guarded_page(page, hosts):
            if (urlparse(page.url).hostname or "").lower().rstrip(".") not in hosts:
                raise BrowserError("Current tab is not on an allow-listed hostname.")
            title = page.title()
            text = page.locator("body").inner_text(timeout=10000)
            return {"ok": True, "url": page.url[:1000], "title": title[:200],
                    "text": text[:MAX_TEXT], "truncated": len(text) > MAX_TEXT}
    return _connected(action)


def _unique_visible(page, selector: str):
    if not isinstance(selector, str) or not selector.strip() or len(selector) > 300:
        raise BrowserError("A CSS selector from 1 to 300 characters is required.")
    locator = page.locator(selector)
    count = locator.count()
    if count != 1:
        raise BrowserError(f"Selector must match exactly one element, found {count}.")
    if not locator.is_visible():
        raise BrowserError("The selected element is not visible.")
    return locator


def browser_click(args: dict) -> dict:
    page_index = args.get("page_index", 0)
    selector = args.get("selector", "")
    def action(browser, hosts):
        page, _ = _page(browser, page_index)
        with _guarded_page(page, hosts):
            if (urlparse(page.url).hostname or "").lower().rstrip(".") not in hosts:
                raise BrowserError("Current tab is not on an allow-listed hostname.")
            locator = _unique_visible(page, selector)
            locator.click(timeout=10000)
            return {"ok": True, "clicked": selector[:300], "url": page.url[:1000]}
    return _connected(action)


def browser_fill(args: dict) -> dict:
    page_index = args.get("page_index", 0)
    selector = args.get("selector", "")
    value = args.get("value", "")
    if not isinstance(value, str) or len(value) > 1000:
        return {"ok": False, "error": "value must be text no longer than 1000 characters."}
    def action(browser, hosts):
        page, _ = _page(browser, page_index)
        with _guarded_page(page, hosts):
            if (urlparse(page.url).hostname or "").lower().rstrip(".") not in hosts:
                raise BrowserError("Current tab is not on an allow-listed hostname.")
            locator = _unique_visible(page, selector)
            kind = locator.evaluate("(el) => (el.tagName + ':' + (el.getAttribute('type') || '')).toLowerCase()")
            if kind not in {"input:text", "input:search", "input:url", "textarea:"}:
                raise BrowserError("Only visible text, search, URL and textarea fields can be filled. Password/file/hidden fields are blocked.")
            locator.fill(value, timeout=10000)
            return {"ok": True, "filled": selector[:300], "characters": len(value)}
    return _connected(action)


def browser_press(args: dict) -> dict:
    page_index = args.get("page_index", 0)
    selector = args.get("selector", "")
    key = str(args.get("key") or "")
    if key not in {"Enter", "Tab", "Escape", "ArrowDown", "ArrowUp", "Home", "End", "PageDown", "PageUp", "Space"}:
        return {"ok": False, "error": "Unsupported key. Use Enter, Tab, Escape, arrows, Home, End, PageDown, PageUp or Space."}
    def action(browser, hosts):
        page, _ = _page(browser, page_index)
        with _guarded_page(page, hosts):
            if (urlparse(page.url).hostname or "").lower().rstrip(".") not in hosts:
                raise BrowserError("Current tab is not on an allow-listed hostname.")
            locator = _unique_visible(page, selector)
            locator.press(key, timeout=10000)
            return {"ok": True, "pressed": key, "selector": selector[:300]}
    return _connected(action)


def _schema(name, description, properties, required=()):
    return {"type": "function", "function": {
        "name": name, "description": description,
        "parameters": {"type": "object", "properties": properties,
                       "required": list(required)}}}


SCHEMAS = [
    _schema("browser_status", "Check optional local browser automation readiness and the explicitly allow-listed domains. Read-only.", {}),
    _schema("browser_navigate", "Navigate an existing browser tab to an HTTPS page on an exact user-allow-listed hostname. Requires user approval.", {"url": {"type": "string"}, "page_index": {"type": "integer"}}, ["url"]),
    _schema("browser_snapshot", "Read visible page text from an existing tab on an allow-listed hostname. Requires user approval because page content may be private.", {"page_index": {"type": "integer"}}),
    _schema("browser_click", "Click one visible, uniquely selected element on an allow-listed page. Requires user approval.", {"selector": {"type": "string"}, "page_index": {"type": "integer"}}, ["selector"]),
    _schema("browser_fill", "Fill a visible text/search/URL/textarea field on an allow-listed page. Password and file fields are blocked. Requires user approval.", {"selector": {"type": "string"}, "value": {"type": "string"}, "page_index": {"type": "integer"}}, ["selector", "value"]),
    _schema("browser_press", "Press a limited navigation key on one visible, uniquely selected element. Requires user approval.", {"selector": {"type": "string"}, "key": {"type": "string"}, "page_index": {"type": "integer"}}, ["selector", "key"]),
]
TOOLS = {
    "browser_status": browser_status,
    "browser_navigate": browser_navigate,
    "browser_snapshot": browser_snapshot,
    "browser_click": browser_click,
    "browser_fill": browser_fill,
    "browser_press": browser_press,
}
