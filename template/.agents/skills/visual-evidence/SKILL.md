---
name: visual-evidence
description: Capture and verify screenshots for user-visible changes with the project's browser E2E suite.
---

# Visual evidence

1. Find the matching scenario under `e2e/tests/`. Add a visible assertion for
   the changed behavior and call `capture_screen(page, "kebab-case-name")`
   after that assertion.
2. Run the complete suite with the named captures. For example,
   `E2E_SCREENSHOTS=home,about bash e2e/scripts/e2e-run.sh --existing`.
   Omit `--existing` to start a disposable kind cluster. See
   [the E2E quickstart](../../../docs/e2e/QUICKSTART.md).
3. Open each promoted PNG under `docs/screenshots/`. Check that it shows the
   intended state and matches the assertion.
4. Commit the selected PNGs with the change. List each screenshot and the
   scenario it proves in the PR body.
