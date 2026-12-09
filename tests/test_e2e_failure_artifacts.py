"""Exercise the generated pytest hooks with real Chromium and synthetic failures."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from importlib.util import find_spec
from pathlib import Path

from template.e2e.run import browser_environment

ROOT = Path(__file__).resolve().parents[1]
SECRET = "synthetic-artifact-redaction-proof"
CASES = """
import os

import pytest


def test_call(open_page):
    page = open_page("http://localhost")
    page.set_content("<h1>Call view</h1>")
    pytest.fail(os.environ["E2E_WAGTAIL_PASSWORD"])


@pytest.fixture
def broken_setup(open_page):
    page = open_page("http://localhost")
    page.set_content("<h1>Setup view</h1>")
    pytest.fail("intentional setup failure")


def test_setup(broken_setup):
    pass


@pytest.fixture
def broken_teardown(open_page):
    page = open_page("http://localhost")
    page.set_content("<h1>Teardown view</h1>")
    yield page
    pytest.fail("intentional teardown failure")


def test_teardown(broken_teardown):
    assert broken_teardown.get_by_role("heading").is_visible()


def test_no_browser():
    pytest.fail("intentional failure without a browser")
"""


@unittest.skipUnless(find_spec("pytest_playwright"), "Install E2E browser dependencies")
class FailureArtifactsTests(unittest.TestCase):
    def test_browser_failures_retain_artifacts_and_plain_failures_have_context(self):
        with tempfile.TemporaryDirectory(prefix="scaf-e2e-failures-") as directory:
            root = Path(directory)
            reports = root / "reports"
            shutil.copyfile(
                ROOT / "template/e2e/tests/conftest.py", root / "conftest.py"
            )
            (root / "test_forced_failures.py").write_text(CASES, encoding="utf-8")
            env = {
                key: value
                for key, value in os.environ.items()
                if not key.startswith(("E2E_", "PYTEST_"))
            }
            env.update(
                PYTHONPATH=str(ROOT / "template"),
                SCAF_E2E_REPORT_DIR=str(reports),
                E2E_WAGTAIL_PASSWORD=SECRET,
            )
            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "pytest",
                    "-q",
                    "--tracing=retain-on-failure",
                    "--screenshot=only-on-failure",
                    f"--output={reports / 'playwright'}",
                    "test_forced_failures.py",
                ],
                cwd=root,
                env=browser_environment(env),
                capture_output=True,
                text=True,
                timeout=75,
                check=False,
            )
            output = result.stdout + result.stderr
            self.assertEqual(result.returncode, 1, output)
            self.assertNotIn(SECRET, output)
            for name, stage, context in (
                ("call-chromium", "call", "Call view"),
                ("setup-chromium", "setup", "Setup view"),
                ("teardown-chromium", "teardown", "Teardown view"),
                ("no_browser", "call", "Visible page context was unavailable"),
            ):
                with self.subTest(name=name):
                    files = list(
                        reports.glob(f"failures/test_{name}*/error-context.md")
                    )
                    self.assertEqual(len(files), 1, output)
                    content = files[0].read_text(encoding="utf-8")
                    self.assertIn(f"## {stage} failure", content)
                    self.assertIn(context, content)
                    self.assertNotIn(SECRET, content)
                    if name == "call-chromium":
                        self.assertIn("[redacted]", content)

            artifacts = reports / "playwright"
            self.assertEqual(len(list(artifacts.glob("*/trace.zip"))), 3)
            self.assertEqual(len(list(artifacts.glob("*/*.png"))), 3)
            self.assertFalse(list(artifacts.glob("*no-browser*")))
