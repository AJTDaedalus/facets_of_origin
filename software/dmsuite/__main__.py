"""python -m dmsuite serve [--host H] [--port P]   run the server with settings from DMSUITE_* / .env
python -m dmsuite check [--jobs N] [--no-timing]  run every local gate (see dmsuite/check.py)
python -m dmsuite perf [--rounds N] [--json F]   the Phase 3 performance check (see dmsuite/perf.py)
python -m dmsuite backup [--no-packs] [--out DIR] one archive of the database, images and campaign folders
python -m dmsuite restore ARCHIVE [--force] [--packs-to DIR]   restore one (the server must be stopped)
python -m dmsuite print CAMPAIGN (--path P ... | --kind K) [--version gm|players] --out FILE.pdf
python -m dmsuite import BOOK --kind K --pack NAME --campaign FOLDER [--dry-run] [--pages A-B] [--class C]
                 [--audience gm|all] [--replace] [--class-lists FILE]
                                                 a book into a private pack (see dmsuite/importer/run.py)"""
import argparse
import sys


def main(argv=None) -> int:
    for out in (sys.stdout, sys.stderr):         # a Windows console or pipe may not be UTF-8
        if hasattr(out, "reconfigure"):
            out.reconfigure(encoding="utf-8", errors="replace")
    p = argparse.ArgumentParser(prog="dmsuite")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("serve")
    s.add_argument("--host")
    s.add_argument("--port", type=int)
    c = sub.add_parser("check")
    c.add_argument("--no-e2e", action="store_true")
    c.add_argument("--no-timing", action="store_true", help="leave out the tests with time limits")
    c.add_argument("--jobs", type=int, default=1, help="test files to run at once")
    f = sub.add_parser("perf")
    f.add_argument("--rounds", type=int, default=5)
    f.add_argument("--seed", type=int, default=1)
    f.add_argument("--json")
    b = sub.add_parser("backup")
    b.add_argument("--no-packs", action="store_true")
    b.add_argument("--out")
    r = sub.add_parser("restore")
    r.add_argument("archive")
    r.add_argument("--force", action="store_true")
    r.add_argument("--packs-to")
    pr = sub.add_parser("print")
    pr.add_argument("campaign", type=int)
    pr.add_argument("--path", action="append", help="an entry's path; repeat for more")
    pr.add_argument("--kind")
    pr.add_argument("--version", default="gm")
    pr.add_argument("--out", required=True)
    im = sub.add_parser("import")
    im.add_argument("book")
    im.add_argument("--kind", required=True)
    im.add_argument("--pack", required=True)
    im.add_argument("--campaign", required=True)
    im.add_argument("--audience")
    im.add_argument("--pages")
    im.add_argument("--class", dest="cls")
    im.add_argument("--dry-run", action="store_true")
    im.add_argument("--replace", action="store_true")
    im.add_argument("--class-lists", dest="class_lists")
    args = p.parse_args(argv)
    if args.cmd == "import":
        from dmsuite.importer.run import main as import_main
        return import_main(args)
    if args.cmd == "print":
        from pathlib import Path
        from dmsuite.printing import PrintError, print_pdf
        from dmsuite.server.config import Settings
        try:
            print(print_pdf(Settings(), args.campaign, Path(args.out), paths=args.path, kind=args.kind,
                            version=args.version))
        except PrintError as e:
            print(f"dmsuite: {e}", file=sys.stderr)
            return 1
        return 0
    if args.cmd in ("backup", "restore"):
        from pathlib import Path
        from dmsuite import backup as B
        from dmsuite.server.config import Settings
        settings = Settings()
        try:
            if args.cmd == "backup":
                notes: list[str] = []
                print(B.backup(settings, Path(args.out) if args.out else None, packs=not args.no_packs, notes=notes))
                for line in notes:
                    print(line)
            else:
                for line in B.restore(Path(args.archive), settings.data_dir, force=args.force,
                                      packs_to=Path(args.packs_to) if args.packs_to else None):
                    print(line)
        except B.BackupError as e:
            print(f"dmsuite: {e}", file=sys.stderr)
            return 1
        return 0
    if args.cmd == "perf":
        from dmsuite.perf import main as perf
        return perf(args.rounds, args.seed, args.json)
    if args.cmd == "serve":
        import uvicorn
        from dmsuite.server.config import Settings
        from dmsuite.server.main import create_app, tune_gc
        settings = Settings()
        if args.host:
            settings.host = args.host
        if args.port:
            settings.port = args.port
        app = create_app(settings)
        tune_gc()
        uvicorn.run(app, host=settings.host, port=settings.port, log_level="warning",
                    ws_max_size=256 * 1024)
        return 0
    from dmsuite.check import run_checks
    return run_checks(e2e=not args.no_e2e, jobs=args.jobs, timing=not args.no_timing)


if __name__ == "__main__":
    sys.exit(main())
