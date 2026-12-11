#!/usr/bin/env bash
# Prepare the browser E2E environment, then run the suite.
#
# Usage: e2e/scripts/e2e-run.sh [--existing | --disposable] [-- PYTEST_ARGS...]
#
# Outside a Nix shell, the script re-enters itself through `nix develop` when Nix
# is installed. It then creates e2e/.venv and installs the requirements, but only
# when e2e/requirements.txt or the base Python changes. An active virtual
# environment, CI, or SCAF_E2E_NO_NIX=1 / SCAF_E2E_NO_VENV=1 skips those steps.
set -euo pipefail
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$root"

if [[ -z "${IN_NIX_SHELL:-}" && -z "${SCAF_E2E_NO_NIX:-}" && -z "${CI:-}" \
    && -z "${VIRTUAL_ENV:-}" ]] && command -v nix >/dev/null 2>&1; then
    echo "E2E: entering the project's Nix shell (the first run can take a few minutes)" >&2
    exec nix --extra-experimental-features "nix-command flakes" develop \
        --command bash "$root/e2e/scripts/e2e-run.sh" "$@"
fi

python=python3
if [[ -n "${VIRTUAL_ENV:-}" ]]; then
    # Use the active environment's interpreter, not whichever python3 is first
    # on PATH (a Nix shell puts its own Python ahead of the venv).
    python="$VIRTUAL_ENV/bin/python"
elif [[ -z "${SCAF_E2E_NO_VENV:-}" && -z "${CI:-}" ]]; then
    venv="$root/e2e/.venv"
    stamp="$venv/.scaf-e2e-requirements"
    # A lock beside the venv serializes rebuilds. The suite keeps a shared hold
    # through exec, so another launcher cannot clear the venv while it runs.
    exec 9>>"$root/e2e/.venv.lock"
    lock() { python3 -c 'import fcntl, sys; fcntl.flock(9, getattr(fcntl, sys.argv[1]))' "$1"; }
    lock LOCK_EX
    base="$(python3 -c 'import sys; print(sys.base_prefix)')"
    # The Nix shell puts its Python packages on PYTHONPATH. Clear it so pip
    # installs every requirement into the venv and the pinned versions win.
    unset PYTHONPATH
    expected="$(
        {
            echo "venv-layout 2"
            echo "$base"
            echo "${IN_NIX_SHELL:+nix}"
            cat e2e/requirements.txt
        } | python3 -c 'import hashlib, sys; print(hashlib.sha256(sys.stdin.buffer.read()).hexdigest())'
    )"
    if [[ ! -x "$venv/bin/python" || "$(cat "$stamp" 2>/dev/null)" != "$expected" ]]; then
        echo "E2E: installing e2e/requirements.txt into e2e/.venv" >&2
        rm -f "$stamp"
        python3 -m venv --clear "$venv"
        "$venv/bin/python" -m pip install --quiet --disable-pip-version-check \
            -r e2e/requirements.txt
        if [[ -z "${IN_NIX_SHELL:-}" ]]; then
            # Nix provides a pinned Chromium; elsewhere Playwright downloads one.
            echo "E2E: installing Playwright Chromium" >&2
            "$venv/bin/python" -m playwright install chromium
        fi
        # Record success last so a failed install is retried on the next run.
        echo "$expected" > "$stamp"
    fi
    lock LOCK_SH
    python="$venv/bin/python"
fi

exec "$python" -m e2e.run "$@"
