"""Render a Copier template with Copier 8.1.0 and its _tasks skipped, as Scaf Compose does.

Usage: render_no_tasks.py SRC DST [key=value ...]
"""
import sys

from copier.main import Worker

src, dst, *pairs = sys.argv[1:]
data = dict(p.split("=", 1) for p in pairs)

# Scaf Compose never runs child tasks (Compose spec section 8.2).
Worker._execute_tasks = lambda self, tasks: None

Worker(
    src_path=src,
    dst_path=dst,
    data=data,
    defaults=True,
    vcs_ref="HEAD",
    unsafe=True,
    quiet=True,
).run_copy()
