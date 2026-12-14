"""Exercise target selection and the cluster, forward and HTTP preflight checks."""

import errno
import socket
import types
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from template.e2e import run as e2e
from template.e2e.preflight import (
    check_http,
    check_workloads,
    live_forward,
    localhost_addresses,
)
from template.e2e.targets import PreflightError, Project, select_target

from tests.e2e_fixtures import PROJECT, WORKLOADS


class E2EPreflightTests(unittest.TestCase):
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
        # How the form submits is checked in Chromium before credentials are
        # typed (tests/test_e2e_login_guard.py); preflight only identifies it.
        two_forms = wagtail.replace("</form>", "</form>" + wagtail.split("class=\"login\">")[1])
        for body, ready in (
            (wagtail, True),
            (wagtail.replace(' method="post"', ""), True),
            (generic, False),
            (lookalike, False),
            (two_forms, False),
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
