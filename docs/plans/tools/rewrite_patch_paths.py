"""Rewrite file paths in a git patch read from stdin, leaving hunk content untouched.

Usage: rewrite_patch_paths.py OLD_PREFIX=NEW_PREFIX [...] < patch > patch

Prefixes are repo-relative, for example template/frontend/=template/.
Only per-file header lines are rewritten: the lines from `diff --git` up to
the first `@@` hunk header (`---`, `+++`, rename and copy lines). Every one of
them goes through the same decode, remap and encode steps, using git's path
quoting (C-style escapes, octal bytes). Exits 3 on a header it cannot parse,
so a caller never applies a patch to the wrong file.
"""
import io
import re
import sys

# Keep every byte of the patch: hunks may hold non-UTF-8 text (surrogateescape
# round-trips it), CRLF endings and bare CRs. newline="\n" splits lines only on
# LF, as git frames them, and turns off newline translation both ways.
sys.stdin = io.TextIOWrapper(sys.stdin.buffer, encoding="utf-8",
                             errors="surrogateescape", newline="\n")
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8",
                              errors="surrogateescape", newline="\n")

maps = [arg.split("=", 1) for arg in sys.argv[1:]]
ESCAPES = {"a": 7, "b": 8, "t": 9, "n": 10, "v": 11, "f": 12, "r": 13, '"': 34, "\\": 92}


class Unparsed(Exception):
    pass


def rewrite(path: str) -> str:
    for old, new in maps:
        if path.startswith(old):
            return new + path[len(old):]
    return path


def decode(token: str) -> str:
    """Decode one git path token, quoted or not."""
    if not token.startswith('"'):
        return token
    if len(token) < 2 or not token.endswith('"'):
        raise Unparsed(token)
    out, body, i = bytearray(), token[1:-1], 0
    while i < len(body):
        c = body[i]
        if c != "\\":
            out += c.encode("utf-8")
            i += 1
        elif re.match(r"[0-7]{3}", body[i + 1:i + 4]):
            out.append(int(body[i + 1:i + 4], 8))
            i += 4
        elif body[i + 1:i + 2] in ESCAPES:
            out.append(ESCAPES[body[i + 1]])
            i += 2
        else:
            raise Unparsed(token)
    return out.decode("utf-8")


def encode(path: str) -> str:
    """Encode a path the way git does: quote when it has special bytes."""
    raw = path.encode("utf-8")
    if not any(b < 0x20 or b >= 0x7F or b in (34, 92) for b in raw):
        return path
    rev = {v: k for k, v in ESCAPES.items()}
    out = "".join(
        "\\" + rev[b] if b in rev else chr(b) if 0x20 <= b < 0x7F else f"\\{b:03o}"
        for b in raw
    )
    return f'"{out}"'


QUOTED = r'"(?:[^"\\]|\\.)*"'


def remap(token: str, prefix: str) -> str:
    """Decode a path token that starts with prefix (a/, b/ or ''), remap, re-encode."""
    path = decode(token)
    if not path.startswith(prefix):
        raise Unparsed(token)
    return encode(prefix + rewrite(path[len(prefix):]))


def diff_git(rest: str) -> str:
    m = re.fullmatch(rf"({QUOTED}|a/\S+) ({QUOTED}|b/\S+)", rest)
    if m:
        return f"{remap(m[1], 'a/')} {remap(m[2], 'b/')}"
    # Unquoted paths with spaces: without a rename both sides are the same
    # path, so the text is exactly "a/P b/P".
    if rest.startswith("a/") and (len(rest) - 5) % 2 == 0:
        n = (len(rest) - 5) // 2
        a, sep, b = rest[2:2 + n], rest[2 + n:5 + n], rest[5 + n:]
        if sep == " b/" and a == b:
            return f"{remap('a/' + a, 'a/')} {remap('b/' + b, 'b/')}"
    raise Unparsed(rest)


def marker(rest: str, prefix: str) -> str:
    """Path after `--- ` or `+++ `; git may end a name with spaces in a tab."""
    tail = ""
    if rest.endswith("\t"):
        rest, tail = rest[:-1], "\t"
    if rest == "/dev/null":
        return rest + tail
    return remap(rest, prefix) + tail


def fail(lineno: int, body: str) -> None:
    sys.stderr.write(f"rewrite_patch_paths: cannot parse header at line {lineno}: {body}\n")
    sys.exit(3)


# An unquoted `diff --git` line for a rename or copy between paths with spaces
# cannot be split. Hold it until the unambiguous `rename/copy from/to` lines
# arrive, then rebuild it from them.
in_header = False
pending = None  # (lineno, body, buffered output lines, {"from": path, "to": path})
REN = re.compile(r"(rename from |rename to |copy from |copy to )(.*)$")


def flush_pending() -> None:
    global pending
    lineno, body, buf, ends = pending
    if "from" not in ends or "to" not in ends:
        fail(lineno, body)
    sys.stdout.write(f"diff --git {encode('a/' + ends['from'])} {encode('b/' + ends['to'])}\n")
    sys.stdout.writelines(buf)
    pending = None


for lineno, line in enumerate(sys.stdin, 1):
    body = line.rstrip("\n")
    try:
        if pending and (body.startswith("diff --git ") or body.startswith("@@")):
            flush_pending()
        if body.startswith("diff --git "):
            in_header = True
            try:
                line = f"diff --git {diff_git(body[len('diff --git '):])}\n"
            except Unparsed:
                pending = (lineno, body, [], {})
                continue
        elif body.startswith("@@"):
            in_header = False
        elif in_header and body.startswith("--- "):
            line = f"--- {marker(body[4:], 'a/')}\n"
        elif in_header and body.startswith("+++ "):
            line = f"+++ {marker(body[4:], 'b/')}\n"
        elif in_header and (m := REN.match(body)):
            path = decode(m[2])
            new = rewrite(path)
            line = f"{m[1]}{encode(new)}\n"
            if pending:
                pending[3]["from" if "from" in m[1] else "to"] = new
    except Unparsed:
        fail(lineno, body)
    if pending:
        pending[2].append(line)
    else:
        sys.stdout.write(line)
if pending:
    flush_pending()
