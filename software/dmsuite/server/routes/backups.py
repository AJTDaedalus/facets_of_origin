"""Backups for the server's admin (T7.11): when the last one was taken, and one more now. The daily ones are the
server's own (`main.py`); restoring stays on the command line, since it needs the server stopped."""
from fastapi import APIRouter, Depends, HTTPException
from starlette.concurrency import run_in_threadpool

from dmsuite import backup as B
from dmsuite.server.auth import admin_user
from dmsuite.storage.models import User


def build(app) -> APIRouter:
    r = APIRouter(prefix="/api/admin/backups")
    settings, state = app.state.settings, app.state.backups

    def report() -> dict:
        d = settings.backup_dir
        return {"on": d is not None, "daily": d is not None and settings.backup_keep > 0, "folder": str(d) if d else None,
                "keep": settings.backup_keep, "last": B.last(d), "problem": state["problem"]}

    @r.get("")
    def status(user: User = Depends(admin_user)):
        return report()

    @r.post("")
    async def now(user: User = Depends(admin_user)):
        if settings.backup_dir is None:
            raise HTTPException(409, "backups are turned off on this server (DMSUITE_BACKUP_DIR is empty)")
        try:
            await run_in_threadpool(B.take, settings, state)
        except Exception as e:
            raise HTTPException(500, f"the backup failed: {e}")
        return report()

    return r
