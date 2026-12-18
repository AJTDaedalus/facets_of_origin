"""python -m dmsuite serve [--host H] [--port P]   run the server with settings from DMSUITE_* / .env
python -m dmsuite check                          run every local gate (see dmsuite/check.py)
python -m dmsuite perf [--rounds N] [--json F]   the Phase 3 performance check (see dmsuite/perf.py)
python -m dmsuite print CAMPAIGN (--paths A,B | --kind K) [--version gm|players] --out FILE.pdf"""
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
    pr = sub.add_parser("print")
    pr.add_argument("campaign", type=int)
    pr.add_argument("--paths")
    pr.add_argument("--kind")
    pr.add_argument("--version", default="gm")
    pr.add_argument("--out", required=True)
    args = p.parse_args(argv)
    if args.cmd == "print":
        from pathlib import Path
        from dmsuite.printing import PrintError, print_pdf
        from dmsuite.server.config import Settings
        try:
            print(print_pdf(Settings(), args.campaign, Path(args.out),
                            paths=args.paths.split(",") if args.paths else None, kind=args.kind, version=args.version))
        except PrintError as e:
            print(f"dmsuite: {e}", file=sys.stderr)
            return 1
        return 0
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
