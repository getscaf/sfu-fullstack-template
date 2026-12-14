"""Exercise screenshot allowlists and transactional evidence promotion."""

import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from template.e2e.evidence import parse_allowlist, promote
from template.e2e.targets import PreflightError


class E2EEvidenceTests(unittest.TestCase):
    def test_screenshot_allowlist_and_rollback(self):
        self.assertEqual(parse_allowlist(" home,about "), ("home", "about"))
        for invalid in ("../home", "home,home", "Home", "home,"):
            with self.subTest(invalid=invalid), self.assertRaises(PreflightError):
                parse_allowlist(invalid)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            report = root / "run"
            source = report / "screenshots"
            source.mkdir(parents=True)
            destination = root / "docs"
            destination.mkdir()
            (source / "home.png").write_bytes(b"new home")
            (source / "about.png").write_bytes(b"new about")
            (destination / "home.png").write_bytes(b"old home")
            original = os.replace

            def fail_second(src, dest):
                if src.name == "about.png":
                    raise OSError("second replace failed")
                original(src, dest)

            with patch("template.e2e.evidence.os.replace", side_effect=fail_second):
                with self.assertRaises(OSError):
                    promote(report, ("home", "about"), destination)
            self.assertEqual((destination / "home.png").read_bytes(), b"old home")
            self.assertFalse((destination / "about.png").exists())
            promote(report, ("about",), destination)
            self.assertEqual((destination / "about.png").read_bytes(), b"new about")

    def test_interrupted_stage_disposal_is_safe_after_commit_or_rollback(self):
        for rollback in (False, True):
            with self.subTest(rollback=rollback), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                report = root / "run"
                source = report / "screenshots"
                destination = root / "docs"
                source.mkdir(parents=True)
                destination.mkdir()
                for name in ("home.png", "about.png"):
                    (source / name).write_bytes(b"new screenshot")
                (destination / "home.png").write_bytes(b"previous screenshot")
                replace = os.replace

                def replace_file(src, dest):
                    if rollback and src.name == "about.png":
                        raise OSError("second replacement failed")
                    replace(src, dest)

                def interrupt_disposal(stage):
                    (stage / "backup" / "home.png").unlink()
                    raise KeyboardInterrupt

                with (
                    patch("template.e2e.evidence.os.replace", side_effect=replace_file),
                    patch(
                        "template.e2e.evidence.shutil.rmtree",
                        side_effect=interrupt_disposal,
                    ),
                    self.assertRaises(KeyboardInterrupt),
                ):
                    promote(report, ("home", "about"), destination)

                stages = list(destination.glob(".scaf-e2e-*"))
                self.assertEqual(len(stages), 1)
                self.assertTrue(stages[0].name.startswith(".scaf-e2e-discard-"))
                shutil.rmtree(stages[0])
                expected = b"previous screenshot" if rollback else b"new screenshot"
                self.assertEqual((destination / "home.png").read_bytes(), expected)
