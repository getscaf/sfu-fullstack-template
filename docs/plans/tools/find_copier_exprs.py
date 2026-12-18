"""Report Copier names left inside Jinja delimiters in a rendered tree.

Scans file contents and every output path. An expression runs from `{{` or
`{%` to the matching `}}` or `%}` outside quoted strings, so delimiter
characters inside a string literal, line breaks, wrapping and filters do not
hide it. Prints one line per hit; exit status 1 when there are hits.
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
        j, quote = start + 2, None
        while j < n:
            c = text[j]
            if quote:
                if c == "\\":
                    j += 1
                elif c == quote:
                    quote = None
            elif c in "'\"":
                quote = c
            elif text.startswith(close, j):
                break
            j += 1
        yield start, text[start:j + 2]
        i = j + 2 if j < n else start + 2


def hits_in(text):
    return [(off, e) for off, e in exprs(text) if "copier__" in e]


def main(root):
    found = []
    for dirpath, dirnames, filenames in os.walk(root):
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
            except (UnicodeDecodeError, OSError):
                continue
            rel = os.path.relpath(path, root)
            for off, expr in hits_in(text):
                line = text.count("\n", 0, off) + 1
                found.append(f"./{rel}:{line}: {' '.join(expr.split())[:160]}")
    print("\n".join(found))
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "."))
