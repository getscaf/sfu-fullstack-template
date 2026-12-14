# Browser E2E quickstart

Start Docker, then run this command from the root of your generated project:

```bash
make e2e-test
```

The command prepares everything it needs:

- With Nix installed, it enters `nix develop`, which provides the pinned
  Chromium. Without Nix, install kind, kubectl, Tilt, and the Python version in
  `.python-version` first.
- It creates `e2e/.venv` and installs `e2e/requirements.txt`. It reinstalls only
  when that file or the base Python changes. Outside Nix, it also downloads
  Playwright's Chromium.
- If this project's Tilt is running, it tests that stack and leaves it running.
  Otherwise it starts a disposable kind cluster and deletes it afterwards.

The first run can take several minutes while Nix, pip, kind, and Tilt download
and build. Each step is printed.

## Options

`make e2e-test` takes no options. To choose the target or pass options to
pytest, call the launcher directly. Arguments after `--` go to pytest:

```bash
bash e2e/scripts/e2e-run.sh --existing             # require this project's running Tilt
bash e2e/scripts/e2e-run.sh --disposable           # always use a fresh kind cluster
bash e2e/scripts/e2e-run.sh -- -k navigation       # run matching scenarios only
bash e2e/scripts/e2e-run.sh -- tests/test_frontend.py --headed
```

pytest runs from `e2e/`, so test paths are relative to that directory, like the
node IDs pytest prints. The runner sets `--output`, `--basetemp`,
`--json-report-file`, `--screenshot`, and `--tracing` itself and rejects them.
It also rejects `--json-report-summary`, which drops the per-test results the
runner reads.
It also rejects pytest argument files (`@file`); pass the options directly.

Set `E2E_BASE_URL` to test a remote HTTPS deployment. See
[Setup and troubleshooting](SETUP.md) for remote settings.

## What the suite runs

Chromium opens Home, navigates to About, and opens About directly. In Wagtail
projects, the suite also signs in to the CMS, publishes an edit to a run-owned
page, and checks the result in a separate anonymous browser context.

## When a test fails

The runner prints the path of each failed test's `error-context.md`. Read that
file first. It has the failure, the failing step, and the visible page text. The
screenshot and trace are under `playwright/` in the same report directory.
See [Reports](SETUP.md#reports).
