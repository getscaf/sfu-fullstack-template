"""Run browser verification against disposable, existing or remote deployments."""

import argparse
import json
import os
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
from contextlib import ExitStack
from importlib.metadata import version
from pathlib import Path
from secrets import token_urlsafe
from uuid import uuid4

from .evidence import parse_allowlist, promote
from .preflight import check_http, check_workloads, kubectl, verify_kind, verify_tilt
from .targets import (
    FIXTURE_KEYS,
    PreflightError,
    Project,
    existing_target,
    local_target,
    redact,
    reject_remote_options,
    remote_target,
)

ROOT = Path(__file__).resolve().parents[1]
E2E_DIR = ROOT / "e2e"
REPORTS = E2E_DIR / "reports"


def run_logged(command, log_path, env, cwd=ROOT):
    with log_path.open("w", encoding="utf-8", buffering=1) as log:
        process = subprocess.Popen(
            command,
            cwd=cwd,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            errors="replace",
            start_new_session=True,
        )
        try:
            with process.stdout:
                for line in process.stdout:
                    # Live output (-s, --capture=tee-sys) bypasses the pytest
                    # report hooks, so redact it before logging or printing.
                    line = redact(line, env)
                    log.write(line)
                    print(line, end="", flush=True)
            return process.wait()
        finally:
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGTERM)
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    os.killpg(process.pid, signal.SIGKILL)
                    process.wait()


def forward_ports():
    with ExitStack() as sockets:
        ports = []
        for _ in range(2):
            listener = sockets.enter_context(socket.socket())
            listener.bind(("127.0.0.1", 0))
            ports.append(str(listener.getsockname()[1]))
        return ports


def collect_diagnostics(report_dir, env, project):
    command = kubectl(project, env)
    with (report_dir / "diagnostics.log").open("w", encoding="utf-8") as log:
        for args in (
            ["get", "pods,services,persistentvolumeclaims", "-o", "wide"],
            ["get", "events", "--sort-by=.lastTimestamp"],
            ["logs", "deployment/backend", "--all-containers", "--tail=100"],
            ["logs", "statefulset/postgres", "--all-containers", "--tail=100"],
            ["logs", "deployment/frontend", "--all-containers", "--tail=100"],
        ):
            if args[0:2] == ["logs", "deployment/frontend"] and not project.nextjs:
                continue
            log.write(f"\n$ kubectl {' '.join(args)}\n")
            log.flush()
            try:
                subprocess.run(
                    command + args,
                    env=env,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    timeout=15,
                    check=False,
                )
            except (OSError, subprocess.TimeoutExpired) as error:
                log.write(f"{error}\n")


def verify(requirements):
    missing = [name for name in requirements if shutil.which(name) is None]
    if missing:
        print(f"Missing required programs: {', '.join(missing)}", file=sys.stderr)
        return 1
    # Import and launch checks run in a subprocess because Playwright's greenlet
    # needs the Nix library path, which is scoped to browser subprocesses.
    return subprocess.run(
        [sys.executable, "-m", "e2e.run", "--check-browser"],
        cwd=ROOT,
        env=browser_environment(os.environ),
        check=False,
    ).returncode


def check_modules():
    for module in (
        "httpx",
        "playwright",
        "pytest",
        "pytest_jsonreport",
        "pytest_playwright",
    ):
        try:
            __import__(module)
        except ImportError as error:
            print(
                f"{error}. Install dependencies with python3 -m pip install "
                "-r e2e/requirements.txt.",
                file=sys.stderr,
            )
            return 1
    return 0


def browser_environment(env):
    environment = dict(env)
    nix_library_path = environment.get("SCAF_E2E_NIX_LIBRARY_PATH")
    if nix_library_path:
        inherited = environment.get("LD_LIBRARY_PATH")
        environment["LD_LIBRARY_PATH"] = os.pathsep.join(
            path for path in (nix_library_path, inherited) if path
        )
    return environment


def verify_browser():
    installed = version("playwright")
    nix_version = os.environ.get("SCAF_E2E_NIX_PLAYWRIGHT_VERSION")
    if nix_version and installed != nix_version:
        print(
            f"Python Playwright {installed} does not match Nix Chromium's "
            f"Playwright {nix_version}. Run python3 -m pip install -r "
            "e2e/requirements.txt in a fresh nix develop shell.",
            file=sys.stderr,
        )
        return 1

    try:
        from playwright.sync_api import Error, sync_playwright
    except ImportError as error:
        print(
            f"Could not import Playwright: {error}. Install dependencies with "
            "python3 -m pip install -r e2e/requirements.txt.",
            file=sys.stderr,
        )
        return 1

    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(timeout=15_000)
            browser.close()
    except (Error, OSError) as error:
        print(f"Playwright Chromium could not launch: {error}", file=sys.stderr)
        if nix_version:
            remedy = "Re-enter nix develop to provision its pinned browser and Node."
        elif sys.platform.startswith("linux"):
            remedy = "Run python3 -m playwright install --with-deps chromium."
        else:
            remedy = "Run python3 -m playwright install chromium."
        print(remedy, file=sys.stderr)
        return 1
    return 0


def delete_cluster(cluster, report_dir, env):
    try:
        status = run_logged(
            ["kind", "delete", "cluster", "--name", cluster],
            report_dir / "cleanup.log",
            env,
        )
    except KeyboardInterrupt:
        status = 130
    except OSError as error:
        print(f"E2E cleanup failed: {error}", file=sys.stderr)
        status = 1
    if status:
        print(
            f"Could not delete {cluster}. Retry with "
            f"kind delete cluster --name {cluster}",
            file=sys.stderr,
        )
    return status


def report_directory():
    REPORTS.mkdir(parents=True, exist_ok=True)
    report = Path(tempfile.mkdtemp(prefix="run-", dir=REPORTS))
    print(f"E2E reports: {report}", flush=True)
    return report


def run_suite(project, report_dir, requested=(), pytest_args=()):
    """Run the suite in a new kind cluster, then delete the cluster."""
    cluster = f"scaf-e2e-{uuid4().hex[:12]}"
    backend_port, frontend_port = forward_ports()

    with tempfile.TemporaryDirectory(prefix="scaf-e2e-") as temp_dir:
        kubeconfig = str(Path(temp_dir) / "kubeconfig")
        env = {
            **os.environ,
            "KUBECONFIG": kubeconfig,
            "SCAF_E2E_CONTEXT": f"kind-{cluster}",
            "SCAF_E2E_BACKEND_PORT": backend_port,
            "SCAF_E2E_FRONTEND_PORT": frontend_port,
            "SCAF_E2E_PYTHON": sys.executable,
            "SCAF_E2E_REPORT_DIR": str(report_dir),
            "SCAF_E2E_CAPTURE_NAMES": ",".join(requested),
            "SCAF_E2E_PYTEST_ARGS": shlex.join(pytest_args),
        }
        status = 1
        try:
            status = run_logged(
                ["kind", "create", "cluster", "--name", cluster, "--wait", "120s"],
                report_dir / "kind.log",
                env,
            )
            if status == 0:
                status = run_logged(
                    [
                        "tilt",
                        "ci",
                        "--host=127.0.0.1",
                        "--port=0",
                        "--context",
                        env["SCAF_E2E_CONTEXT"],
                    ],
                    report_dir / "tilt.log",
                    env,
                )
        except KeyboardInterrupt:
            status = 130
        except OSError as error:
            print(f"E2E execution failed: {error}", file=sys.stderr)
            status = 1
        finally:
            try:
                if status and Path(kubeconfig).exists():
                    collect_diagnostics(report_dir, env, project)
            finally:
                cleanup = delete_cluster(cluster, report_dir, env)
                status = status or cleanup
    return status


def print_outcome(status, report_dir):
    outcome = "failed" if status else "passed"
    print(f"E2E verification {outcome}. Reports: {report_dir}", flush=True)
    contexts = sorted(Path(report_dir).glob("failures/*/error-context.md"))
    if status and contexts:
        print("Read each failure's error context first:", flush=True)
        for context in contexts:
            print(f"  {context}", flush=True)


def pytest_command(report_dir, extra=()):
    """Return the pytest command to run from E2E_DIR.

    From there, pytest.ini's testpaths selects the suite when no test paths are
    given, and test paths are relative to e2e/, like the node IDs pytest prints.
    """
    return [
        sys.executable,
        "-m",
        "pytest",
        "-ra",
        "--json-report",
        "--tracing=retain-on-failure",
        "--screenshot=only-on-failure",
        f"--output={report_dir / 'playwright'}",
        # pytest clears --basetemp before use, so give it a folder the run owns.
        # Coming after PYTEST_ADDOPTS and ini addopts, this value wins.
        f"--basetemp={report_dir / 'pytest-tmp'}",
        f"--json-report-file={report_dir / 'test-report.json'}",
        *extra,
    ]


def run_pytest(project, target, report_dir, env):
    env = target.environment(project, env)
    env["SCAF_E2E_REPORT_DIR"] = str(report_dir)
    test_report = report_dir / "test-report.json"
    status = 1
    cleanup = None
    try:
        if project.wagtail and target.mode != "remote":
            key = uuid4().hex[:24]
            password = token_urlsafe()
            email = f"scaf-e2e-{key}@example.test"
            cleanup = fixture_command(project, env, "cleanup", key, email)
            print(f"Wagtail fixture run key: {key}", flush=True)
            fixture = run_fixture(
                fixture_command(project, env, "seed", key, email), env, password
            )
            env.update(fixture)

        status = run_logged(
            pytest_command(
                report_dir, shlex.split(env.get("SCAF_E2E_PYTEST_ARGS", ""))
            ),
            report_dir / "pytest.log",
            browser_environment(env),
            cwd=E2E_DIR,
        )
        if not status and summary_only(test_report):
            # Inherited options, such as PYTEST_ADDOPTS or pytest.ini, can still
            # set it, and then no scenario would ever count as passed.
            print(
                "pytest wrote a JSON report without per-test results, so the runner "
                "cannot tell which scenarios passed. Remove --json-report-summary "
                "from PYTEST_ADDOPTS and pytest configuration.",
                file=sys.stderr,
            )
            status = 1
        elif not status and not passed_tests(test_report):
            # --collect-only, --setup-only, --help, or scenarios that all skip
            # exit 0 without a passing scenario, which is not verification.
            print(
                "pytest exited without error, but no scenario passed.", file=sys.stderr
            )
            status = 1
        if not status and target.strict_publish and not publish_passed(test_report):
            raise PreflightError(
                "Strict remote publish requires a passing Wagtail publish test."
            )
    finally:
        if cleanup:
            try:
                run_fixture(cleanup, env)
            except (PreflightError, KeyboardInterrupt) as error:
                status = status or 1
                reason = (
                    "Fixture cleanup was interrupted."
                    if isinstance(error, KeyboardInterrupt)
                    else str(error)
                )
                print(reason, file=sys.stderr)
                print(
                    f"Fixture cleanup failed for {key}. After verifying the local kind "
                    "context, retry "
                    + shlex.join(
                        [
                            "kubectl",
                            "--context",
                            env["SCAF_E2E_CONTEXT"],
                            "--namespace",
                            project.namespace,
                            *cleanup[cleanup.index("exec") :],
                        ]
                    ),
                    file=sys.stderr,
                )
    return status


def summary_only(report):
    """Return True if the JSON report exists but lists no per-test results."""
    try:
        data = json.loads(report.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(data, dict) and "tests" not in data


def passed_tests(report):
    """Return the report's tests whose body ran and passed.

    Setup-only items have no call, and pytest.skip() in the body records a
    skipped call, so neither counts.
    """
    try:
        tests = json.loads(report.read_text(encoding="utf-8"))["tests"]
    except (OSError, ValueError, KeyError):
        return []
    return [
        result for result in tests if result.get("call", {}).get("outcome") == "passed"
    ]


def publish_passed(report):
    return any(
        result["nodeid"]
        .partition("[")[0]
        .endswith("test_wagtail.py::test_editor_publishes_updated_intro")
        for result in passed_tests(report)
    )


def fixture_failure(command, error, env, password):
    """Describe why a fixture command failed, without credentials."""
    if isinstance(error, subprocess.TimeoutExpired):
        return f"the command timed out after {error.timeout:g} seconds."
    if isinstance(error, OSError):
        return f"could not start {command[0]} ({error.strerror or error})."
    output = (
        getattr(error, "stderr", "") or getattr(error, "stdout", "") or ""
    ).strip()
    # Redact the whole output first, so the limits below cannot cut a
    # credential into a fragment that no longer matches it.
    if password:
        output = output.replace(password, "[redacted]")
    output = redact(output, env)
    # Keep the end, where Django prints the error, and bound its size.
    detail = "\n".join(output.splitlines()[-10:])[-1500:]
    code = getattr(error, "returncode", "unknown")
    return f"the command exited with status {code}." + (f"\n{detail}" if detail else "")


def fixture_command(project, env, operation, key, email):
    interactive = ["-i"] if operation == "seed" else []
    return kubectl(project, env, request_timeout="25s") + [
        "exec",
        *interactive,
        "deployment/backend",
        "-c",
        "backend",
        "--",
        "python",
        "manage.py",
        f"scaf_e2e_{operation}",
        "--run-key",
        key,
        "--email",
        email,
    ]


def run_fixture(command, env, password=None):
    for attempt in range(2):
        try:
            result = subprocess.run(
                command,
                env=env,
                capture_output=True,
                text=True,
                timeout=30,
                input=f"{password}\n" if password else None,
                check=True,
            )
            break
        except (OSError, subprocess.SubprocessError) as error:
            if attempt == 0:
                time.sleep(1)
                continue
            action = "seed" if password else "clean up"
            raise PreflightError(
                f"Could not {action} the owned local Wagtail fixture: "
                f"{fixture_failure(command, error, env, password)}\n"
                "Check the backend in Tilt and verify fixture ownership."
            ) from None
    if not password:
        return {}
    try:
        fixture = json.loads(result.stdout.strip().splitlines()[-1])
        fixture["PASSWORD"] = password
        return {f"E2E_WAGTAIL_{key}": fixture[key] for key in FIXTURE_KEYS}
    except (IndexError, KeyError, TypeError, ValueError):
        raise PreflightError(
            "The Wagtail seed command returned an invalid fixture."
        ) from None


def run_target(project, target, report_dir, temporary, env, context=None):
    if context:
        env, identity = verify_kind(project, context, env, temporary)
        if target.mode == "existing":
            verify_tilt(project, ROOT, env, identity)
        check_workloads(project, env)
    check_http(target, project, env)
    return run_pytest(project, target, report_dir, env)


# pytest and pytest-playwright clear --basetemp and --output before the run, and
# the runner relies on its own report file and failure artifacts.
RUNNER_OPTIONS = (
    "--output",
    "--basetemp",
    "--json-report-file",
    "--screenshot",
    "--tracing",
    # Drops the per-test results the runner reads to decide what passed.
    "--json-report-summary",
)


def parse_arguments(argv):
    if "--" in argv:
        split = argv.index("--")
        argv, extra = argv[:split], argv[split + 1 :]
    else:
        extra = []
    parser = argparse.ArgumentParser(
        prog="e2e/scripts/e2e-run.sh",
        description=__doc__,
        epilog="Arguments after -- go to pytest, for example -- -k navigation --headed.",
    )
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument(
        "--existing",
        dest="mode",
        action="store_const",
        const="existing",
        help="use this project's running Tilt stack",
    )
    modes.add_argument(
        "--disposable",
        dest="mode",
        action="store_const",
        const="disposable",
        help="start a fresh kind cluster even if Tilt is running",
    )
    mode = parser.parse_args(argv).mode
    for arg in extra:
        if arg.startswith("@"):
            # pytest reads @file itself, so the options inside would skip this check.
            parser.error(
                "pytest argument files (@file) cannot be forwarded; "
                "pass the options directly."
            )
        option = arg.partition("=")[0]
        if option in RUNNER_OPTIONS:
            parser.error(
                f"{option} cannot be passed to pytest; the runner owns its reports."
            )
    return mode, extra


def tilt_running(env):
    port = env.get("TILT_PORT", "10350")
    if not port.isascii() or not port.isdecimal() or not 1 <= int(port) <= 65535:
        # Let the existing-stack preflight report the invalid port.
        return True
    try:
        with socket.create_connection(("127.0.0.1", int(port)), timeout=0.5):
            return True
    except OSError:
        return False


def local_mode(flag, env):
    """Choose the run's mode: None for remote, else "existing" or "disposable".

    This is the one place that checks the mode flags against the environment.
    A local run reuses a running Tilt unless a flag chooses.
    """
    if "E2E_BASE_URL" in env:
        if flag:
            raise PreflightError(f"Choose either --{flag} or E2E_BASE_URL.")
        return None
    reject_remote_options(env)
    if flag:
        return flag
    return "existing" if tilt_running(env) else "disposable"


def main(argv):
    if argv == ["--check-browser"]:
        return check_modules() or verify_browser()
    project = Project.load()
    env = dict(os.environ)
    try:
        if argv == ["--tilt-child"]:
            context = env.get("SCAF_E2E_CONTEXT", "")
            if not context.startswith("kind-scaf-e2e-") or not env.get("KUBECONFIG"):
                raise PreflightError(
                    "Use e2e/scripts/e2e-run.sh to provision the disposable cluster."
                )
            target = local_target(
                project,
                "disposable",
                env["SCAF_E2E_BACKEND_PORT"],
                env["SCAF_E2E_FRONTEND_PORT"],
            )
            with tempfile.TemporaryDirectory(prefix="scaf-e2e-target-") as directory:
                return run_target(
                    project,
                    target,
                    Path(env["SCAF_E2E_REPORT_DIR"]),
                    Path(directory),
                    env,
                    context,
                )

        flag, pytest_args = parse_arguments(argv)
        mode = local_mode(flag, env)
        if mode and not flag:
            reason = (
                "reusing the running Tilt stack"
                if mode == "existing"
                else "no Tilt stack is running, so starting a disposable kind cluster"
            )
            print(
                f"E2E mode: {reason}. Pass --existing or --disposable to choose.",
                flush=True,
            )
        requested = parse_allowlist(env.get("E2E_SCREENSHOTS", ""))
        # The Tilt child builds the disposable target once the ports are known.
        target = None
        if mode != "disposable":
            target = existing_target(project) if mode else remote_target(project, env)
        if verify(("docker", "kind", "kubectl", "tilt") if mode else ()):
            return 1
        report = report_directory()
        if target is None:
            status = run_suite(project, report, requested, pytest_args)
        else:
            env["SCAF_E2E_CAPTURE_NAMES"] = ",".join(requested)
            env["SCAF_E2E_PYTEST_ARGS"] = shlex.join(pytest_args)
            with tempfile.TemporaryDirectory(prefix="scaf-e2e-target-") as directory:
                status = run_target(
                    project,
                    target,
                    report,
                    Path(directory),
                    env,
                    project.context if mode == "existing" else None,
                )
        # One owner decides whether this run may replace committed screenshots.
        if not status:
            promote(report, requested, ROOT / "docs" / "screenshots", ROOT)
        print_outcome(status, report)
        return status
    except PreflightError as error:
        print(f"E2E preflight failed: {error}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
    except OSError as error:
        print(f"E2E execution failed: {error}", file=sys.stderr)
        return 1


def interrupt(signum, frame):
    raise KeyboardInterrupt


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    sys.exit(main(sys.argv[1:]))
