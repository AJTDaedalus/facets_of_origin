"""FastAPI application factory for the DM suite."""
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from dmsuite.server.config import Settings
from dmsuite.storage.db import Database


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()
    db = Database(settings.db_path)
    db.migrate()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        yield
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
                                    "default-src 'self'; connect-src 'self' ws: wss:; img-src 'self' data: blob:; "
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
    from dmsuite.server.routes import auth, campaigns
    app.include_router(auth.build(app))
    app.include_router(campaigns.build(app))
    from dmsuite.server import ws
    ws.mount(app)


def _mount_static(app: FastAPI, settings: Settings) -> None:
    index = settings.static_dir / "index.html"
    if not index.is_file():
        return
    app.mount("/assets", StaticFiles(directory=settings.static_dir / "assets"), name="assets")

    @app.get("/", include_in_schema=False)
    def spa():
        return FileResponse(index)
