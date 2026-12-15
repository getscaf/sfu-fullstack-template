"""Rewrite file paths in a git patch read from stdin, leaving hunk content untouched.

Usage: rewrite_patch_paths.py OLD_PREFIX=NEW_PREFIX [...] < patch > patch

Prefixes are repo-relative, for example template/frontend/=template/.
Only per-file header lines are rewritten: the lines from `diff --git` up to
the first `@@` hunk header (`---`, `+++`, rename and copy lines).
Exits 3 on a `diff --git` header whose paths it cannot parse, so a caller
never applies a patch to the wrong file.
"""
import re
import sys

maps = [arg.split("=", 1) for arg in sys.argv[1:]]


def rewrite(path: str) -> str:
    for old, new in maps:
        if path.startswith(old):
            return new + path[len(old):]
    return path


def quote(path: str) -> str:
    """Quote a path the way git does when it has special characters."""
    if re.search(r'["\\\t\n]|[^\x20-\x7e]', path):
        esc = path.replace("\\", "\\\\").replace('"', '\\"').replace("\t", "\\t").replace("\n", "\\n")
        return f'"{esc}"'
    return path


def unquote(token: str) -> str:
    return bytes(token[1:-1], "utf-8").decode("unicode_escape").encode("latin-1").decode("utf-8")


def git_header_paths(rest: str):
    """Return (a_path, b_path) from the text after `diff --git `, or None."""
    quoted = re.fullmatch(r'("(?:[^"\\]|\\.)*"|a/\S+) ("(?:[^"\\]|\\.)*"|b/\S+)', rest)
    if quoted and (rest.startswith('"') or '"' in rest):
        a, b = quoted[1], quoted[2]
        a = unquote(a) if a.startswith('"') else a
        b = unquote(b) if b.startswith('"') else b
        if a.startswith("a/") and b.startswith("b/"):
            return a[2:], b[2:]
        return None
    # Unquoted: paths may contain spaces. Without a rename, both sides are the
    # same path, so the line is exactly "a/P b/P".
    if rest.startswith("a/") and (len(rest) - 5) % 2 == 0:
        n = (len(rest) - 5) // 2
        a, sep, b = rest[2:2 + n], rest[2 + n:5 + n], rest[5 + n:]
        if sep == " b/" and a == b:
            return a, b
    simple = re.fullmatch(r"a/(\S+) b/(\S+)", rest)
    if simple:
        return simple[1], simple[2]
    return None


HEADER = re.compile(r"^(--- a/|\+\+\+ b/|rename from |rename to |copy from |copy to )(.*)$")
in_header = False
for lineno, line in enumerate(sys.stdin, 1):
    body = line.rstrip("\n")
    if body.startswith("diff --git "):
        in_header = True
        paths = git_header_paths(body[len("diff --git "):])
        if paths is None:
            sys.stderr.write(f"rewrite_patch_paths: cannot parse header at line {lineno}: {body}\n")
            sys.exit(3)
        a, b = (rewrite(p) for p in paths)
        line = f"diff --git {quote('a/' + a)} {quote('b/' + b)}\n"
    elif body.startswith("@@"):
        in_header = False
    elif in_header and (m := HEADER.match(body)):
        line = f"{m[1]}{rewrite(m[2])}\n"
    sys.stdout.write(line)
