# Local Tilt E2E verification

Start Docker and run the commands from the root of your generated project.

## With Nix

Enter `nix develop` first, then run:

```bash
python3 -m venv e2e/.venv
source e2e/.venv/bin/activate
python -m pip install -r e2e/requirements.txt
bash e2e/scripts/e2e-run.sh
```

The Nix shell provides the pinned Chromium.

## Without Nix

Install kind, kubectl, Tilt, and the Python version in `.python-version`.

```bash
python3 -m venv e2e/.venv
source e2e/.venv/bin/activate
python -m pip install -r e2e/requirements.txt
if [ "$(uname -s)" = Linux ]; then
    python -m playwright install --with-deps chromium
else
    python -m playwright install chromium
fi
bash e2e/scripts/e2e-run.sh
```

## What the suite runs

The default command starts a fresh kind cluster and runs the project's Tiltfile.
Chromium opens Home, navigates to About, and opens About directly. In Wagtail
projects, the suite also signs in to the CMS, publishes an edit to a run-owned
page, and checks the result in a separate anonymous browser context.

Add `--existing` to use this project's running Tilt stack. Set `E2E_BASE_URL`
to use a remote HTTPS deployment. The runner prints the path to its reports
under `e2e/reports/`. See [Setup and troubleshooting](SETUP.md) for remote
settings, named screenshots, cleanup, and failure reports.
