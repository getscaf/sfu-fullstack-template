"""Report Copier names left inside Jinja delimiters in a rendered tree.

Scans file contents and every output path. An expression runs from `{{` or
`{%` to the matching `}}` or `%}` outside quoted strings and outside open
brackets, so delimiter characters inside a string literal or a nested
container, line breaks, wrapping and filters do not hide it.

Prints one line per hit. Exit status: 0 when the scan completed (hits or not),
2 when it could not read part of the tree. Binary files are skipped on purpose.
"""
import os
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


def hits_in(text):
    return [(off, e) for off, e in exprs(text) if "copier__" in e]


def walk_error(err):
    raise err


def main(root):
    found = []
    for dirpath, dirnames, filenames in os.walk(root, onerror=walk_error):
        dirnames[:] = [d for d in dirnames if d != ".git"]
        for name in dirnames + filenames:
            rel = os.path.relpath(os.path.join(dirpath, name), root)
            if hits_in(rel):
                found.append(f"./{rel}: in path")
        for name in filenames:
            path = os.path.join(dirpath, name)
            if os.path.islink(path):
                continue
            try:
                with open(path, encoding="utf-8") as fh:
                    text = fh.read()
            except UnicodeDecodeError:
                continue  # binary content
            rel = os.path.relpath(path, root)
            for off, expr in hits_in(text):
                line = text.count("\n", 0, off) + 1
                found.append(f"./{rel}:{line}: {' '.join(expr.split())[:160]}")
    if found:
        print("\n".join(found))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "."))
    except OSError as err:
        sys.stderr.write(f"find_copier_exprs: scan incomplete: {err}\n")
        sys.exit(2)
