"""Prove local target identity and check service readiness before pytest."""

import errno
import json
import re
import socket
import subprocess
import time
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlsplit

from .targets import PreflightError, basic_credentials


def command_output(command, env, error):
    try:
        return subprocess.run(
            command, env=env, capture_output=True, text=True, timeout=12, check=True
        ).stdout
    except (OSError, subprocess.SubprocessError):
        raise PreflightError(error) from None


def command_json(command, env, error):
    try:
        value = json.loads(command_output(command, env, error))
    except ValueError:
        raise PreflightError(error) from None
    if not isinstance(value, dict):
        raise PreflightError(error)
    return value


def kube_identity(env, context, namespace):
    message = (
        f"Select {context} in kubectl and recreate its local kind kubeconfig if needed."
    )
    config = command_json(
        ["kubectl", "config", "view", "--minify", "--flatten", "--raw", "-o", "json"],
        env,
        message,
    )
    try:
        selected = config["contexts"][0]["context"]
        cluster = config["clusters"][0]["cluster"]
        ca = cluster["certificate-authority-data"]
        server = cluster["server"]
        url = urlsplit(server)
        valid = (
            config["current-context"] == context
            and selected.get("namespace", "default") == namespace
            and ca
            and url.scheme == "https"
            and url.hostname in ("127.0.0.1", "::1", "localhost")
            and url.port
            and not (url.username or url.password or url.query or url.fragment)
            and url.path in ("", "/")
            and not any(
                cluster.get(key)
                for key in (
                    "insecure-skip-tls-verify",
                    "proxy-url",
                    "tls-server-name",
                )
            )
        )
    except (KeyError, IndexError, TypeError, ValueError):
        raise PreflightError(message) from None
    if not valid:
        raise PreflightError(message)
    return server, ca


def verify_kind(project, context, env, directory):
    active = kube_identity(env, context, project.namespace)
    provider = command_output(
        ["kind", "get", "kubeconfig", "--name", context.removeprefix("kind-")],
        env,
        f"Start the kind cluster for {context} and verify Docker is running.",
    )
    kubeconfig = directory / "verified-kubeconfig"
    kubeconfig.touch(mode=0o600)
    kubeconfig.write_text(provider, encoding="utf-8")
    verified = {**env, "KUBECONFIG": str(kubeconfig), "SCAF_E2E_CONTEXT": context}
    if kube_identity(verified, context, project.namespace) != active:
        raise PreflightError(
            f"The selected {context} endpoint or CA differs from the live kind cluster. "
            "Restore its kubeconfig with kind export kubeconfig."
        )
    return verified, active


def kubectl(project, env, request_timeout="8s"):
    return [
        "kubectl",
        "--kubeconfig",
        env["KUBECONFIG"],
        "--context",
        env["SCAF_E2E_CONTEXT"],
        "--namespace",
        project.namespace,
        f"--request-timeout={request_timeout}",
    ]


def verify_tilt(project, root, env, identity):
    port = env.get("TILT_PORT", "10350")
    if not port.isascii() or not port.isdecimal() or not 1 <= int(port) <= 65535:
        raise PreflightError("Set TILT_PORT to the running Tilt UI's loopback port.")
    message = "Start this project's tilt up with the default localhost binding and regular forwards."
    tilt = ["tilt", "get", "--host=127.0.0.1", f"--port={port}", "-o", "json"]
    files = command_json(tilt + ["tiltfiles"], env, message).get("items", [])
    if not any(
        spec.get("path") and Path(spec["path"]).resolve() == root / "Tiltfile"
        for spec in (item.get("spec", {}) for item in files)
    ):
        raise PreflightError(
            f"The Tilt session on port {port} belongs to another checkout. Do not stop "
            "it. Run with --disposable, or set TILT_PORT to this project's Tilt port."
        )
    cluster = command_json(tilt + ["cluster", "default"], env, message).get(
        "status", {}
    )
    connection = (cluster.get("connection") or {}).get("kubernetes", {})
    config = connection.get("configPath")
    if (
        cluster.get("error")
        or not cluster.get("connectedAt")
        or connection.get("context") != project.context
        or (connection.get("namespace") or "default") != project.namespace
        or not config
        or not Path(config).is_absolute()
        or not Path(config).is_file()
        or kube_identity(
            {**env, "KUBECONFIG": config}, project.context, project.namespace
        )
        != identity
    ):
        raise PreflightError(
            f"Tilt's cluster identity could not be verified. {message}"
        )

    addresses = localhost_addresses()
    forwards = command_json(tilt + ["portforwards"], env, message).get("items", [])
    for name, port in (("backend", 8000), ("frontend", 3000)):
        if name == "frontend" and not project.nextjs:
            continue
        pods = command_json(
            kubectl(project, env) + ["get", "pods", "-l", f"app={name}", "-o", "json"],
            env,
            f"Check the {name} pods in Tilt.",
        ).get("items", [])
        live_pods = {
            pod["metadata"]["name"]
            for pod in pods
            if not pod["metadata"].get("deletionTimestamp")
            and any(
                status.get("type") == "Ready" and status.get("status") == "True"
                for status in pod.get("status", {}).get("conditions", [])
            )
        }
        matching = [
            forward
            for forward in forwards
            if any(
                spec.get("localPort") == port for spec in forward["spec"]["forwards"]
            )
        ]
        if len(matching) != 1 or not live_forward(
            matching[0], live_pods, port, project.namespace, addresses
        ):
            raise PreflightError(
                f"Could not verify Tilt's live {name} forward on port {port}. {message}"
            )


def localhost_addresses():
    message = "Check the local hostname and loopback network configuration."
    canonical = {"127.0.0.1": socket.AF_INET, "::1": socket.AF_INET6}
    unavailable = {errno.EAFNOSUPPORT, errno.EPROTONOSUPPORT, errno.EADDRNOTAVAIL}
    try:
        resolved = {
            info[4][0]
            for info in socket.getaddrinfo("localhost", 0, type=socket.SOCK_STREAM)
        }
    except OSError:
        raise PreflightError(f"Could not resolve localhost. {message}") from None
    if not resolved or not resolved.issubset(canonical):
        raise PreflightError(
            f"localhost did not resolve to the standard loopback addresses. {message}"
        )

    # Chromium may try either canonical loopback address even if the OS
    # resolver lists only one. Skip a family only when it cannot bind locally.
    available = set()
    for address, family in canonical.items():
        try:
            with socket.socket(family, socket.SOCK_STREAM) as listener:
                listener.bind((address, 0))
        except OSError as error:
            if error.errno not in unavailable:
                raise PreflightError(
                    f"Could not verify loopback address {address}. {message}"
                ) from None
        else:
            available.add(address)
    if not resolved.intersection(available):
        raise PreflightError(f"localhost has no usable loopback address. {message}")
    return available


def live_forward(forward, live_pods, port, namespace, addresses):
    spec = forward["spec"]
    return (
        spec.get("cluster", "default") == "default"
        and (spec.get("namespace") or "default") == namespace
        and spec.get("podName") in live_pods
        and any(
            status.get("localPort") == port
            and status.get("containerPort") == port
            and addresses.issubset(status.get("addresses", []))
            and status.get("startedAt")
            and not status.get("error")
            for status in forward.get("status", {}).get("forwardStatuses", [])
        )
    )


def check_workloads(project, env):
    workloads = project.workloads
    result = command_json(
        kubectl(project, env) + ["get", "--ignore-not-found", *workloads, "-o", "json"],
        env,
        f"Could not read the local workloads. Check Tilt and these resources: {', '.join(workloads)}.",
    )
    ready = set()
    for item in result.get("items", []):
        metadata, status = item["metadata"], item.get("status", {})
        desired = item["spec"].get("replicas", 1)
        kind = item["kind"].lower()
        if (
            desired >= 1
            and status.get("observedGeneration") == metadata.get("generation")
            and status.get("replicas") == desired
            and status.get("updatedReplicas") == desired
            and status.get("readyReplicas") == desired
        ):
            if kind == "deployment" and status.get("availableReplicas") == desired:
                ready.add(f"{kind}/{metadata['name']}")
            if (
                kind == "statefulset"
                and status.get("currentRevision")
                and status["currentRevision"] == status.get("updateRevision")
            ):
                ready.add(f"{kind}/{metadata['name']}")
    if missing := set(workloads) - ready:
        raise PreflightError(
            f"Wait for these Tilt workloads to be ready: {', '.join(sorted(missing))}."
        )
    ports = {"postgres": 5432, "redis": 6379, "mailhog": 8025}
    if project.celery:
        ports["flower"] = 5555
    # Check the service network from the verified backend pod.
    probe = """
import json
import socket
import sys

failures = {}
for host, port in json.loads(sys.argv[1]).items():
    try:
        with socket.create_connection((host, port), timeout=1):
            pass
    except OSError:
        failures[host] = port
print(json.dumps(failures))
"""
    failed = command_json(
        kubectl(project, env)
        + [
            "exec",
            "deployment/backend",
            "-c",
            "backend",
            "--",
            "python",
            "-c",
            probe,
            json.dumps(ports),
        ],
        env,
        "Check service connectivity from the backend pod in Tilt.",
    )
    if failed:
        services = ", ".join(
            f"{host}:{ports[host]}" for host in ports if host in failed
        )
        raise PreflightError(f"Wait for these services to answer in Tilt: {services}.")


def starter_homepage(response, nextjs):
    if "text/html" not in response.headers.get("content-type", "").lower():
        return False
    if not nextjs:
        return response.headers.get("x-scaf-page") == "home"
    # The Next.js Home Page heading renders after the browser's GraphQL request.
    data = re.search(
        r'<script id="__NEXT_DATA__" type="application/json">(.*?)</script>',
        response.text,
        flags=re.DOTALL,
    )
    if not data:
        return False
    try:
        props = json.loads(data[1])
    except ValueError:
        return False
    return isinstance(props, dict) and props.get("page") == "/"


class LoginForms(HTMLParser):
    """Collect the Wagtail login forms inside body#wagtail.

    Each form records its attributes, whether it has a password field, and the
    attributes of its submit buttons, which can override the method and URL.
    """

    def __init__(self):
        super().__init__()
        self.wagtail = False
        self.form = None
        self.forms = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "body":
            self.wagtail = attrs.get("id") == "wagtail"
        elif tag == "form":
            classes = (attrs.get("class") or "").split()
            if self.wagtail and "login-form" in classes:
                self.form = {"attrs": attrs, "password": False, "submitters": []}
                self.forms.append(self.form)
            else:
                self.form = None
        elif self.form is not None and tag in ("input", "button"):
            kind = (
                attrs.get("type") or ("submit" if tag == "button" else "text")
            ).lower()
            if tag == "input" and attrs.get("name") == "password":
                self.form["password"] = True
            if kind in ("submit", "image"):
                self.form["submitters"].append(attrs)

    def handle_endtag(self, tag):
        if tag == "form":
            self.form = None


def posts_to(attrs, method_key, action_key, login_url, default_method, default_action):
    """Return whether these attributes submit with POST to login_url.

    A present override counts even when empty: browsers treat an empty or
    invalid method as GET, and an empty action as the page's own URL.
    """
    method = (attrs[method_key] or "") if method_key in attrs else default_method
    action = (attrs[action_key] or "") if action_key in attrs else default_action
    return method.lower() == "post" and urljoin(login_url, action) == login_url


def wagtail_login(html, login_url):
    """Return whether html is Wagtail's admin login, not any sign-in form.

    The page needs exactly one Wagtail login form with a password field. The
    form and every submit button must POST to login_url, so credentials never
    go into a URL or to another address.
    """
    parser = LoginForms()
    parser.feed(html)
    parser.close()
    forms = [form for form in parser.forms if form["password"]]
    if len(forms) != 1 or not forms[0]["submitters"]:
        return False
    form = forms[0]["attrs"]
    if not posts_to(form, "method", "action", login_url, "get", ""):
        return False
    return all(
        posts_to(
            button,
            "formmethod",
            "formaction",
            login_url,
            form.get("method") or "get",
            form.get("action") or "",
        )
        for button in forms[0]["submitters"]
    )


def check_http(target, project, env):
    import httpx

    probes = [
        (
            "Django readiness",
            f"{target.backend}/readiness",
            lambda r: r.text.strip() == "OK",
        ),
        (
            "public homepage",
            f"{target.public}/",
            lambda r: starter_homepage(r, project.nextjs),
        ),
    ]
    if project.wagtail:
        probes.append(
            (
                "Wagtail login",
                f"{target.backend}/cms/login/",
                lambda r: wagtail_login(r.text, f"{target.backend}/cms/login/"),
            )
        )
    auth = basic_credentials(env) if target.mode == "remote" else None
    deadline = time.monotonic() + (120 if target.mode == "disposable" else 15)
    with httpx.Client(timeout=5, trust_env=False, follow_redirects=False) as client:
        while True:
            failures = []
            for name, url, matches in probes:
                try:
                    response = client.get(url, auth=auth)
                    if response.status_code == 200 and matches(response):
                        continue
                    detail = f"HTTP {response.status_code} or unexpected response"
                except httpx.RequestError as error:
                    detail = type(error).__name__
                failures.append(f"{name} at {url} ({detail})")
            if not failures:
                return
            if time.monotonic() >= deadline:
                remedy = (
                    "Check the HTTPS origins, TLS and Basic Auth credentials."
                    if target.mode == "remote"
                    else "Check the Tilt logs and port forwards."
                )
                raise PreflightError(f"{'; '.join(failures)}. {remedy}")
            time.sleep(1)
