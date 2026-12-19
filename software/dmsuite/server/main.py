"""FastAPI application factory for the DM suite."""
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from dmsuite.server.config import Settings
from dmsuite.storage.db import Database


def tune_gc() -> None:
    """For a process that serves one app for its whole life (`serve`, and the perf check standing in for it).
    What's loaded at startup (the compendium, the routes, SQLAlchemy's mappings) lives as long as the
    server, so it's moved out of the collector's sight: full collections walked all of it, and their 40-80
    ms pauses were most of a move's slow tail. A move makes tens of thousands of short-lived objects, and
    collecting every 700 allocations ran a full collection about once a move (T5.9). Not done in
    `create_app`: frozen objects are never freed, and tests make hundreds of apps (review T2)."""
    import gc
    gc.collect()
    gc.freeze()
    if gc.get_threshold()[0] < 20_000:
        gc.set_threshold(20_000, *gc.get_threshold()[1:])


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()
    db = Database(settings.db_path)
    db.migrate()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        daily = None
        if settings.backup_dir is not None and settings.backup_keep > 0:
            import asyncio
            from dmsuite.backup import daily as backup_daily
            daily = asyncio.get_running_loop().create_task(
                backup_daily(settings, settings.backup_dir, settings.backup_keep))
        yield
        if daily is not None:                                           # review B9
            daily.cancel()
            try:
                await daily
            except BaseException:
                pass
        if hasattr(app.state, "renders"):
            await app.state.renders.close()
        if hasattr(app.state, "hub"):
            await app.state.hub.close()
        db.close()

    app = FastAPI(title="DM suite", docs_url="/api/docs" if settings.debug else None, redoc_url=None,
                  lifespan=lifespan)
    app.state.settings = settings
    app.state.db = db

    @app.middleware("http")
    async def security_headers(request, call_next):
        response = await call_next(request)
        response.headers.setdefault("Content-Security-Policy",
                                    "default-src 'self'; connect-src 'self' ws: wss:; img-src 'self' data: blob:; media-src 'self' blob:; "
                                    "style-src 'self' 'unsafe-inline'; object-src 'none'; base-uri 'none'; "
                                    "frame-ancestors 'none'")
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        return response

    @app.get("/api/health")
    def health():
        return {"status": "ok"}

    _mount_routes(app)
    _mount_static(app, settings)
    return app


def _mount_routes(app: FastAPI) -> None:
    from dmsuite.compendium.index import Compendium
    from dmsuite.server.routes import auth, campaigns, compendium
    app.state.compendium = _srd_compendium()
    app.include_router(auth.build(app))
    app.include_router(campaigns.build(app))
    app.include_router(compendium.build(app))
    app.include_router(compendium.build_campaign(app))
    from dmsuite.server.routes import characters
    app.include_router(characters.build(app))
    from dmsuite.server.routes import codex
    app.include_router(codex.build(app))
    from dmsuite.server.routes import encounters
    app.include_router(encounters.build(app))
    from dmsuite.server.routes import table
    app.include_router(table.build(app))
    from dmsuite.server.routes import sessions
    app.include_router(sessions.build(app))
    from dmsuite.server.routes import rolltables, rules
    app.include_router(rolltables.build(app))
    app.include_router(rules.build(app))
    from dmsuite.server.routes import party
    app.include_router(party.build(app))
    from dmsuite.server.routes import audio
    app.include_router(audio.build(app))
    from dmsuite.server.routes import maps
    app.include_router(maps.build(app))
    from dmsuite.server import ws
    ws.mount(app)


_SRD = None


def _srd_compendium():
    """Built once per process: the SRD part is the same for every app instance."""
    global _SRD
    if _SRD is None:
        from dmsuite.compendium.index import Compendium
        _SRD = Compendium.from_srd()
    return _SRD


def _mount_static(app: FastAPI, settings: Settings) -> None:
    index = settings.static_dir / "index.html"
    if not index.is_file():
        return
    app.mount("/assets", StaticFiles(directory=settings.static_dir / "assets"), name="assets")

    @app.get("/", include_in_schema=False)
    def spa():
        return FileResponse(index)
