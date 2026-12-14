# End-to-end tests

Run the browser suite with `make e2e-test` from the project root, with Docker
running. It prepares its own Nix shell and Python environment. If this
checkout's Tilt is running, it tests that stack; otherwise it starts and deletes
a disposable kind cluster. Never stop another checkout's Tilt to make room; use
`bash e2e/scripts/e2e-run.sh --disposable` instead. To run some scenarios
while you work, pass pytest options after `--`, for example
`bash e2e/scripts/e2e-run.sh -- -k navigation`. Before you finish, run the whole
suite once without a filter. The [E2E quickstart](docs/e2e/QUICKSTART.md)
covers the options and remote runs.

When a run fails, read the `error-context.md` files the runner prints and the
failure screenshot. Do not run `playwright show-trace`; it opens a window and
does not exit.

## Specs and plans

A spec or plan for a change that users can see must have an "End-to-end tests"
section. This covers pages, components, styles, and any visible text, however
small the change looks.

- Name each browser scenario to add or update, and say what it checks.
- Name the screenshot to capture for each new or changed screen.
- If real data cannot reach a screen yet, say so and name the scenario to add
  once it can. The section is still required.

The plan must have a task that writes the scenarios, captures the screenshots,
and runs `make e2e-test`. That task is done only when the suite passes.

When a change alters what users see, follow the
[visual-evidence skill](.agents/skills/visual-evidence/SKILL.md).
[Writing scenarios](docs/e2e/SETUP.md#writing-scenarios) lists the fixtures and
the rules for test data.
