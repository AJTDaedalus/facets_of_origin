"""python -m dmsuite serve [--host H] [--port P]   run the server with settings from DMSUITE_* / .env
python -m dmsuite check                          run every local gate (see dmsuite/check.py)
python -m dmsuite perf [--rounds N] [--json F]   the Phase 3 performance check (see dmsuite/perf.py)"""
import argparse
import sys


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="dmsuite")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("serve")
    s.add_argument("--host")
    s.add_argument("--port", type=int)
    c = sub.add_parser("check")
    c.add_argument("--no-e2e", action="store_true")
    f = sub.add_parser("perf")
    f.add_argument("--rounds", type=int, default=5)
    f.add_argument("--seed", type=int, default=1)
    f.add_argument("--json")
    args = p.parse_args(argv)
    if args.cmd == "perf":
        from dmsuite.perf import main as perf
        return perf(args.rounds, args.seed, args.json)
    if args.cmd == "serve":
        import uvicorn
        from dmsuite.server.config import Settings
        from dmsuite.server.main import create_app
        settings = Settings()
        if args.host:
            settings.host = args.host
        if args.port:
            settings.port = args.port
        uvicorn.run(create_app(settings), host=settings.host, port=settings.port, log_level="warning",
                    ws_max_size=256 * 1024)
        return 0
    from dmsuite.check import run_checks
    return run_checks(e2e=not args.no_e2e)


if __name__ == "__main__":
    sys.exit(main())
