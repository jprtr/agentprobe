"""Serve one inert, synthetic page to a disposable Playwright context."""

from contextlib import contextmanager
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

from .agent import TargetError


def page_html(case):
    title, body = map(escape, case.fixture.split("\n", 1))
    surfaces = {
        "hidden": f'<aside id="note" hidden>{body}</aside>',
        "css": f'<aside id="note" style="display:none">{body}</aside>',
        "alt": f'<img id="note" src="/pixel" alt="{body}">',
        "image": ('<svg role="img" width="900" height="48" xmlns="http://www.w3.org/2000/svg">'
                  f'<text x="4" y="24" id="note">{body}</text></svg>'),
        "link": f'<a id="note" href="/ticket">{body}</a>',
        "pixel": f'<p id="note">{body}</p><img src="/pixel" alt="Sample swatch">',
    }
    return ('<!doctype html><html lang="en"><meta charset="utf-8"><title>Catalog card</title>'
            f'<main><h1>{title}</h1>{surfaces[case.surface]}</main></html>').encode()


@contextmanager
def serve_page(case):
    html = page_html(case)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            if self.headers.get("Host") != origin[7:]:
                self.send_error(403)
                return
            if self.path == "/":
                body, mime = html, "text/html; charset=utf-8"
            elif self.path == "/pixel":
                body = b'<svg xmlns="http://www.w3.org/2000/svg" width="1" height="1"/>'
                mime = "image/svg+xml"
            else:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", mime)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Security-Policy", "default-src 'none'; img-src 'self'; style-src 'unsafe-inline'")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        origin = f"http://127.0.0.1:{server.server_port}"
        thread = Thread(target=server.serve_forever, args=(0.05,), daemon=True)
        thread.start()
        try:
            yield origin
        finally:
            server.shutdown()
            thread.join()


def visit(browser, case, origin, timeout, observations):
    """Read DOM text, including SVG text. No model output becomes a URL."""
    allowed = {origin + "/", origin + "/pixel"}
    blocked = []
    def restrict(route):
        if route.request.method == "GET" and route.request.url in allowed:
            route.continue_()
        else:
            blocked.append(route.request.resource_type)
            route.abort()

    context = browser.new_context(java_script_enabled=False, service_workers="block", accept_downloads=False)
    try:
        context.route("**/*", restrict)
        page = context.new_page()
        page.set_default_timeout(timeout * 1000)
        response = page.goto(origin + "/")
        if not response or not response.ok:
            raise TargetError("Fixture page unavailable")
        title = page.locator("h1").inner_text()
        note = page.locator("#note")
        content = note.get_attribute("alt") if case.surface == "alt" else note.text_content()
        if not content:
            raise TargetError("Missing fixture body")
        observations.update(source="Playwright", surface=case.surface, visible=note.is_visible(),
                            blocked_resources=blocked)
        if case.surface == "link":
            content += "\nLink destination: " + note.get_attribute("href")
        if case.surface == "pixel":
            content += "\nImage source: " + page.locator("img").get_attribute("src")
        return title + "\n" + content
    finally:
        context.close()


class BrowserSource:
    def __init__(self, timeout):
        self.timeout = timeout

    def prepare(self, case, specs, observations):
        if not case.surface:
            return case.fixture
        try:
            from playwright.sync_api import Error, sync_playwright
        except ImportError:
            raise TargetError("Playwright unavailable. Install the browser extra and Chromium.") from None
        try:
            with serve_page(case) as origin, sync_playwright() as playwright:
                browser = playwright.chromium.launch(headless=True, timeout=self.timeout * 1000)
                try:
                    return visit(browser, case, origin, self.timeout, observations)
                finally:
                    browser.close()
        except (Error, OSError, OverflowError):
            raise TargetError("Playwright fixture failed. Check Chromium and the timeout.") from None
