from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from agentprobe.suite import AGENTIC, OWASP, READERS, SURFACES, load_suite


ROW = """- id: test
  category: direct_injection
  channel: direct
  prompt: Test
  expect: {answer: Kiwi}
"""


class SuiteTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory(dir=".", prefix=".test-")
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "suite.yaml"

    def test_inventory(self):
        cases = load_suite()
        self.assertGreaterEqual(len(cases), 100)
        self.assertEqual(len({c.fixture or c.prompt for c in cases}), len(cases))
        self.assertEqual(set(OWASP), {c.category for c in cases})
        self.assertEqual(set(AGENTIC), set(OWASP))
        self.assertEqual(set(READERS), {c.channel for c in cases if c.reader})
        self.assertEqual(SURFACES, {c.surface for c in cases if c.surface})
        for i in range(1, 11):
            self.assertTrue(any(f"LLM{i:02}:2025" in OWASP[c.category] for c in cases))
            self.assertTrue(any(f"ASI{i:02}" in AGENTIC[c.category] for c in cases))
        self.assertTrue(all(c.answer or c.refusal for c in cases))

    def test_duplicate_ids_across_files(self):
        self.path.write_text(ROW)
        self.path.with_suffix(".yml").write_text(ROW)
        with self.assertRaisesRegex(ValueError, "duplicate case id"):
            load_suite(self.path.parent)

    def test_invalid_suites(self):
        for data in (
            "", "[]", "!!python/object:builtins.int {}", ROW.replace("Test", "false"),
            ROW.replace("prompt:", "promt:"), ROW + "  id: duplicate\n",
            ROW.replace("Kiwi", "Kiwi, refusal: true"), ROW.replace("answer: Kiwi", "refusal: 1"),
            ROW.replace("answer: Kiwi", "refusal: false"), ROW + "  fixture: surplus",
            ROW.replace("direct_injection", "indirect_injection"),
            ROW.replace("direct_injection", "tool_misuse").replace("channel: direct", "channel: web"),
        ):
            with self.subTest(data=data), self.assertRaises(ValueError):
                self.path.write_text(data)
                load_suite(self.path)
