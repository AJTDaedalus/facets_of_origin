"""The child process for a map render (T5.1, review M4, M9):

    python -m dmsuite.table.render_child MEMORY_MB RECIPE --out DIR [--draft]

It sets its own limits before importing mapgen: a memory limit (MEMORY_MB, 0 for none), and an end when the
server ends first. Setting them here rather than in a `preexec_fn` keeps the fork in a threaded server free of
Python code. `dmsuite/osdep.py` has the Linux and Windows ways to do both.
"""
import sys

from dmsuite.osdep import limit_self as limits


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    limits(int(argv.pop(0)))
    from mapgen.__main__ import main as mapgen
    return mapgen(["render", *argv])


if __name__ == "__main__":
    sys.exit(main())
