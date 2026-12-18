"""The child process for a map render (T5.1, review M4, M9):

    python -m dmsuite.table.render_child MEMORY_MB RECIPE --out DIR [--draft]

It sets its own limits before importing mapgen: an address-space limit (MEMORY_MB, 0 for none) and, on
Linux, a signal to die with the server if the server dies first. Setting them here rather than in a
`preexec_fn` keeps the fork in a threaded server free of Python code.
"""
import os
import signal
import sys


def limits(mb: int) -> None:
    if os.name != "posix":
        return
    import resource
    if mb > 0:
        resource.setrlimit(resource.RLIMIT_AS, (mb * 1024 * 1024, mb * 1024 * 1024))
    try:
        import ctypes
        libc = ctypes.CDLL("libc.so.6", use_errno=True)
        libc.prctl(1, signal.SIGKILL)                    # PR_SET_PDEATHSIG
        if os.getppid() == 1:                            # the server is already gone
            sys.exit(1)
    except (OSError, AttributeError):
        pass


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    limits(int(argv.pop(0)))
    from mapgen.__main__ import main as mapgen
    return mapgen(["render", *argv])


if __name__ == "__main__":
    sys.exit(main())
