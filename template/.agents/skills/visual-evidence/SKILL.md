---
name: visual-evidence
description: Use when a change adds or alters a screen users see, such as a page, component, style, or visible text. Captures reference screenshots with the browser E2E suite and commits them for review.
---

# Visual evidence

A reference screenshot shows reviewers what a screen looks like after a change.
GitHub shows a new PNG in the pull request diff, and shows an updated PNG before
and after. The committed screenshot is the lasting evidence. It lives in
`docs/screenshots/`, and later changes update it in place.

Screenshots come only from the browser suite in `e2e/tests/`, through
`capture_screen` in `e2e/evidence.py`. The
[E2E quickstart](../../../docs/e2e/QUICKSTART.md) covers running the suite.

## Steps

1. **Find the scenario.**
   Find the scenario that reaches the changed screen, or add one.
   Done when a scenario in `e2e/tests/` puts the changed UI on screen.
2. **Find the capture point.**
   Search `e2e/tests/` for `capture_screen` calls. `docs/screenshots/` lists the
   names already captured. If the screen has a capture point, keep its name.
   If it has none, add an `expect(...)` that proves the changed UI is on screen,
   such as a heading or an enabled button, then call
   `capture_screen(page, "<name>")` after it.
   Done when each changed screen has exactly one capture point, and it runs
   after proof of the change.
3. **Capture.**
   With Docker running, run `E2E_SCREENSHOTS=<name>,<name> make e2e-test`.
   List only the screens the change adds or alters. This is a full suite run,
   and it saves the PNGs only if every test passes.
   Done when the run passes.
4. **Check the files.**
   Done when the run reports exactly the requested PNGs.
   `git status --short docs/screenshots/` shows which of them changed. A
   capture can match the committed bytes. Git then shows no change, and that
   file needs no commit.
5. **Look at each PNG.**
   Open every captured PNG.
   Done when each one shows the intended change and nothing unexpected, such
   as an error, a half-loaded page, or a missing section.
6. **Commit and describe.**
   Commit the PNGs with the change. In the pull request body, list each added
   or changed screenshot with one line on what it shows.

## Rules

- **Browser suite only.** Capture through `capture_screen`. It waits for
  fonts, turns off animations, hides the caret, and hides the Next.js dev
  overlay and the Django debug toolbar. The suite keeps the Desktop Chrome
  viewport at 1280 × 720, so each new capture lines up with the old one.
- **Proof before capture.** The test proves the change is on screen before it
  calls `capture_screen`.
- **Stable semantic names.** Name the screen and its state in kebab-case, such
  as `about` or `wagtail-published`. An existing screen keeps its name, so the
  new capture replaces the old file. The helper rejects other names.
- **One capture point per name.** When a shared helper reaches a screen for
  several tests, only one test captures it.
- **Screenshots are evidence, not tests.** Still run every other check the
  change needs, such as `make test`.

## Expected differences

Text renders a little differently on each machine. A capture may show small
text changes beside the intended change. Content that a scenario generates for
each run, such as unique names, also changes between captures. A person gives
the final visual sign-off.

## Red flags

| Thought | Instead |
| --- | --- |
| "I'll capture every screen to be safe." | List only the screens the change adds or alters. |
| "The change is too small for a screenshot." | Capture it. Small visible changes are the ones reviewers miss. |
| "I'll take a quick manual screenshot." | Capture through `capture_screen` and `make e2e-test`. |
| "I'll name it `issue-42-after.png`." | Name the screen and state, such as `about`. |
| "The screenshot looks right, so I can skip the other checks." | Run every other check the change needs. |
| "The run failed, but the report has the PNG." | Fix the failure and capture again. Evidence comes only from a passing run. |
| "I'll stop the other Tilt session so mine can run." | Use `--disposable`. Never stop someone else's session. |
| "No scenario reaches this screen, so I'll skip it." | Add the scenario. If real data cannot reach the screen yet, say so in the spec or plan. |
