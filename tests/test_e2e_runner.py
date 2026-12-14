import errno
import fcntl
import importlib.util
import io
import json
import os
import shutil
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
from template.e2e.evidence import parse_allowlist, promote
from template.e2e.preflight import (
    check_http,
    check_workloads,
    live_forward,
    localhost_addresses,
)
from template.e2e.targets import PreflightError, Project, select_target

WORKLOADS = (
    "deployment/backend",
    "statefulset/postgres",
    "deployment/mailhog",
    "deployment/redis",
    "deployment/frontend",
)
PROJECT = Project("kind-cms-demo", "default", True, True, False, WORKLOADS)
# A synthetic credential that repr() and JSON both escape.
ESCAPED_SECRET = "back\\slash'quote\"double"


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
                result = e2e.run_suite(PROJECT, pytest_args=pytest_args)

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

    def test_modes_and_remote_input_validation(self):
        self.assertEqual(select_target(PROJECT, {}).mode, "disposable")
        self.assertEqual(
            select_target(PROJECT, {}, existing=True).public, "http://localhost:3000"
        )
        target = select_target(
            PROJECT,
            {
                "E2E_BASE_URL": "https://example.test:443/",
                "E2E_BACKEND_URL": "https://api.example.test:8443",
            },
        )
        self.assertEqual(
            (target.mode, target.public, target.backend),
            ("remote", "https://example.test", "https://api.example.test:8443"),
        )
        for env in (
            {"E2E_BACKEND_URL": "https://example.test"},
            {"E2E_BASE_URL": "http://example.test"},
            {"E2E_BASE_URL": "https://user:secret@example.test"},
            {"E2E_BASE_URL": "https://example.test/path"},
            {
                "E2E_BASE_URL": "https://example.test",
                "E2E_BASIC_AUTH_PASSWORD": "secret",
            },
            {
                "E2E_BASE_URL": "https://example.test",
                "E2E_REQUIRE_WAGTAIL_PUBLISH": "1",
            },
        ):
            with self.subTest(env=env), self.assertRaises(PreflightError) as failure:
                select_target(PROJECT, env)
            self.assertNotIn("secret", str(failure.exception))

    def test_remote_mode_never_runs_kubernetes_checks(self):
        target = select_target(PROJECT, {"E2E_BASE_URL": "https://example.test"})
        with (
            patch.object(e2e, "verify_kind") as verify_kind,
            patch.object(e2e, "check_workloads") as workloads,
            patch.object(e2e, "verify_tilt") as tilt,
            patch.object(e2e, "check_http"),
            patch.object(e2e, "run_pytest", return_value=0),
        ):
            self.assertEqual(
                e2e.run_target(PROJECT, target, Path("/reports"), Path("/verify"), {}),
                0,
            )
        verify_kind.assert_not_called()
        workloads.assert_not_called()
        tilt.assert_not_called()

    def test_wrong_cluster_stops_before_workloads_and_fixtures(self):
        target = select_target(PROJECT, {}, existing=True)
        with (
            patch.object(
                e2e, "verify_kind", side_effect=PreflightError("wrong cluster")
            ),
            patch.object(e2e, "check_workloads") as workloads,
            patch.object(e2e, "run_pytest") as pytest,
            self.assertRaises(PreflightError),
        ):
            e2e.run_target(
                PROJECT, target, Path("/reports"), Path("/verify"), {}, PROJECT.context
            )
        workloads.assert_not_called()
        pytest.assert_not_called()

    def test_public_homepage_preflight_checks_the_generated_variant(self):
        next_data = '<script id="__NEXT_DATA__" type="application/json">%s</script>'
        for nextjs, homepage, headers in (
            (True, next_data % '{"page":"/"}', {"content-type": "text/html"}),
            (
                False,
                '<p class="lead">Welcome to your brand-new <a>Scaf</a>-powered Django project!</p>',
                {"content-type": "text/html", "x-scaf-page": "home"},
            ),
        ):
            project = Project(PROJECT.context, "default", nextjs, False, False, WORKLOADS)
            target = select_target(project, {"E2E_BASE_URL": "https://example.test"})
            httpx = types.SimpleNamespace(Client=MagicMock(), RequestError=OSError)
            client = httpx.Client.return_value.__enter__.return_value
            backend = types.SimpleNamespace(status_code=200, text="OK")
            pages = [
                (homepage, True),
                ("<html><h1>Sign in</h1><form></form></html>", False),
            ]
            if nextjs:
                pages.append((next_data % '{"page":"/login"}', False))
            for body, ready in pages:
                with (
                    self.subTest(nextjs=nextjs, body=body),
                    patch.dict("sys.modules", {"httpx": httpx}),
                    patch("template.e2e.preflight.time.monotonic", side_effect=[0, 15]),
                ):
                    public = types.SimpleNamespace(
                        status_code=200,
                        headers=headers if ready else {"content-type": "text/html"},
                        text=body,
                    )
                    client.get.side_effect = [backend, public]
                    if ready:
                        check_http(target, project, {})
                    else:
                        with self.assertRaisesRegex(PreflightError, "public homepage"):
                            check_http(target, project, {})

    def test_existing_forward_requires_confirmed_ready_pod_and_listener(self):
        forward = {
            "spec": {
                "podName": "backend-verified",
                "namespace": "",
                "cluster": "default",
            },
            "status": {
                "forwardStatuses": [
                    {
                        "localPort": 8000,
                        "containerPort": 8000,
                        "startedAt": "timestamp",
                        "addresses": ["127.0.0.1", "::1"],
                    }
                ]
            },
        }
        addresses = {"127.0.0.1", "::1"}
        self.assertTrue(
            live_forward(forward, {"backend-verified"}, 8000, "default", addresses)
        )
        self.assertFalse(
            live_forward(forward, {"another-pod"}, 8000, "default", addresses)
        )
        status = forward["status"]["forwardStatuses"][0]
        status["addresses"] = ["127.0.0.1"]
        self.assertFalse(
            live_forward(forward, {"backend-verified"}, 8000, "default", addresses)
        )
        self.assertTrue(
            live_forward(forward, {"backend-verified"}, 8000, "default", {"127.0.0.1"})
        )
        forward["status"]["forwardStatuses"][0]["error"] = "address already in use"
        self.assertFalse(
            live_forward(forward, {"backend-verified"}, 8000, "default", {"127.0.0.1"})
        )

    def test_ipv4_only_host_ignores_an_unavailable_ipv6_loopback(self):
        def new_socket(family, _type):
            listener = MagicMock()
            if family == socket.AF_INET6:
                listener.__enter__.return_value.bind.side_effect = OSError(
                    errno.EADDRNOTAVAIL, "IPv6 loopback disabled"
                )
            return listener

        with (
            patch(
                "template.e2e.preflight.socket.getaddrinfo",
                return_value=[
                    (socket.AF_INET, socket.SOCK_STREAM, 0, "", ("127.0.0.1", 0)),
                    (socket.AF_INET6, socket.SOCK_STREAM, 0, "", ("::1", 0, 0, 0)),
                ],
            ),
            patch("template.e2e.preflight.socket.socket", side_effect=new_socket),
        ):
            self.assertEqual(localhost_addresses(), {"127.0.0.1"})

    def ready_workloads(self):
        workloads = {}
        for workload in PROJECT.workloads:
            kind, name = workload.split("/")
            status = {
                "observedGeneration": 2,
                "replicas": 1,
                "readyReplicas": 1,
                "updatedReplicas": 1,
            }
            if kind == "deployment":
                status["availableReplicas"] = 1
            else:
                status.update(currentRevision="v2", updateRevision="v2")
            workloads[workload] = {
                "kind": kind,
                "metadata": {"name": name, "generation": 2},
                "spec": {"replicas": 1},
                "status": status,
            }
        return workloads

    def test_missing_workload_is_reported_by_name(self):
        workloads = self.ready_workloads()
        del workloads["deployment/redis"]
        env = {
            "KUBECONFIG": "/verified/kubeconfig",
            "SCAF_E2E_CONTEXT": PROJECT.context,
        }
        with (
            patch(
                "template.e2e.preflight.command_json",
                return_value={"items": list(workloads.values())},
            ) as query,
            self.assertRaisesRegex(
                PreflightError, r"workloads to be ready: deployment/redis"
            ),
        ):
            check_workloads(PROJECT, env)
        query.assert_called_once()
        self.assertIn("--ignore-not-found", query.call_args.args[0])

    def test_workloads_require_a_complete_rollout_before_the_service_probe(self):
        env = {
            "KUBECONFIG": "/verified/kubeconfig",
            "SCAF_E2E_CONTEXT": PROJECT.context,
        }
        workloads = self.ready_workloads()
        with patch(
            "template.e2e.preflight.command_json",
            side_effect=[{"items": list(workloads.values())}, {}],
        ) as query:
            check_workloads(PROJECT, env)
        self.assertIn("exec", query.call_args.args[0])

        for workload, status in (
            ("deployment/backend", {"updatedReplicas": 0}),
            ("deployment/backend", {"replicas": 2, "readyReplicas": 2}),
            ("deployment/backend", {"availableReplicas": 0}),
            ("statefulset/postgres", {"currentRevision": "v1"}),
            ("statefulset/postgres", {"updatedReplicas": 0}),
        ):
            workloads = self.ready_workloads()
            workloads[workload]["status"].update(status)
            with (
                self.subTest(workload=workload, status=status),
                patch(
                    "template.e2e.preflight.command_json",
                    side_effect=[{"items": list(workloads.values())}, {}],
                ) as query,
            ):
                with self.assertRaisesRegex(PreflightError, workload):
                    check_workloads(PROJECT, env)
                query.assert_called_once()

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
        self.assertTrue(select_target(PROJECT, env).strict_publish)
        for overrides in (
            {"E2E_WAGTAIL_EDIT_PATH": "//another.test/cms/pages/123/edit/"},
            {"E2E_SCREENSHOTS": "home"},
        ):
            with self.subTest(overrides=overrides), self.assertRaises(PreflightError):
                select_target(PROJECT, {**env, **overrides})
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

    def test_a_run_that_executes_no_scenario_fails(self):
        project = Project("kind-cms-demo", "default", True, False, False, WORKLOADS)
        target = select_target(project, {"E2E_BASE_URL": "https://example.test"})
        ran = {"nodeid": "tests/t.py::a", "outcome": "passed", "call": {"outcome": "passed"}}
        for report, expected in (
            (None, 1),  # --help or --fixtures write no report
            ({"tests": []}, 1),  # --collect-only
            ({"tests": [{"nodeid": "tests/t.py::a", "outcome": "passed"}]}, 1),
            ({"tests": [ran]}, 0),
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
                    self.assertIn("no scenario ran", stderr.getvalue())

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
        ):
            with (
                self.subTest(extra=extra),
                redirect_stderr(io.StringIO()) as stderr,
                self.assertRaises(SystemExit),
            ):
                e2e.parse_arguments(["--", *extra])
            self.assertIn("the runner sets", stderr.getvalue())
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

    def test_wagtail_login_preflight_rejects_a_generic_sign_in_form(self):
        project = Project(PROJECT.context, "default", False, True, False, WORKLOADS)
        target = select_target(project, {"E2E_BASE_URL": "https://example.test"})
        httpx = types.SimpleNamespace(Client=MagicMock(), RequestError=OSError)
        client = httpx.Client.return_value.__enter__.return_value
        backend = types.SimpleNamespace(status_code=200, text="OK")
        home = types.SimpleNamespace(
            status_code=200,
            headers={"content-type": "text/html", "x-scaf-page": "home"},
            text='<p class="lead">Welcome to your brand-new <a>Scaf</a>-powered Django project!</p>',
        )
        wagtail = (
            '<body id="wagtail" class="login"><form class="login-form" '
            'action="/cms/login/" method="post"><input type="password" name="password">'
            '<button type="submit">Sign in</button></form>'
        )
        generic = '<body><form action="/sso/"><input name="password"></form></body>'
        lookalike = (
            '<body data-id="wagtail"><form data-class="login-form" action="/cms/login/">'
            '<input name="password"></form></body>'
        )
        foreign = wagtail.replace('action="/cms/login/"', 'action="https://sso.test/login/"')
        # A GET submission would put the credentials in the request URL.
        no_method = wagtail.replace(' method="post"', "")
        get_button = wagtail.replace('type="submit"', 'type="submit" formmethod="get"')
        # A present but empty formmethod is invalid, so browsers submit with GET.
        empty_button = wagtail.replace('type="submit"', 'type="submit" formmethod=""')
        moved_button = wagtail.replace(
            'type="submit"', 'type="submit" formaction="https://sso.test/"'
        )
        for body, ready in (
            (wagtail, True),
            (generic, False),
            (lookalike, False),
            (foreign, False),
            (no_method, False),
            (get_button, False),
            (empty_button, False),
            (moved_button, False),
        ):
            with (
                self.subTest(body=body),
                patch.dict("sys.modules", {"httpx": httpx}),
                patch("template.e2e.preflight.time.monotonic", side_effect=[0, 15]),
            ):
                login = types.SimpleNamespace(status_code=200, text=body)
                client.get.side_effect = [backend, home, login]
                if ready:
                    check_http(target, project, {})
                else:
                    with self.assertRaisesRegex(PreflightError, "Wagtail login"):
                        check_http(target, project, {})

    def launcher_sandbox(self, root):
        """Copy the launcher beside a fake python3 whose venvs log their calls."""
        python3 = shutil.which("python3")
        (root / "e2e" / "scripts").mkdir(parents=True)
        shutil.copy(e2e.E2E_DIR / "scripts" / "e2e-run.sh", root / "e2e" / "scripts")
        (root / "e2e" / "requirements.txt").write_text("pytest\n")
        calls, lock = root / "calls", root / "e2e" / ".venv.lock"
        # The suite records whether a rebuild could take the lock while it runs.
        venv_python = (
            "#!/bin/sh\n"
            f'echo "python $*" >> "{calls}"\n'
            'if [ "$2" = e2e.run ]; then\n'
            f'  "{python3}" -c "import fcntl; fcntl.flock(open(\'{lock}\', \'a\'), '
            f'fcntl.LOCK_EX | fcntl.LOCK_NB)" 2>/dev/null || echo leased >> "{calls}"\n'
            "fi\n"
        )
        fake_bin = root / "bin"
        fake_bin.mkdir()
        (fake_bin / "python3").write_text(
            "#!/bin/sh\n"
            'if [ "$1 $2" = "-m venv" ]; then\n'
            '  for dir; do :; done\n'
            # Like the real command, --clear empties the target directory.
            '  case " $* " in *" --clear "*) rm -rf "$dir"/* "$dir"/.[!.]*;; esac\n'
            f'  echo venv >> "{calls}"; mkdir -p "$dir/bin"\n'
            f"  cat > \"$dir/bin/python\" <<'EOF'\n{venv_python}EOF\n"
            '  chmod +x "$dir/bin/python"; exit 0\n'
            "fi\n"
            # Report another version from the same prefix, as an upgrade would.
            'if [ "$1" = -c ] && [ -n "${SCAF_FAKE_PYTHON_VERSION:-}" ]; then\n'
            '  code=$2; shift 2\n'
            f'  exec "{python3}" -c "import sys; sys.version = \\"$SCAF_FAKE_PYTHON_VERSION\\"\n'
            '$code" "$@"\n'
            "fi\n"
            f'exec "{python3}" "$@"\n'
        )
        (fake_bin / "python3").chmod(0o755)
        tools = {
            str(Path(shutil.which(name)).parent)
            for name in ("bash", "dirname", "cat", "rm", "mkdir", "chmod", "touch")
        }
        env = {
            "PATH": os.pathsep.join([str(fake_bin), *sorted(tools)]),
            "HOME": str(root),
            "IN_NIX_SHELL": "pure",
        }
        command = [shutil.which("bash"), str(root / "e2e/scripts/e2e-run.sh")]
        return command, env, calls, lock

    def test_launcher_does_not_rebuild_the_venv_while_a_suite_uses_it(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            command, env, calls, lock = self.launcher_sandbox(root)
            old = root / "e2e" / ".venv"
            (old / "bin").mkdir(parents=True)
            (old / "bin" / "python").write_text("#!/bin/sh\n")
            (old / "bin" / "python").chmod(0o755)
            (old / ".scaf-e2e-venv").touch()  # created by the launcher, but stale
            with open(lock, "a") as running_suite:
                fcntl.flock(running_suite, fcntl.LOCK_SH)
                process = subprocess.Popen(
                    command,
                    env=env,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                )
                try:
                    with self.assertRaises(subprocess.TimeoutExpired):
                        process.wait(timeout=2)
                    self.assertFalse(calls.exists(), "venv rebuilt under a running suite")
                finally:
                    fcntl.flock(running_suite, fcntl.LOCK_UN)
            output = process.communicate(timeout=30)[0]
            self.assertEqual(process.returncode, 0, output)
            self.assertIn("waiting", output)
            lines = calls.read_text().splitlines()
            self.assertEqual(lines[0], "venv")
            self.assertEqual(lines[-2:], ["python -m e2e.run", "leased"])

    def test_warm_launcher_starts_beside_a_running_suite(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            command, env, calls, lock = self.launcher_sandbox(root)
            first = subprocess.run(command, env=env, capture_output=True, text=True, timeout=30)
            self.assertEqual(first.returncode, 0, first.stderr)
            with open(lock, "a") as running_suite:
                fcntl.flock(running_suite, fcntl.LOCK_SH)
                second = subprocess.run(
                    command, env=env, capture_output=True, text=True, timeout=10
                )
            self.assertEqual(second.returncode, 0, second.stderr)
            self.assertEqual(calls.read_text().splitlines().count("venv"), 1)

    def test_activated_managed_venv_holds_the_shared_lock(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            command, env, calls, lock = self.launcher_sandbox(root)
            first = subprocess.run(command, env=env, capture_output=True, text=True, timeout=30)
            self.assertEqual(first.returncode, 0, first.stderr)
            calls.unlink()
            env = {**env, "VIRTUAL_ENV": str(root / "e2e" / ".venv")}
            result = subprocess.run(command, env=env, capture_output=True, text=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(calls.read_text().splitlines(), ["python -m e2e.run", "leased"])

    def test_launcher_retries_an_interrupted_venv_creation(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            command, env, calls, lock = self.launcher_sandbox(root)
            fake = root / "bin" / "python3"
            interrupt = root / "interrupt"
            interrupt.touch()
            # Fail once, after any clearing, as an interrupted build would.
            fake.write_text(
                fake.read_text().replace(
                    '  echo venv >> ',
                    f'  if [ -e "{interrupt}" ]; then rm "{interrupt}"; '
                    'mkdir -p "$dir"; exit 1; fi\n  echo venv >> ',
                    1,
                )
            )
            first = subprocess.run(command, env=env, capture_output=True, text=True, timeout=30)
            self.assertNotEqual(first.returncode, 0)
            second = subprocess.run(command, env=env, capture_output=True, text=True, timeout=30)
            self.assertEqual(second.returncode, 0, second.stderr)
            self.assertIn("venv", calls.read_text().splitlines())

    def test_launcher_rebuilds_the_venv_after_a_python_upgrade_in_place(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            command, env, calls, lock = self.launcher_sandbox(root)
            for version, rebuilt in ((None, True), (None, False), ("3.99.0", True)):
                run_env = dict(env)
                if version:
                    run_env["SCAF_FAKE_PYTHON_VERSION"] = version
                calls.unlink(missing_ok=True)
                result = subprocess.run(
                    command, env=run_env, capture_output=True, text=True, timeout=30
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual("venv" in calls.read_text().splitlines(), rebuilt, version)

    def test_launcher_adopts_only_an_empty_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            command, env, calls, lock = self.launcher_sandbox(root)
            (root / "e2e" / ".venv").mkdir()
            result = subprocess.run(command, env=env, capture_output=True, text=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("venv", calls.read_text().splitlines())

    def test_launcher_refuses_a_directory_whose_only_entry_has_an_odd_name(self):
        """A name of only newlines must not make a foreign directory look empty."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            command, env, calls, lock = self.launcher_sandbox(root)
            venv = root / "e2e" / ".venv"
            venv.mkdir()
            (venv / "\n").write_text("keep")
            result = subprocess.run(command, env=env, capture_output=True, text=True, timeout=30)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("not created by this launcher", result.stderr)
            self.assertEqual((venv / "\n").read_text(), "keep")
            self.assertFalse((venv / ".scaf-e2e-venv").exists())
            self.assertFalse(calls.exists())

    def test_launcher_refuses_a_foreign_directory_in_place_of_its_venv(self):
        """A replacement at the same path, even reusing the inode, is not owned."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            command, env, calls, lock = self.launcher_sandbox(root)
            first = subprocess.run(command, env=env, capture_output=True, text=True, timeout=30)
            self.assertEqual(first.returncode, 0, first.stderr)
            venv = root / "e2e" / ".venv"
            # Keep the directory, and so its device and inode, but replace its contents.
            for entry in venv.iterdir():
                shutil.rmtree(entry) if entry.is_dir() else entry.unlink()
            (venv / "keep.txt").write_text("keep")
            calls.unlink()
            result = subprocess.run(command, env=env, capture_output=True, text=True, timeout=30)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("not created by this launcher", result.stderr)
            self.assertEqual((venv / "keep.txt").read_text(), "keep")
            self.assertFalse(calls.exists())

    def test_launcher_never_clears_a_directory_it_does_not_own(self):
        for kind in ("symlink", "symlink to a stamped venv", "unowned"):
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                command, env, calls, lock = self.launcher_sandbox(root)
                other = root / "other"
                other.mkdir()
                (other / "keep.txt").write_text("keep")
                venv = root / "e2e" / ".venv"
                if kind.startswith("symlink"):
                    if kind != "symlink":
                        (other / ".scaf-e2e-requirements").write_text("stale\n")
                    venv.symlink_to(other, target_is_directory=True)
                else:
                    shutil.copytree(other, venv)
                result = subprocess.run(
                    command, env=env, capture_output=True, text=True, timeout=30
                )
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("e2e/.venv", result.stderr)
                self.assertFalse(calls.exists())
                self.assertEqual((other / "keep.txt").read_text(), "keep")
                self.assertEqual((venv / "keep.txt").read_text(), "keep")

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

    def test_launcher_uses_an_active_virtual_environment_without_nix(self):
        launcher = e2e.E2E_DIR / "scripts" / "e2e-run.sh"
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            calls = root / "calls"
            fake_bin = root / "bin"
            venv_bin = root / "venv" / "bin"
            for program, name in ((fake_bin, "nix"), (venv_bin, "python")):
                program.mkdir(parents=True)
                (program / name).write_text(
                    f'#!/bin/sh\necho "{name} $*" >> "{calls}"\n'
                )
                (program / name).chmod(0o755)
            tools = {
                str(Path(shutil.which(name)).parent) for name in ("bash", "dirname")
            }
            env = {
                "PATH": os.pathsep.join([str(fake_bin), *sorted(tools)]),
                "HOME": directory,
                "VIRTUAL_ENV": str(root / "venv"),
            }
            result = subprocess.run(
                [shutil.which("bash"), str(launcher), "--", "-k", "navigation"],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(
                calls.read_text().splitlines(),
                ["python -m e2e.run -- -k navigation"],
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
