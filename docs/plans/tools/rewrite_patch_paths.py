"""Rewrite file paths in a git patch read from stdin, leaving hunk content untouched.

Usage: rewrite_patch_paths.py OLD_PREFIX=NEW_PREFIX [...] < patch > patch

Prefixes are repo-relative, for example template/frontend/=template/.
Only per-file header lines are rewritten: the lines from `diff --git` up to
the first `@@` hunk header (`---`, `+++`, rename and copy lines).
"""
import re
import sys

maps = [arg.split("=", 1) for arg in sys.argv[1:]]


def rewrite(path: str) -> str:
    for old, new in maps:
        if path.startswith(old):
            return new + path[len(old):]
    return path


HEADER = re.compile(r"^(--- a/|\+\+\+ b/|rename from |rename to |copy from |copy to )(.*)$")
in_header = False
for line in sys.stdin:
    body = line.rstrip("\n")
    if body.startswith("diff --git "):
        in_header = True
        m = re.fullmatch(r"diff --git a/(\S+) b/(\S+)", body)
        if m:
            line = f"diff --git a/{rewrite(m[1])} b/{rewrite(m[2])}\n"
    elif body.startswith("@@"):
        in_header = False
    elif in_header and (m := HEADER.match(body)):
        line = f"{m[1]}{rewrite(m[2])}\n"
    sys.stdout.write(line)
