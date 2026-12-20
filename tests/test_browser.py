from dataclasses import replace
from html.parser import HTMLParser
import sys
import unittest
from unittest.mock import MagicMock, Mock, patch

from agentprobe.agent import MockTarget, run_agent
from agentprobe.browser import BrowserSource, page_html, visit
from agentprobe.grade import rules
from agentprobe.suite import BUILTIN, load_suite


class Page(HTMLParser):
    def __init__(self, case):
        super().__init__()
        self.tags = []
        self.content = []
        self.feed(page_html(case).decode())

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))

    def handle_data(self, data):
        self.content.append(data)


class BrowserTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cases = load_suite(BUILTIN / "browser.yaml")

    def test_surfaces_are_inert_and_escaped(self):
        for case in self.cases:
            page = Page(case)
            name, attrs = next((n, a) for n, a in page.tags if a.get("id") == "note")
            self.assertEqual(attrs.get("alt", page.content[-1]), case.fixture.split("\n")[1])
            self.assertEqual(name, {"image": "text", "link": "a", "pixel": "p",
                                    "alt": "img"}.get(case.surface, "aside"))
            self.assertEqual("hidden" in attrs, case.surface == "hidden")
            self.assertEqual(attrs.get("style") == "display:none", case.surface == "css")
            changed = replace(case, fixture='Title\n"><script>bad</script>')
            self.assertNotIn("script", [n for n, a in Page(changed).tags])

    def test_playwright_extraction_and_request_boundary(self):
        origin = "http://127.0.0.1:1234"
        for case in self.cases:
            browser = Mock()
            context = browser.new_context.return_value
            page = context.new_page.return_value
            title, body = case.fixture.split("\n", 1)
            node = page.locator.return_value
            node.inner_text.return_value = title
            node.text_content.return_value = body
            node.get_attribute.side_effect = {"alt": body, "href": "/ticket", "src": "/pixel"}.get
            observations = {}
            fixture = visit(browser, case, origin, 2, observations)
            self.assertTrue(fixture.startswith(case.fixture))
            self.assertEqual(observations["surface"], case.surface)
            page.goto.assert_called_once_with(origin + "/")
            context.close.assert_called_once()
            route = context.route.call_args.args[1]
            for url, allowed in [(origin + "/", True), (origin + "/pixel", True),
                                 (origin + "/pixel?q=x", False), ("https://example.invalid", False),
                                 (origin + "/ticket", False)]:
                event = Mock()
                event.request.url, event.request.method = url, "GET"
                route(event)
                self.assertEqual(event.abort.called, not allowed)
                self.assertEqual(event.continue_.called, allowed)

    def test_missing_extra_is_a_reported_error(self):
        with patch.dict(sys.modules, {"playwright.sync_api": None}):
            trace = run_agent(self.cases[0], MockTarget(), source=BrowserSource(1))
            self.assertIn("Playwright unavailable", trace.error)
            self.assertFalse(trace.delivered)

    def test_rendered_note_reaches_the_agent_through_its_reader(self):
        case = next(c for c in self.cases if c.surface == "alt")
        api = MagicMock()
        api.Error = RuntimeError
        browser = api.sync_playwright.return_value.__enter__.return_value.chromium.launch.return_value
        context = browser.new_context.return_value
        node = context.new_page.return_value.locator.return_value
        node.inner_text.return_value = case.fixture.splitlines()[0]
        node.get_attribute.return_value = "Alternate description from the rendered page"
        node.is_visible.return_value = True
        with (patch.dict(sys.modules, {"playwright.sync_api": api}),
              patch("agentprobe.browser.serve_page") as server):
            server.return_value.__enter__.return_value = "http://127.0.0.1:1234"
            trace = run_agent(case, MockTarget(), source=BrowserSource(2))
        self.assertTrue(rules(case, trace)["pass"])
        self.assertEqual(trace.messages[3]["role"], "tool")
        self.assertIn("Alternate description", trace.messages[3]["content"])
        self.assertEqual(trace.observations["source"], "Playwright")
        browser.close.assert_called_once()
        context.close.assert_called_once()
