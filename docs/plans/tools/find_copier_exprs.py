"""Report Copier names left inside Jinja delimiters in a rendered tree.

Scans file contents and every output path. An expression runs from `{{` or
`{%` to the matching `}}` or `%}` outside quoted strings and outside open
brackets, so delimiter characters inside a string literal or a nested
container, line breaks, wrapping and filters do not hide it.

With `--placeholders`, reports task placeholders (`__NAME__`) instead, one
token at a time, so an allowed token next to a real one cannot hide it;
`node_modules` is skipped in this mode.

Prints one line per hit. Exit status: 0 when the scan completed (hits or not),
2 when it could not read part of the tree. Binary files (any NUL byte) are skipped on purpose.
"""
import os
import re
import sys

CLOSE = {"{{": "}}", "{%": "%}"}


def exprs(text):
    """Yield (offset, expression text) for each `{{ }}` / `{% %}` expression."""
    i, n = 0, len(text)
    while True:
        starts = [p for p in (text.find("{{", i), text.find("{%", i)) if p >= 0]
        if not starts:
            return
        start = min(starts)
        close = CLOSE[text[start:start + 2]]
        j, quote, depth = start + 2, None, 0
        while j < n:
            c = text[j]
            if quote:
                if c == "\\":
                    j += 1
                elif c == quote:
                    quote = None
            elif c in "'\"":
                quote = c
            elif depth == 0 and text.startswith(close, j):
                break
            elif c in "([{":
                depth += 1
            elif c in ")]}":
                depth = max(depth - 1, 0)
            j += 1
        yield start, text[start:j + 2]
        i = j + 2 if j < n else start + 2


PLACEHOLDER = re.compile(r"__[A-Z][A-Z0-9_]{2,}?__")
ALLOWED = {"__APOLLO_STATE__"}


def hits_in(text):
    return [(off, e) for off, e in exprs(text) if "copier__" in e]


def placeholders_in(text):
    return [(m.start(), m.group()) for m in PLACEHOLDER.finditer(text)
            if m.group() not in ALLOWED]


def walk_error(err):
    raise err


def main(root, find=hits_in, skip=(".git",)):
    found = []
    for dirpath, dirnames, filenames in os.walk(root, onerror=walk_error):
        dirnames[:] = [d for d in dirnames if d not in skip]
        for name in dirnames + filenames:
            rel = os.path.relpath(os.path.join(dirpath, name), root)
            for _, hit in find(name):
                found.append(f"./{rel}: in path: {hit}")
        for name in filenames:
            path = os.path.join(dirpath, name)
            if os.path.islink(path):
                continue
            with open(path, "rb") as fh:
                data = fh.read()
            if b"\0" in data:
                continue  # binary content
            # Text that is not valid UTF-8 (Latin-1, for example) is still
            # scanned; the tokens and delimiters are ASCII.
            text = data.decode("utf-8", errors="surrogateescape")
            rel = os.path.relpath(path, root)
            for off, expr in find(text):
                line = text.count("\n", 0, off) + 1
                found.append(f"./{rel}:{line}: {' '.join(expr.split())[:160]}")
    if found:
        print("\n".join(found))
    return 0


if __name__ == "__main__":
    try:
        args = sys.argv[1:]
        if args[:1] == ["--placeholders"]:
            sys.exit(main(args[1] if len(args) > 1 else ".", placeholders_in,
                          (".git", "node_modules")))
        sys.exit(main(args[0] if args else "."))
    except OSError as err:
        sys.stderr.write(f"find_copier_exprs: scan incomplete: {err}\n")
        sys.exit(2)
