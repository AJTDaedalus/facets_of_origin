"""`python -m dmsuite print` (TASKS T5.10, DECISIONS P5-D7): the print page saved as a PDF.

    python -m dmsuite print CAMPAIGN_ID (--path P [--path P ...] | --kind npc) [--version gm|players] --out FILE.pdf

It starts the app on a free local port in this process, signs in as the campaign's DM, opens the print
page in headless Chromium through Playwright and saves it as PDF, the way Oraga Night's print build makes
its packets. Without Playwright it says so, and the same page prints from any browser.
"""
from __future__ import annotations

import socket
import threading
import time
from pathlib import Path
from urllib.parse import urlencode


class PrintError(Exception):
    pass


def _bound_socket() -> socket.socket:
    """A socket already bound to a free local port, handed to uvicorn so no one can take the port
    between choosing it and serving on it (review P6)."""
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    return s


def print_pdf(settings, campaign: int, out: Path, paths: list[str] | None = None, kind: str | None = None,
              version: str = "gm", timeout: float = 60) -> Path:
    if (paths is None) == (kind is None):
        raise PrintError("choose entries with --path or --kind")
    if version not in ("gm", "players"):
        raise PrintError("--version is gm or players")
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        raise PrintError("Playwright isn't installed (pip install playwright; playwright install chromium). "
                         "The print page also prints from any browser: open the campaign's codex and press Print.")
    if not (settings.static_dir / "index.html").is_file():
        raise PrintError("the web pages aren't built: cd software/dmsuite/web && npm run build")
    import uvicorn
    from sqlalchemy import select
    from dmsuite.server.auth import make_token
    from dmsuite.server.main import create_app
    from dmsuite.storage.models import Membership, User

    from playwright.sync_api import Error as PlaywrightError
    app = create_app(settings)
    try:
        with app.state.db.session() as s:
            row = s.execute(select(User.id, User.token_epoch).join(Membership, Membership.user_id == User.id)
                            .where(Membership.campaign_id == campaign, Membership.role == "dm")).first()
    except Exception:
        app.state.db.close()
        raise
    if row is None:
        app.state.db.close()
        raise PrintError(f"no campaign {campaign}, or it has no DM")
    sock = _bound_socket()
    port = sock.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, log_level="warning"))
    th = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    th.start()
    try:
        t0 = time.monotonic()
        while not server.started:
            if time.monotonic() - t0 > 20 or not th.is_alive():
                raise PrintError("the local server didn't start")
            time.sleep(0.05)
        token = make_token(app, row.id, row.token_epoch, hours=0.25)
        query = urlencode({"path": paths} if paths is not None else {"kind": kind}, doseq=True) + f"&version={version}"
        url = f"http://127.0.0.1:{port}/#/campaign/{campaign}/print?{query}"
        out = Path(out)
        out.parent.mkdir(parents=True, exist_ok=True)
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            try:
                page = browser.new_context().new_page()
                page.add_init_script(f"localStorage.setItem('dmsuite.token', {token!r})")
                page.goto(url)
                page.wait_for_selector('[data-print-ready="1"]', timeout=timeout * 1000)
                err = page.locator(".print .error")
                if err.count():
                    raise PrintError(err.first.inner_text())
                if page.get_by_test_id("print-entry").count() == 0:                       # review P3
                    raise PrintError("nothing to print: no such entries" +
                                     (", or none shown to players" if version == "players" else ""))
                page.emulate_media(media="print")
                page.pdf(path=str(out), format="A4", print_background=True,
                         margin={"top": "18mm", "bottom": "18mm", "left": "16mm", "right": "16mm"})
            finally:
                browser.close()
        return out
    except PlaywrightError as e:
        raise PrintError(f"the browser failed: {str(e).splitlines()[0]}") from None
    finally:
        server.should_exit = True
        th.join(timeout=10)
        sock.close()
