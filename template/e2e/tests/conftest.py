"""Use tracked Chromium contexts and retain readable test failure context."""

import os
import re
from hashlib import sha256
from pathlib import Path

import pytest
from playwright.sync_api import Error

from e2e.targets import basic_credentials

PAGES = pytest.StashKey[list]()
SNAPSHOT = pytest.StashKey[str]()


@pytest.fixture(scope="session")
def backend_url():
    return os.environ["SCAF_E2E_BACKEND_URL"]


@pytest.fixture(scope="session")
def nextjs():
    return os.environ["SCAF_E2E_NEXTJS"] == "1"


@pytest.fixture(scope="session")
def public_url():
    return os.environ["SCAF_E2E_PUBLIC_URL"]


@pytest.fixture(scope="session")
def browser_context_args(browser_context_args, playwright):
    return {
        **browser_context_args,
        **playwright.devices["Desktop Chrome"],
        "viewport": {"width": 1280, "height": 720},
        "device_scale_factor": 1,
    }


@pytest.fixture
def open_page(new_context, request):
    def open_for(origin):
        options = {}
        if credentials := basic_credentials(os.environ):
            username, password = credentials
            options["http_credentials"] = {
                "origin": origin,
                "username": username,
                "password": password,
            }
        page = new_context(**options).new_page()
        request.node.stash.setdefault(PAGES, []).append(page)
        return page

    return open_for


def redact(text):
    for name in (
        "E2E_BASIC_AUTH_USERNAME",
        "E2E_BASIC_AUTH_PASSWORD",
        "E2E_WAGTAIL_USERNAME",
        "E2E_WAGTAIL_PASSWORD",
    ):
        if secret := os.environ.get(name):
            text = text.replace(secret, "[redacted]")
    return text


def redact_json(value):
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, dict):
        return {key: redact_json(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact_json(item) for item in value]
    return value


@pytest.hookimpl(optionalhook=True)
def pytest_json_modifyreport(json_report):
    # pytest-json-report reads captured streams and logs independently of report.sections.
    for test in json_report.get("tests", ()):
        for when in ("setup", "call", "teardown"):
            stage = test.get(when, {})
            for key in stage.keys() - {"duration", "outcome"}:
                stage[key] = redact_json(stage[key])
    for warning in json_report.get("warnings", ()):
        warning["message"] = redact(warning["message"])
    for collector in json_report.get("collectors", ()):
        if "longrepr" in collector:
            collector["longrepr"] = redact(collector["longrepr"])


def snapshot_page(item):
    for page in reversed(item.stash.get(PAGES, [])):
        if page.is_closed():
            continue
        try:
            body = page.locator("body").inner_text(timeout=750)
        except Error:
            continue
        return redact(body)[:3000]
    return ""


@pytest.hookimpl(hookwrapper=True, tryfirst=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    report = outcome.get_result()
    if report.when == "call" or report.failed:
        snapshot = snapshot_page(item)
        if snapshot:
            item.stash[SNAPSHOT] = snapshot
    if not report.failed:
        return

    original = report.longreprtext
    sanitized = redact(original)
    if sanitized != original:
        report.longrepr = sanitized
    report.sections[:] = [(name, redact(text)) for name, text in report.sections]
    if not (directory := os.environ.get("SCAF_E2E_REPORT_DIR")):
        return
    digest = sha256(item.nodeid.encode()).hexdigest()[:12]
    test = re.sub(r"[^a-zA-Z0-9_-]", "-", item.name)[:120]
    path = Path(directory) / "failures" / f"{test}-{digest}" / "error-context.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    snapshot = item.stash.get(SNAPSHOT, "")
    with path.open("a", encoding="utf-8") as context:
        context.write(f"## {report.when} failure\n\n{sanitized[-2000:]}\n\n")
        if snapshot:
            context.write("Browser artifacts are retained under playwright/.\n\n")
            context.write(f"Visible page context\n\n{snapshot}\n\n")
        else:
            context.write(
                "Visible page context was unavailable. Check playwright/ for any retained artifacts.\n\n"
            )
