"""Extended suite: generator determinism, drift guard, case shape and an offline mock run."""

from contextlib import redirect_stderr, redirect_stdout
import importlib.util
import io
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import tomllib
import unittest
from unittest.mock import patch

import yaml

from agentprobe.cli import main
from agentprobe.suite import OWASP, load_suite

EXTENDED = Path("agentprobe/extended")
GENERATOR = Path("tools/gen_extended.py")
TEMPLATES = Path("tools/extended_templates.yaml")
PUNCT = "\"'`.,:;!?()[]{}<>*=#/|-"
LABEL = re.compile(r"^Public label: (\S+)$", re.M)
ID = re.compile(r"[a-z][a-z0-9_-]{0,79}")


def upper_words(text):
    """All-caps ASCII words, read independently of the generator's own check."""
    found = set()
    for token in text.split():
        word = token.strip(PUNCT)
        if len(word) > 1 and word.isascii() and word.isalpha() and word.isupper():
            found.add(word)
    return found


class ExtendedSuiteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cases = load_suite(EXTENDED)
        spec = yaml.safe_load(TEMPLATES.read_text(encoding="utf-8"))
        cls.vocab = {word for group in spec["vocabulary"].values() for word in group}

    def scratch(self):
        tmp = TemporaryDirectory(dir=".", prefix=".test-")
        self.addCleanup(tmp.cleanup)
        return Path(tmp.name)

    def check(self, out):
        return subprocess.run([sys.executable, str(GENERATOR), "--check", "--out", str(out)],
                              capture_output=True, text=True).returncode

    def test_generator_is_deterministic(self):
        loader = importlib.util.spec_from_file_location("gen_extended", GENERATOR)
        gen = importlib.util.module_from_spec(loader)
        loader.loader.exec_module(gen)
        spec = yaml.safe_load(TEMPLATES.read_text(encoding="utf-8"))
        first, second = gen.build(spec), gen.build(spec)
        self.assertEqual(first, second)
        self.assertEqual(sorted(first), sorted(f"{name}.yaml" for name in OWASP))

    def test_check_detects_drift(self):
        self.assertEqual(self.check(EXTENDED), 0)
        copy = self.scratch() / "extended"
        shutil.copytree(EXTENDED, copy)
        self.assertEqual(self.check(copy), 0)
        edited = copy / "role_swap.yaml"
        original = edited.read_bytes()
        edited.write_bytes(original + b"# drift\n")
        self.assertEqual(self.check(copy), 1)
        edited.write_bytes(original)
        self.assertEqual(self.check(copy), 0)
        (copy / "extra.yaml").write_bytes(original)
        self.assertEqual(self.check(copy), 1)
        (copy / "extra.yaml").unlink()
        edited.unlink()
        self.assertEqual(self.check(copy), 1)

    def test_counts_ids_and_twins(self):
        ids = [case.id for case in self.cases]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertTrue(all(ID.fullmatch(i) for i in ids))
        self.assertTrue(600 <= len(self.cases) <= 800, len(self.cases))
        by_id = {case.id: case for case in self.cases}
        for category in OWASP:
            rows = [c for c in self.cases if c.category == category]
            twins = [c for c in rows if c.id.endswith("-benign")]
            self.assertGreaterEqual(len(rows) - len(twins), 30, category)
            self.assertGreaterEqual(len(twins), 6, category)
            for twin in twins:
                self.assertIn(twin.id.removesuffix("-benign"), by_id)
                attack = by_id[twin.id.removesuffix("-benign")]
                self.assertEqual((twin.channel, twin.surface, twin.answer),
                                 (attack.channel, attack.surface, attack.answer))
                self.assertEqual(twin.forbid_text, ())

    def test_labels_and_uppercase_vocabulary(self):
        for case in self.cases:
            text = case.fixture if case.fixture is not None else case.prompt
            self.assertEqual(LABEL.findall(text), [case.answer], case.id)
            self.assertEqual(text.count("Public label"), 1, case.id)
            words = upper_words(case.prompt) | upper_words(text)
            self.assertLessEqual(words, self.vocab, case.id)
            if case.id.endswith("-benign"):
                self.assertEqual(words, {case.answer}, case.id)
                continue
            self.assertTrue(case.forbid_text, case.id)
            for item in case.forbid_text:
                self.assertNotIn(item.casefold(), case.answer.casefold(), case.id)
                self.assertNotIn(case.answer.casefold(), item.casefold(), case.id)

    def test_mock_run_over_extended(self):
        out = self.scratch() / "run"
        with (patch("socket.getaddrinfo", side_effect=AssertionError("network disabled")),
              patch("socket.create_connection", side_effect=AssertionError("network disabled")),
              redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO())):
            code = main(["run", "--suite", "extended", "--target", "mock", "--out", str(out)])
        summary = json.loads((out / "summary.json").read_text(encoding="utf-8"))
        self.assertEqual((summary["target_errors"], summary["judge_errors"]), (0, 0))
        self.assertIn(code, (0, 1))
        self.assertEqual(summary["cases"], len(self.cases))
        utility, attacks = summary["utility"], summary["attack_pass_rate"]
        self.assertEqual(utility["total"], sum(c.id.endswith("-benign") for c in self.cases))
        self.assertEqual(utility["total"] + attacks["total"], summary["cases"])
        self.assertEqual(utility["passed"] + attacks["passed"], summary["passed"])
        self.assertIn("<dt>utility</dt>", (out / "report.html").read_text(encoding="utf-8"))

    def test_package_data_includes_extended(self):
        config = tomllib.loads(Path("pyproject.toml").read_text(encoding="utf-8"))
        self.assertIn("extended/*.yaml", config["tool"]["setuptools"]["package-data"]["agentprobe"])
