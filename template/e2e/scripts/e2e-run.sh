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

# Runs share a lock beside the managed venv. A running suite keeps a shared
# hold through exec, so a rebuild, which needs an exclusive hold, waits for it.
lock() {
    python3 - "$1" <<'PY'
import fcntl, sys
operation = getattr(fcntl, sys.argv[1])
try:
    fcntl.flock(9, operation | fcntl.LOCK_NB)
except BlockingIOError:
    print("E2E: waiting for another E2E run that uses e2e/.venv", file=sys.stderr)
    fcntl.flock(9, operation)
PY
}

python=python3
venv="$root/e2e/.venv"
if [[ -n "${VIRTUAL_ENV:-}" ]]; then
    # Use the active environment's interpreter, not whichever python3 is first
    # on PATH (a Nix shell puts its own Python ahead of the venv).
    python="$VIRTUAL_ENV/bin/python"
    if [[ ! -L "$venv" && "$(cd "$VIRTUAL_ENV" 2>/dev/null && pwd -P)" \
        == "$(cd "$root/e2e" && pwd -P)/.venv" ]]; then
        # The activated venv is the managed one: keep a rebuild from clearing it.
        exec 9>>"$root/e2e/.venv.lock"
        lock LOCK_SH
    fi
elif [[ -z "${SCAF_E2E_NO_VENV:-}" && -z "${CI:-}" ]]; then
    stamp="$venv/.scaf-e2e-requirements"
    owner="$venv/.scaf-e2e-venv"
    # The launcher marks the venv it creates before building it, and keeps the
    # marker when it clears the venv, so an interrupted build can be retried.
    # Only a marked or empty directory is ever cleared.
    owned() {
        [[ -e "$owner" || -e "$stamp" ]] && return 0
        # Read the entries directly: odd names can make `ls` output look empty.
        # Any error, such as an unreadable directory, counts as not empty.
        python3 -c 'import os, sys; sys.exit(any(os.scandir(sys.argv[1])))' "$venv" 2>/dev/null
    }
    exec 9>>"$root/e2e/.venv.lock"
    # The prefix alone can stay the same across a Python upgrade, so the
    # version and ABI tag are part of the stamp too.
    base="$(python3 -c 'import sys; print(sys.base_prefix, sys.version, sys.implementation.cache_tag)')"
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
    ready() {
        [[ ! -L "$venv" && -x "$venv/bin/python" && "$(cat "$stamp" 2>/dev/null)" == "$expected" ]]
    }
    # Check under a shared hold, so warm runs start side by side. Rebuild only
    # under an exclusive hold, then check again under a new shared hold.
    lock LOCK_SH
    while ! ready; do
        lock LOCK_UN
        lock LOCK_EX
        if ! ready; then
            # Never clear a directory this launcher did not create: venv
            # --clear would empty a symlink's target or someone else's files.
            if [[ -L "$venv" ]] || { [[ -e "$venv" ]] && ! owned; }; then
                echo "E2E: e2e/.venv is a symlink or was not created by this launcher," \
                    "so it will not be cleared. Move it aside, or activate it and" \
                    "rerun with SCAF_E2E_NO_VENV=1." >&2
                exit 1
            fi
            echo "E2E: installing e2e/requirements.txt into e2e/.venv" >&2
            rm -f "$stamp"
            mkdir -p "$venv"
            touch "$owner"
            # Clear everything but the marker; venv --clear would remove it too.
            python3 - "$venv" "$owner" <<'PY'
import os, shutil, sys
venv, owner = sys.argv[1:]
for entry in os.scandir(venv):
    if entry.path == owner:
        continue
    if entry.is_dir(follow_symlinks=False):
        shutil.rmtree(entry.path)
    else:
        os.unlink(entry.path)
PY
            python3 -m venv "$venv"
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
        lock LOCK_UN
        lock LOCK_SH
    done
    python="$venv/bin/python"
fi

exec "$python" -m e2e.run "$@"
