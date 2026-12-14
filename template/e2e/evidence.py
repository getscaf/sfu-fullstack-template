"""Capture requested screenshots and promote them after a successful run."""

import fcntl
import json
import os
import re
import shutil
import sys
import tempfile
from functools import lru_cache
from pathlib import Path

from .targets import PreflightError


def validate_name(name):
    if len(name) > 80 or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", name):
        raise PreflightError("Screenshot names must be short, lowercase kebab-case.")


def parse_allowlist(value):
    if not value.strip():
        return ()
    names = tuple(part.strip() for part in value.split(","))
    for name in names:
        validate_name(name)
    if len(set(names)) != len(names):
        raise PreflightError(
            "List each requested screenshot only once in E2E_SCREENSHOTS."
        )
    return names


@lru_cache(maxsize=1)
def requested_captures():
    return frozenset(os.environ.get("SCAF_E2E_CAPTURE_NAMES", "").split(",")) - {""}


def capture_screen(page, name):
    validate_name(name)
    if name not in requested_captures():
        return
    directory = Path(os.environ["SCAF_E2E_REPORT_DIR"]) / "screenshots"
    directory.mkdir(exist_ok=True)
    path = directory / f"{name}.png"
    if path.exists():
        duplicate_capture(directory, name)
    page.wait_for_function("document.fonts.status === 'loaded'", timeout=10_000)
    image = page.screenshot(
        animations="disabled",
        caret="hide",
        scale="css",
        timeout=10_000,
        style="nextjs-portal, #djDebug { display: none !important; }",
    )
    # Only a complete image may appear under its name, because promotion treats
    # any file there as captured. Write it aside, then link it in place; the
    # link fails if the name exists, so one capture never replaces another.
    descriptor, partial = tempfile.mkstemp(
        prefix=f".{name}-", suffix=".partial", dir=directory
    )
    try:
        with os.fdopen(descriptor, "wb") as output:
            output.write(image)
        try:
            os.link(partial, path)
        except FileExistsError:
            duplicate_capture(directory, name)
    finally:
        os.unlink(partial)


def duplicate_capture(directory, name):
    """Record a second capture of name, then fail the scenario.

    pytest can swallow the error, for example in an expected-failure test, so
    the marker lets promotion refuse a run that captured a name twice.
    """
    (directory / f".{name}.duplicate").touch()
    raise FileExistsError(f"Screenshot {name} was already captured in this run.")


def reject_linked_folders(destination, root):
    """Stop if a folder between root and destination is a symbolic link.

    Writing through a link could replace files outside the project, where
    Git would not show the change.
    """
    relative = destination.relative_to(root)
    for depth in range(1, len(relative.parts) + 1):
        folder = root.joinpath(*relative.parts[:depth])
        if folder.is_symlink():
            raise PreflightError(
                f"{folder} is a symbolic link. Replace it with a folder to save screenshots."
            )


def promote(report, requested, destination, root):
    """Replace the requested screenshots in destination, inside project root."""
    if not requested:
        return
    names = [f"{name}.png" for name in requested]
    source = report / "screenshots"
    duplicates = sorted(
        marker.name[1 : -len(".duplicate")] for marker in source.glob(".*.duplicate")
    )
    if duplicates:
        raise PreflightError(
            f"Screenshots were captured more than once: {', '.join(duplicates)}. "
            "Give each capture its own name."
        )
    missing = [name for name in names if not (source / name).is_file()]
    if missing:
        raise PreflightError(
            f"Requested screenshots were not captured: {', '.join(missing)}."
        )
    reject_linked_folders(destination, root)
    destination.mkdir(parents=True, exist_ok=True)
    lock_path = report.parent / "screenshot-promotion.lock"
    with lock_path.open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        reject_linked_folders(destination, root)
        if any(destination.glob(".scaf-e2e-*")):
            raise PreflightError(
                "Follow the screenshot recovery instructions in docs/e2e/SETUP.md first."
            )
        staged_promotion(source, destination, names)
    print("Saved screenshots:", flush=True)
    for name in names:
        print(f"  {destination / name}", flush=True)


def staged_promotion(source, destination, names):
    stage = Path(tempfile.mkdtemp(prefix=".scaf-e2e-", dir=destination))
    pending, backup = stage / "new", stage / "backup"
    changed = []
    discarded = stage.with_name(
        ".scaf-e2e-discard-" + stage.name.removeprefix(".scaf-e2e-")
    )
    try:
        pending.mkdir()
        backup.mkdir()
        for name in names:
            shutil.copyfile(source / name, pending / name)
            prior = destination / name
            if prior.is_symlink() or (prior.exists() and not prior.is_file()):
                raise PreflightError(
                    "Replace non-file screenshot destinations before capturing."
                )
            if prior.is_file():
                shutil.copy2(prior, backup / name)
        manifest = pending / "manifest.json"
        manifest.write_text(json.dumps(names), encoding="utf-8")
        os.replace(manifest, stage / manifest.name)
        for name in names:
            # Record intent before replacement so a handled signal cannot hide a change.
            changed.append(name)
            os.replace(pending / name, destination / name)
        # The commit: once renamed, the stage holds nothing needed for recovery.
        # A failed rename is rolled back like a failed replacement.
        os.replace(stage, discarded)
    except BaseException:
        if discarded.exists() and not stage.exists():
            # The commit rename finished, so the new screenshots stand. Rolling
            # back now would find no backups and delete them.
            discard(discarded)
            raise
        # Any failure, including a refused destination, undoes what was replaced.
        try:
            for name in reversed(changed):
                prior = backup / name
                if prior.is_file():
                    shutil.copy2(prior, pending / name)
                    os.replace(pending / name, destination / name)
                else:
                    (destination / name).unlink(missing_ok=True)
        except (OSError, KeyboardInterrupt):
            raise PreflightError(
                f"Recover the previous screenshots using {stage}."
            ) from None
        # The previous screenshots are back. Delete the stage only once it has
        # its discard name; under its own name it stays a complete recovery copy.
        try:
            os.replace(stage, discarded)
        except OSError:
            print(
                f"Warning: the previous screenshots were restored, but {stage} could "
                "not be renamed. Follow the screenshot recovery instructions in "
                "docs/e2e/SETUP.md for it.",
                file=sys.stderr,
                flush=True,
            )
            raise
        discard(discarded)
        raise
    discard(discarded)


def discard(stage):
    """Delete a discarded stage; a leftover one is safe to delete by hand."""
    try:
        shutil.rmtree(stage)
    except OSError as error:
        print(
            f"Warning: could not delete {stage} ({error.strerror or error}). "
            "The screenshots are in place; delete that folder before the next run.",
            file=sys.stderr,
            flush=True,
        )
