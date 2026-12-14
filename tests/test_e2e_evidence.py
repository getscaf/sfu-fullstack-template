"""Exercise screenshot allowlists and transactional evidence promotion."""

import os
import shutil
import tempfile
import unittest
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from template.e2e.evidence import (
    capture_screen,
    parse_allowlist,
    promote,
    requested_captures,
)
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
                    promote(report, ("home", "about"), destination, root)
            self.assertEqual((destination / "home.png").read_bytes(), b"old home")
            self.assertFalse((destination / "about.png").exists())
            promote(report, ("about",), destination, root)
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
                    promote(report, ("home", "about"), destination, root)

                stages = list(destination.glob(".scaf-e2e-*"))
                self.assertEqual(len(stages), 1)
                self.assertTrue(stages[0].name.startswith(".scaf-e2e-discard-"))
                shutil.rmtree(stages[0])
                expected = b"previous screenshot" if rollback else b"new screenshot"
                self.assertEqual((destination / "home.png").read_bytes(), expected)

    def test_failed_capture_leaves_no_file_and_keeps_the_committed_screenshot(self):
        class Page:
            def __init__(self, fail_at):
                self.fail_at = fail_at

            def wait_for_function(self, *args, **kwargs):
                if self.fail_at == "fonts":
                    raise RuntimeError("page closed")

            def screenshot(self, **kwargs):
                if self.fail_at == "screenshot":
                    raise RuntimeError("page closed")
                return b"\x89PNG\r\n\x1a\nnew"

        for fail_at in ("fonts", "screenshot"):
            with self.subTest(fail_at=fail_at), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                report, committed = root / "reports" / "run-1", root / "docs"
                report.mkdir(parents=True)
                committed.mkdir()
                (committed / "home.png").write_bytes(b"\x89PNG\r\n\x1a\nold")
                env = {"SCAF_E2E_REPORT_DIR": str(report), "SCAF_E2E_CAPTURE_NAMES": "home"}
                requested_captures.cache_clear()
                try:
                    with patch.dict(os.environ, env):
                        with self.assertRaises(RuntimeError):
                            capture_screen(Page(fail_at), "home")
                finally:
                    requested_captures.cache_clear()
                self.assertEqual(list((report / "screenshots").iterdir()), [])
                with self.assertRaisesRegex(PreflightError, "not captured: home.png"):
                    promote(report, ("home",), committed, root)
                self.assertEqual(
                    (committed / "home.png").read_bytes(), b"\x89PNG\r\n\x1a\nold"
                )

    def test_capture_writes_the_screenshot_under_its_name(self):
        class Page:
            def wait_for_function(self, *args, **kwargs):
                pass

            def screenshot(self, **kwargs):
                return b"\x89PNG\r\n\x1a\nnew"

        with tempfile.TemporaryDirectory() as directory:
            report = Path(directory)
            env = {"SCAF_E2E_REPORT_DIR": str(report), "SCAF_E2E_CAPTURE_NAMES": "home"}
            requested_captures.cache_clear()
            try:
                with patch.dict(os.environ, env):
                    capture_screen(Page(), "home")
                    # A second capture under the same name must not replace the first.
                    with self.assertRaises(FileExistsError):
                        capture_screen(Page(), "home")
            finally:
                requested_captures.cache_clear()
            shots = report / "screenshots"
            self.assertEqual(
                sorted(path.name for path in shots.iterdir()), [".home.duplicate", "home.png"]
            )
            self.assertEqual((shots / "home.png").read_bytes(), b"\x89PNG\r\n\x1a\nnew")

    def test_promotion_never_writes_through_a_symlinked_folder(self):
        for linked in ("docs", "docs/screenshots"):
            with self.subTest(linked=linked), tempfile.TemporaryDirectory() as tmp:
                root, outside = Path(tmp) / "project", Path(tmp) / "outside"
                report = root / "e2e" / "reports" / "run-1"
                (report / "screenshots").mkdir(parents=True)
                (report / "screenshots" / "home.png").write_bytes(b"new")
                target = outside / "screenshots" if linked == "docs" else outside
                target.mkdir(parents=True)
                (target / "home.png").write_bytes(b"theirs")
                if linked != "docs":
                    (root / "docs").mkdir()
                (root / linked).symlink_to(outside, target_is_directory=True)
                with self.assertRaisesRegex(PreflightError, "symbolic link"):
                    promote(report, ("home",), root / "docs" / "screenshots", root)
                self.assertEqual((target / "home.png").read_bytes(), b"theirs")
                self.assertEqual([p.name for p in target.iterdir()], ["home.png"])

    def test_a_cleanup_error_after_commit_keeps_the_promotion(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            report, destination = root / "run", root / "docs"
            (report / "screenshots").mkdir(parents=True)
            destination.mkdir()
            (report / "screenshots" / "home.png").write_bytes(b"new")
            (destination / "home.png").write_bytes(b"old")
            with (
                patch(
                    "template.e2e.evidence.shutil.rmtree",
                    side_effect=PermissionError("denied"),
                ),
                redirect_stderr(StringIO()) as stderr,
            ):
                promote(report, ("home",), destination, root)
            self.assertEqual((destination / "home.png").read_bytes(), b"new")
            (leftover,) = destination.glob(".scaf-e2e-discard-*")
            self.assertIn(str(leftover), stderr.getvalue())

    def test_a_failed_commit_rename_restores_the_previous_screenshots(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            report, destination = root / "run", root / "docs"
            (report / "screenshots").mkdir(parents=True)
            destination.mkdir()
            (report / "screenshots" / "home.png").write_bytes(b"new")
            (destination / "home.png").write_bytes(b"old")
            replace = os.replace

            def fail_stage_rename(src, dest):
                if Path(dest).name.startswith(".scaf-e2e-discard-"):
                    raise OSError("rename failed")
                replace(src, dest)

            # Both the commit rename and the rollback's rename fail.
            with (
                patch("template.e2e.evidence.os.replace", side_effect=fail_stage_rename),
                redirect_stderr(StringIO()) as stderr,
                self.assertRaises(OSError),
            ):
                promote(report, ("home",), destination, root)
            self.assertEqual((destination / "home.png").read_bytes(), b"old")
            # The stage keeps its recoverable name and its backup, untouched.
            (stage,) = destination.glob(".scaf-e2e-*")
            self.assertFalse(stage.name.startswith(".scaf-e2e-discard-"))
            self.assertEqual((stage / "backup" / "home.png").read_bytes(), b"old")
            self.assertIn(str(stage), stderr.getvalue())

    def test_a_refused_destination_leaves_no_stage_behind(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            report, destination = root / "run", root / "docs"
            (report / "screenshots").mkdir(parents=True)
            destination.mkdir()
            (report / "screenshots" / "home.png").write_bytes(b"new")
            (root / "elsewhere.png").write_bytes(b"theirs")
            (destination / "home.png").symlink_to(root / "elsewhere.png")
            with self.assertRaisesRegex(PreflightError, "non-file"):
                promote(report, ("home",), destination, root)
            self.assertEqual(list(destination.glob(".scaf-e2e-*")), [])
            self.assertEqual((root / "elsewhere.png").read_bytes(), b"theirs")

    def test_an_interrupt_right_after_the_commit_keeps_the_new_screenshots(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            report, destination = root / "run", root / "docs"
            (report / "screenshots").mkdir(parents=True)
            destination.mkdir()
            (report / "screenshots" / "home.png").write_bytes(b"new")
            (destination / "home.png").write_bytes(b"old")
            replace = os.replace

            def interrupt_after_commit(src, dest):
                replace(src, dest)
                if Path(dest).name.startswith(".scaf-e2e-discard-"):
                    raise KeyboardInterrupt

            with (
                patch("template.e2e.evidence.os.replace", side_effect=interrupt_after_commit),
                self.assertRaises(KeyboardInterrupt),
            ):
                promote(report, ("home",), destination, root)
            self.assertEqual((destination / "home.png").read_bytes(), b"new")
            self.assertEqual(list(destination.glob(".scaf-e2e-*")), [])

    def test_a_duplicate_capture_blocks_promotion(self):
        class Page:
            def wait_for_function(self, *args, **kwargs):
                pass

            def screenshot(self, **kwargs):
                return b"new"

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            report, committed = root / "run", root / "docs"
            report.mkdir()
            committed.mkdir()
            (committed / "home.png").write_bytes(b"old")
            env = {"SCAF_E2E_REPORT_DIR": str(report), "SCAF_E2E_CAPTURE_NAMES": "home"}
            requested_captures.cache_clear()
            try:
                with patch.dict(os.environ, env):
                    capture_screen(Page(), "home")
                    # pytest may swallow this error, for example in an xfail test.
                    with self.assertRaises(FileExistsError):
                        capture_screen(Page(), "home")
            finally:
                requested_captures.cache_clear()
            with self.assertRaisesRegex(PreflightError, "more than once: home"):
                promote(report, ("home",), committed, root)
            self.assertEqual((committed / "home.png").read_bytes(), b"old")
