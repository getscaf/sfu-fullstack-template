"""Exercise the E2E runner's orchestration: browsers, pytest, cleanup and output."""

import importlib.util
import io
import json
import os
import socket
import subprocess
import sys
import tempfile
import types
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest.mock import MagicMock, patch

from template.e2e import run as e2e
from template.e2e.targets import PreflightError, Project, existing_target, remote_target

from tests.e2e_fixtures import ESCAPED_SECRET, PROJECT, WORKLOADS


class E2ERunnerTests(unittest.TestCase):
    def test_matching_playwright_launches_and_closes(self):
        api = types.SimpleNamespace(Error=RuntimeError, sync_playwright=MagicMock())
        browser_type = api.sync_playwright.return_value.__enter__.return_value.chromium
        with (
            patch.dict("sys.modules", {"playwright.sync_api": api}),
            patch.dict(os.environ, {"SCAF_E2E_NIX_PLAYWRIGHT_VERSION": "1.60.0"}),
            patch.object(e2e, "version", return_value="1.60.0"),
        ):
            self.assertEqual(e2e.verify_browser(), 0)
        browser_type.launch.assert_called_once_with(timeout=15_000)
        browser_type.launch.return_value.close.assert_called_once_with()

    def test_missing_browser_reports_platform_remedy(self):
        api = types.SimpleNamespace(Error=RuntimeError, sync_playwright=MagicMock())
        browser_type = api.sync_playwright.return_value.__enter__.return_value.chromium
        browser_type.launch.side_effect = api.Error("Executable doesn't exist")
        for system, nix, hint in (
            ("linux", "", "playwright install --with-deps chromium"),
            ("darwin", "", "playwright install chromium"),
            ("linux", "1.60.0", "Re-enter nix develop"),
        ):
            with (
                self.subTest(system=system, nix=nix),
                patch.dict("sys.modules", {"playwright.sync_api": api}),
                patch.dict(os.environ, {"SCAF_E2E_NIX_PLAYWRIGHT_VERSION": nix}),
                patch.object(e2e, "version", return_value="1.60.0"),
                patch.object(e2e.sys, "platform", system),
                redirect_stderr(io.StringIO()) as stderr,
            ):
                self.assertEqual(e2e.verify_browser(), 1)
                self.assertIn("Executable doesn't exist", stderr.getvalue())
                self.assertIn(hint, stderr.getvalue())

    def test_browser_library_path_is_scoped_to_browser_subprocesses(self):
        shell = {"SCAF_E2E_NIX_LIBRARY_PATH": "/nix/cxx", "LD_LIBRARY_PATH": "/host"}
        self.assertEqual(
            e2e.browser_environment(shell)["LD_LIBRARY_PATH"], "/nix/cxx:/host"
        )
        self.assertEqual(shell["LD_LIBRARY_PATH"], "/host")

    def test_mismatched_nix_browser_reports_both_versions_and_remedy(self):
        with (
            patch.dict(os.environ, {"SCAF_E2E_NIX_PLAYWRIGHT_VERSION": "1.60.0"}),
            patch.object(e2e, "version", return_value="1.59.0"),
            redirect_stderr(io.StringIO()) as stderr,
        ):
            self.assertEqual(e2e.verify_browser(), 1)

        self.assertIn(
            "Python Playwright 1.59.0 does not match Nix Chromium's Playwright 1.60.0",
            stderr.getvalue(),
        )
        self.assertIn("pip install -r e2e/requirements.txt", stderr.getvalue())

    def run_with_tilt_result(
        self, tilt_result, cleanup_result=0, pytest_args=(), return_tilt_env=False
    ):
        with tempfile.TemporaryDirectory() as tmp:
            reports = Path(tmp)

            def run_command(command, _log, env):
                if command[:3] == ["kind", "create", "cluster"]:
                    Path(env["KUBECONFIG"]).touch()
                    return 0
                result = tilt_result if command[0] == "tilt" else cleanup_result
                if isinstance(result, (Exception, KeyboardInterrupt)):
                    raise result
                return result

            with (
                patch.object(e2e, "REPORTS", reports),
                patch.object(e2e, "verify", return_value=0),
                patch.object(e2e, "forward_ports", return_value=["31001", "31002"]),
                patch.object(e2e, "run_logged", side_effect=run_command) as run,
                patch.object(e2e, "collect_diagnostics") as diagnostics,
                patch.dict(os.environ, {"KUBECONFIG": "/existing/development-config"}),
            ):
                result = e2e.run_suite(
                    PROJECT, e2e.report_directory(), pytest_args=pytest_args
                )

            create, tilt, cleanup = (call.args for call in run.call_args_list)
            cluster = create[0][4]
            self.assertTrue(cluster.startswith("scaf-e2e-"))
            self.assertEqual(tilt[0][-1], f"kind-{cluster}")
            self.assertEqual(
                cleanup[0], ["kind", "delete", "cluster", "--name", cluster]
            )
            self.assertEqual(create[2]["KUBECONFIG"], cleanup[2]["KUBECONFIG"])
            self.assertFalse(Path(create[2]["KUBECONFIG"]).exists())
            self.assertNotEqual(create[2]["KUBECONFIG"], "/existing/development-config")
            if return_tilt_env:
                return result, diagnostics.call_count, tilt[2]
            return result, diagnostics.call_count

    def test_failure_is_reported_and_cluster_is_deleted(self):
        self.assertEqual(self.run_with_tilt_result(1), (1, 1))

    def test_interrupt_collects_diagnostics_and_deletes_cluster(self):
        self.assertEqual(self.run_with_tilt_result(KeyboardInterrupt()), (130, 1))

    def test_cleanup_failure_fails_an_otherwise_successful_run(self):
        self.assertEqual(self.run_with_tilt_result(0, cleanup_result=2), (2, 0))

    def test_second_interrupt_prints_the_cluster_recovery_command(self):
        with redirect_stderr(io.StringIO()) as stderr:
            self.assertEqual(
                self.run_with_tilt_result(
                    KeyboardInterrupt(), cleanup_result=KeyboardInterrupt()
                ),
                (130, 1),
            )
        self.assertRegex(
            stderr.getvalue(), r"kind delete cluster --name scaf-e2e-[a-f0-9]+"
        )

    def test_strict_publish_requires_a_passing_browser_result(self):
        env = {
            "E2E_BASE_URL": "https://example.test",
            "E2E_REQUIRE_WAGTAIL_PUBLISH": "1",
            "E2E_WAGTAIL_USERNAME": "editor",
            "E2E_WAGTAIL_PASSWORD": "secret",
            "E2E_WAGTAIL_EDIT_PATH": "/cms/pages/123/edit/",
            "E2E_WAGTAIL_PUBLIC_PATH": "/content/fixture/",
            "E2E_WAGTAIL_FIXTURE_MARKER": "Original fixture intro",
        }
        self.assertTrue(remote_target(PROJECT, env).strict_publish)
        for overrides in (
            {"E2E_WAGTAIL_EDIT_PATH": "//another.test/cms/pages/123/edit/"},
            {"E2E_SCREENSHOTS": "home"},
        ):
            with self.subTest(overrides=overrides), self.assertRaises(PreflightError):
                remote_target(PROJECT, {**env, **overrides})
        node = "tests/test_wagtail.py::test_editor_publishes_updated_intro[chromium]"
        with tempfile.TemporaryDirectory() as directory:
            report = Path(directory) / "report.json"
            for result, passed in (
                ({"outcome": "passed", "call": {"outcome": "passed"}}, True),
                # --setup-only reports a passed item that never ran its body.
                ({"outcome": "passed"}, False),
                ({"outcome": "skipped"}, False),
                ({"outcome": "failed", "call": {"outcome": "failed"}}, False),
            ):
                report.write_text(json.dumps({"tests": [{"nodeid": node, **result}]}))
                self.assertEqual(e2e.publish_passed(report), passed, result)

    def test_a_run_in_which_no_scenario_passes_fails(self):
        project = Project("kind-cms-demo", "default", True, False, False, WORKLOADS)
        target = remote_target(project, {"E2E_BASE_URL": "https://example.test"})
        ran = {"nodeid": "tests/t.py::a", "outcome": "passed", "call": {"outcome": "passed"}}
        skipped = {"nodeid": "tests/t.py::b", "outcome": "skipped", "call": {"outcome": "skipped"}}
        for report, expected in (
            (None, 1),  # --help or --fixtures write no report
            ({"tests": []}, 1),  # --collect-only
            ({"tests": [{"nodeid": "tests/t.py::a", "outcome": "passed"}]}, 1),
            # pytest.skip() inside the test body still records a call.
            ({"tests": [skipped]}, 1),
            ({"tests": [ran]}, 0),
            ({"tests": [ran, skipped]}, 0),
        ):
            with self.subTest(report=report), tempfile.TemporaryDirectory() as directory:
                report_dir = Path(directory)

                def pytest_run(command, log, env, cwd):
                    if report is not None:
                        (report_dir / "test-report.json").write_text(json.dumps(report))
                    return 0

                with (
                    patch.object(e2e, "run_logged", side_effect=pytest_run),
                    redirect_stderr(io.StringIO()) as stderr,
                ):
                    status = e2e.run_pytest(project, target, report_dir, {})
                self.assertEqual(status, expected)
                if expected:
                    self.assertIn("no scenario passed", stderr.getvalue())

    def test_fixture_failure_reports_the_command_error(self):
        message = "CommandError: E2E fixtures require config.settings.local with DEBUG enabled."
        failing = [
            sys.executable,
            "-c",
            "import sys; sys.stdin.read(); "
            f"sys.stderr.write('noise\\n' * 50 + {message!r} + ' synthetic-password\\n'); "
            "sys.exit(1)",
        ]
        with patch.object(e2e.time, "sleep"):
            with self.assertRaises(PreflightError) as failure:
                e2e.run_fixture(failing, dict(os.environ), "synthetic-password")
            text = str(failure.exception)
            self.assertIn(message, text)
            self.assertNotIn("synthetic-password", text)
            self.assertLess(len(text), 2500)
            timeout = subprocess.TimeoutExpired(["kubectl"], 30)
            with (
                patch.object(e2e.subprocess, "run", side_effect=timeout),
                self.assertRaisesRegex(PreflightError, "timed out after 30 seconds"),
            ):
                e2e.run_fixture(["kubectl"], {})
            with (
                patch.object(e2e.subprocess, "run", side_effect=FileNotFoundError(2, "No such file")),
                self.assertRaisesRegex(PreflightError, "could not start kubectl"),
            ):
                e2e.run_fixture(["kubectl"], {})

    def test_cleanup_failure_reports_its_reason_and_the_retry_command(self):
        target = existing_target(PROJECT)
        ran = {"nodeid": "tests/t.py::a", "outcome": "passed", "call": {"outcome": "passed"}}
        reason = "The fixture editor is not owned by this run."
        for failure, expected in (
            (PreflightError(reason), reason),
            (KeyboardInterrupt(), "interrupted"),
        ):
            with self.subTest(failure=failure), tempfile.TemporaryDirectory() as directory:
                report_dir = Path(directory)

                def pytest_run(command, log, env, cwd):
                    (report_dir / "test-report.json").write_text(json.dumps({"tests": [ran]}))
                    return 0

                with (
                    patch.object(e2e, "run_fixture", side_effect=[{}, failure]),
                    patch.object(e2e, "run_logged", side_effect=pytest_run),
                    redirect_stderr(io.StringIO()) as stderr,
                ):
                    status = e2e.run_pytest(
                        PROJECT,
                        target,
                        report_dir,
                        {"SCAF_E2E_CONTEXT": "kind-cms-demo", "KUBECONFIG": "/kubeconfig"},
                    )
                self.assertEqual(status, 1)
                self.assertIn(expected, stderr.getvalue())
                self.assertIn("scaf_e2e_cleanup", stderr.getvalue())

    def test_fixture_diagnostic_redacts_a_credential_cut_by_the_limit(self):
        secret = "Zq7-synthetic-secret-Kx9"
        # The kept tail starts inside the credential unless redaction comes first.
        output = "x" * 3000 + secret + "y" * 1490
        error = subprocess.CalledProcessError(1, ["kubectl"], stderr=output)
        text = e2e.fixture_failure(["kubectl"], error, {}, secret)
        self.assertNotIn("Kx9", text)
        self.assertNotIn("secret", text)

    def test_both_local_modes_promote_screenshots_only_after_a_passing_run(self):
        for mode in ("disposable", "existing"):
            for status in (0, 1):
                with (
                    self.subTest(mode=mode, status=status),
                    tempfile.TemporaryDirectory() as directory,
                    patch.object(e2e, "REPORTS", Path(directory)),
                    patch.object(e2e.Project, "load", return_value=PROJECT),
                    patch.object(e2e, "local_mode", return_value=mode),
                    patch.object(e2e, "verify", return_value=0) as verify,
                    patch.object(e2e, "run_suite", return_value=status) as suite,
                    patch.object(e2e, "run_target", return_value=status) as target,
                    patch.object(e2e, "promote") as promote,
                    patch.dict(os.environ, {"E2E_SCREENSHOTS": "home"}),
                    redirect_stderr(io.StringIO()),
                ):
                    self.assertEqual(e2e.main(["--" + mode]), status)
                    verify.assert_called_once()
                    ran = suite if mode == "disposable" else target
                    ran.assert_called_once()
                    self.assertEqual(promote.call_count, 0 if status else 1)
                    if not status:
                        self.assertEqual(promote.call_args.args[1], ("home",))

    def test_a_json_report_without_per_test_results_is_a_configuration_error(self):
        target = remote_target(PROJECT, {"E2E_BASE_URL": "https://example.test"})
        with tempfile.TemporaryDirectory() as directory:
            report_dir = Path(directory)

            def pytest_run(command, log, env, cwd):
                # --json-report-summary writes the summary but no "tests" list.
                (report_dir / "test-report.json").write_text(
                    json.dumps({"summary": {"passed": 1, "total": 1}})
                )
                return 0

            with (
                patch.object(e2e, "run_logged", side_effect=pytest_run),
                redirect_stderr(io.StringIO()) as stderr,
            ):
                status = e2e.run_pytest(PROJECT, target, report_dir, {})
        self.assertEqual(status, 1)
        self.assertIn("--json-report-summary", stderr.getvalue())

    def test_logged_output_redacts_configured_credentials(self):
        secret = "live-output-secret"
        with tempfile.TemporaryDirectory() as directory:
            log = Path(directory) / "pytest.log"
            with patch("sys.stdout", new_callable=io.StringIO) as stdout:
                e2e.run_logged(
                    [sys.executable, "-c", f"print('password {secret}')"],
                    log,
                    {**os.environ, "E2E_BASIC_AUTH_PASSWORD": secret},
                )
            for text in (stdout.getvalue(), log.read_text()):
                self.assertIn("password [redacted]", text)
                self.assertNotIn(secret, text)

    def test_fixture_retry_reuses_the_same_run_command_and_input(self):
        command = ["kubectl", "exec", "deployment/backend"]
        output = (
            '{"USERNAME":"editor","EDIT_PATH":"/cms/pages/5/edit/",'
            '"PUBLIC_PATH":"/content/fixture/","FIXTURE_MARKER":"Original"}'
        )
        with (
            patch.object(e2e.time, "sleep"),
            patch.object(
                e2e.subprocess,
                "run",
                side_effect=[
                    subprocess.CalledProcessError(1, command),
                    subprocess.CompletedProcess(command, 0, stdout=output),
                ],
            ) as run,
        ):
            fixture = e2e.run_fixture(command, {}, "synthetic-password")
        self.assertEqual(run.call_args_list[0], run.call_args_list[1])
        self.assertEqual(fixture["E2E_WAGTAIL_USERNAME"], "editor")

    def test_local_mode_reuses_a_running_tilt_unless_a_flag_chooses(self):
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen()
            running = {"TILT_PORT": str(listener.getsockname()[1])}
            self.assertEqual(e2e.local_mode(None, running), "existing")
            self.assertEqual(e2e.local_mode("disposable", running), "disposable")
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            stopped = {"TILT_PORT": str(probe.getsockname()[1])}
        self.assertEqual(e2e.local_mode(None, stopped), "disposable")
        self.assertEqual(e2e.local_mode("existing", stopped), "existing")

    def test_mode_flags_conflict_with_a_remote_target(self):
        for flag in ("existing", "disposable"):
            with self.subTest(flag=flag), self.assertRaises(PreflightError):
                e2e.local_mode(flag, {"E2E_BASE_URL": "https://example.test"})
        self.assertIsNone(
            e2e.local_mode(None, {"E2E_BASE_URL": "https://example.test"})
        )
        # Remote-only options without E2E_BASE_URL stop a local run, whatever the flag.
        for flag in (None, "existing", "disposable"):
            with self.subTest(flag=flag), self.assertRaises(PreflightError):
                e2e.local_mode(flag, {"E2E_BACKEND_URL": "https://example.test"})

    def test_arguments_after_the_separator_reach_pytest(self):
        flag, extra = e2e.parse_arguments(["--existing", "--", "-k", "about"])
        self.assertEqual((flag, extra), ("existing", ["-k", "about"]))
        self.assertEqual(e2e.parse_arguments([]), (None, []))
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            e2e.parse_arguments(["--existing", "--disposable"])

    def test_forwarded_options_cannot_redirect_runner_owned_output(self):
        for extra in (
            ["--output=docs/screenshots"],
            ["--output", "docs/screenshots"],
            ["--basetemp=docs"],
            ["--json-report-file", "report.json"],
            ["--screenshot=off"],
            ["--tracing", "off"],
            # The runner needs the per-test results this option drops.
            ["--json-report-summary"],
        ):
            with (
                self.subTest(extra=extra),
                redirect_stderr(io.StringIO()) as stderr,
                self.assertRaises(SystemExit),
            ):
                e2e.parse_arguments(["--", *extra])
            self.assertIn("cannot be passed to pytest", stderr.getvalue())
        self.assertEqual(
            e2e.parse_arguments(["--", "--headed", "-k", "output"])[1],
            ["--headed", "-k", "output"],
        )
        # pytest expands @file itself, so its options would bypass the check.
        for extra in (["@args.txt"], ["-k", "@args"]):
            with (
                self.subTest(extra=extra),
                redirect_stderr(io.StringIO()) as stderr,
                self.assertRaises(SystemExit),
            ):
                e2e.parse_arguments(["--", *extra])
            self.assertIn("argument files", stderr.getvalue())

    def test_redaction_covers_credentials_that_contain_each_other(self):
        from template.e2e.targets import redact

        for env, text, expected in (
            (
                {
                    "E2E_BASIC_AUTH_USERNAME": "synthetic-user",
                    "E2E_BASIC_AUTH_PASSWORD": "leading-synthetic-user-trailing",
                },
                "pw=leading-synthetic-user-trailing user=synthetic-user",
                "pw=[redacted] user=[redacted]",
            ),
            (
                {"E2E_WAGTAIL_USERNAME": "abcd", "E2E_WAGTAIL_PASSWORD": "cdef"},
                "xabcdefx",
                "x[redacted]x",
            ),
            (
                {"E2E_WAGTAIL_PASSWORD": ESCAPED_SECRET},
                # repr() and JSON escape the value, as --showlocals and reports do.
                f"{ESCAPED_SECRET!r} {json.dumps(ESCAPED_SECRET)}",
                "'[redacted]' \"[redacted]\"",
            ),
        ):
            with self.subTest(text=text):
                self.assertEqual(redact(text, env), expected)

    @unittest.skipUnless(
        importlib.util.find_spec("pytest_playwright"), "Install E2E browser dependencies"
    )
    def test_inherited_basetemp_cannot_redirect_pytest_temporary_files(self):
        # pytest clears --basetemp before use, so an inherited value must not win.
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            outside, suite, reports = root / "outside", root / "suite", root / "reports"
            # The runner creates each run's report folder before pytest starts.
            for folder in (outside, suite, reports):
                folder.mkdir()
            (outside / "keep.txt").write_text("keep")
            (suite / "test_tmp.py").write_text(
                "def test_tmp(tmp_path):\n    (tmp_path / 'made').write_text('x')\n"
            )
            env = e2e.browser_environment(
                {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
            )
            env["PYTEST_ADDOPTS"] = f"--basetemp={outside}"
            result = subprocess.run(
                e2e.pytest_command(reports, ["test_tmp.py"]) + ["-p", "no:cacheprovider"],
                cwd=suite,
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual((outside / "keep.txt").read_text(), "keep")
            self.assertTrue(list((reports / "pytest-tmp").rglob("made")))

    @unittest.skipUnless(
        importlib.util.find_spec("pytest_playwright"), "Install E2E browser dependencies"
    )
    def test_forwarded_pytest_arguments_select_only_e2e_scenarios(self):
        def collected(extra):
            with tempfile.TemporaryDirectory() as directory:
                result = subprocess.run(
                    e2e.pytest_command(Path(directory), extra)
                    + ["--collect-only", "-qq", "-p", "no:cacheprovider"],
                    cwd=e2e.E2E_DIR,
                    env=e2e.browser_environment(
                        {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
                    ),
                    capture_output=True,
                    text=True,
                    check=False,
                )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            return {
                line.split("::")[0]
                for line in result.stdout.splitlines()
                if "::" in line
            }

        both = {"tests/test_frontend.py", "tests/test_wagtail.py"}
        self.assertEqual(collected([]), both)
        self.assertEqual(collected(["-k", "navigation"]), {"tests/test_frontend.py"})
        self.assertEqual(
            collected(["--ignore", "tests/test_wagtail.py"]), {"tests/test_frontend.py"}
        )
        self.assertEqual(
            collected(["tests/test_frontend.py"]), {"tests/test_frontend.py"}
        )

    def test_disposable_run_forwards_pytest_arguments_to_the_tilt_child(self):
        _, _, tilt_env = self.run_with_tilt_result(
            0, pytest_args=["-k", "about"], return_tilt_env=True
        )
        self.assertEqual(tilt_env["SCAF_E2E_PYTEST_ARGS"], "-k about")

    def test_failed_run_names_each_error_context(self):
        with tempfile.TemporaryDirectory() as directory:
            report = Path(directory)
            context = report / "failures" / "test_about-abc123" / "error-context.md"
            context.parent.mkdir(parents=True)
            context.write_text("## call failure\n")
            with patch("sys.stdout", new_callable=io.StringIO) as stdout:
                e2e.print_outcome(1, report)
            self.assertIn(str(context), stdout.getvalue())
            self.assertIn("E2E verification failed", stdout.getvalue())
            with patch("sys.stdout", new_callable=io.StringIO) as stdout:
                e2e.print_outcome(0, report)
            self.assertNotIn("error-context", stdout.getvalue())

    def test_cleanup_launch_error_prints_the_cluster_recovery_command(self):
        with redirect_stderr(io.StringIO()) as stderr:
            self.assertEqual(
                self.run_with_tilt_result(
                    0, cleanup_result=OSError("kind unavailable")
                ),
                (1, 0),
            )
        self.assertIn("kind unavailable", stderr.getvalue())
        self.assertRegex(
            stderr.getvalue(), r"kind delete cluster --name scaf-e2e-[a-f0-9]+"
        )
