"""Validate E2E target selection before contacting a deployment."""

import json
import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

PROJECT = Path(__file__).with_name("project.json")
FIXTURE_KEYS = ("USERNAME", "PASSWORD", "EDIT_PATH", "PUBLIC_PATH", "FIXTURE_MARKER")


class PreflightError(RuntimeError):
    """An actionable error that can be printed without exposing credentials."""


SECRET_VARIABLES = (
    "E2E_BASIC_AUTH_USERNAME",
    "E2E_BASIC_AUTH_PASSWORD",
    "E2E_WAGTAIL_USERNAME",
    "E2E_WAGTAIL_PASSWORD",
)


def secret_forms(secret):
    """Return the secret as written and as repr() and JSON escape it.

    pytest's --showlocals and tracebacks print repr() of locals, and reports
    may carry JSON-escaped text, so each escaped form must be hidden too.
    """
    forms = {
        secret,
        repr(secret)[1:-1],
        json.dumps(secret)[1:-1],
        json.dumps(secret, ensure_ascii=False)[1:-1],
    }
    return {form for form in forms if form}


def redact(text, env):
    """Replace each configured credential in text.

    Matches are found in the original text and merged, so a credential that
    contains or overlaps another is still hidden in full.
    """
    hidden = [False] * len(text)
    for name in SECRET_VARIABLES:
        if not (secret := env.get(name)):
            continue
        for form in secret_forms(secret):
            start = text.find(form)
            while start != -1:
                hidden[start : start + len(form)] = [True] * len(form)
                start = text.find(form, start + 1)
    if not any(hidden):
        return text
    parts = []
    for index, character in enumerate(text):
        if not hidden[index]:
            parts.append(character)
        elif index == 0 or not hidden[index - 1]:
            parts.append("[redacted]")
    return "".join(parts)


@dataclass(frozen=True)
class Project:
    context: str
    namespace: str
    nextjs: bool
    wagtail: bool
    celery: bool
    # Rendered once in project.json; the Tiltfile waits for the same list.
    workloads: tuple

    @classmethod
    def load(cls):
        data = json.loads(PROJECT.read_text(encoding="utf-8"))
        return cls(**{**data, "workloads": tuple(data["workloads"])})


@dataclass(frozen=True)
class Target:
    mode: str
    public: str
    backend: str
    strict_publish: bool = False

    def environment(self, project, env):
        return {
            **env,
            "SCAF_E2E_MODE": self.mode,
            "SCAF_E2E_PUBLIC_URL": self.public,
            "SCAF_E2E_BACKEND_URL": self.backend,
            "SCAF_E2E_NEXTJS": str(int(project.nextjs)),
            "SCAF_E2E_WAGTAIL": str(int(project.wagtail)),
        }


def https_origin(name, value):
    message = f"{name} must be an HTTPS origin such as https://sandbox.example.test."
    if not value or re.search(r"[\s\x00-\x1f\x7f\\%?#@]", value):
        raise PreflightError(message)
    try:
        url = urlsplit(value)
        port = url.port
    except ValueError:
        raise PreflightError(message) from None
    if (
        url.scheme != "https"
        or not url.hostname
        or url.path not in ("", "/")
        or url.netloc.endswith(":")
        or port == 0
    ):
        raise PreflightError(message)
    host = url.hostname
    if ":" in host:
        host = f"[{host}]"
    return f"https://{host}" + (f":{port}" if port and port != 443 else "")


def fixture_path(name, path):
    if not re.fullmatch(r"/[a-zA-Z0-9/_-]+", path) or "//" in path:
        raise PreflightError(
            f"{name} must be a same-origin relative path without a query."
        )


REMOTE_OPTIONS = (
    "E2E_BACKEND_URL",
    "E2E_BASIC_AUTH_USERNAME",
    "E2E_BASIC_AUTH_PASSWORD",
    "E2E_REQUIRE_WAGTAIL_PUBLISH",
    *(f"E2E_WAGTAIL_{key}" for key in FIXTURE_KEYS),
)


def reject_remote_options(env):
    """Stop a local run that was given options only remote mode reads."""
    if any(key in env for key in REMOTE_OPTIONS):
        raise PreflightError("Set E2E_BASE_URL to use remote E2E options.")


def existing_target(project):
    """Return the target for this checkout's running Tilt stack."""
    return local_target(project, "existing", "8000", "3000", host="localhost")


def remote_target(project, env):
    """Return the HTTPS target that E2E_BASE_URL and its options describe."""
    public = https_origin("E2E_BASE_URL", env["E2E_BASE_URL"])
    backend = https_origin("E2E_BACKEND_URL", env.get("E2E_BACKEND_URL", public))
    basic_credentials(env)
    strict = env.get("E2E_REQUIRE_WAGTAIL_PUBLISH", "0")
    if strict not in ("0", "1"):
        raise PreflightError("Set E2E_REQUIRE_WAGTAIL_PUBLISH to 0 or 1.")
    fixture_keys = [f"E2E_WAGTAIL_{key}" for key in FIXTURE_KEYS]
    if strict == "1":
        if not project.wagtail:
            raise PreflightError("Strict publish requires a Wagtail-enabled project.")
        missing = [key for key in fixture_keys if not env.get(key, "").strip()]
        if missing:
            raise PreflightError(f"Strict publish requires {', '.join(missing)}.")
        fixture_path("E2E_WAGTAIL_EDIT_PATH", env["E2E_WAGTAIL_EDIT_PATH"])
        fixture_path("E2E_WAGTAIL_PUBLIC_PATH", env["E2E_WAGTAIL_PUBLIC_PATH"])
        if not re.fullmatch(
            r"/cms/pages/[1-9][0-9]*/edit/", env["E2E_WAGTAIL_EDIT_PATH"]
        ):
            raise PreflightError(
                "E2E_WAGTAIL_EDIT_PATH must point to a Wagtail edit form."
            )
        if env.get("E2E_SCREENSHOTS", "").strip():
            raise PreflightError(
                "Use an empty E2E_SCREENSHOTS for strict remote publish."
            )
    elif any(key in env for key in fixture_keys):
        raise PreflightError(
            "Set E2E_REQUIRE_WAGTAIL_PUBLISH=1 to use remote fixtures."
        )
    return Target("remote", public, backend, strict == "1")


def local_target(project, mode, backend_port, frontend_port, host="127.0.0.1"):
    for port in (backend_port, frontend_port):
        if not port.isascii() or not port.isdecimal() or not 1 <= int(port) <= 65535:
            raise PreflightError(
                "Restart the E2E runner to assign valid loopback ports."
            )
    backend = f"http://{host}:{backend_port}"
    public = f"http://{host}:{frontend_port}" if project.nextjs else backend
    return Target(mode, public, backend)


def basic_credentials(env):
    username = env.get("E2E_BASIC_AUTH_USERNAME")
    password = env.get("E2E_BASIC_AUTH_PASSWORD")
    if username is None and password is None:
        return None
    if not username or not password or ":" in username:
        raise PreflightError(
            "Set both E2E Basic Auth variables and use a username without a colon."
        )
    return username, password
