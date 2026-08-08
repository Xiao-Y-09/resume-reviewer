"""FastAPI entry point.

Front desk only: it takes uploads, hands work to the runner, reports progress
and serves reports. No analysis happens here (iron rule 5).
"""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

REPO_ROOT = Path(__file__).resolve().parents[2]
FRONTEND_DIST = REPO_ROOT / "frontend" / "dist"

app = FastAPI(title="ResumeInsight", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


def _mount_frontend(application: FastAPI) -> None:
    """Serve the built SPA on the same port, when a build exists.

    Registered last so /api and /health always win, and unknown non-API paths
    fall back to index.html for client-side routing."""
    index = FRONTEND_DIST / "index.html"
    if not index.is_file():
        return

    assets = FRONTEND_DIST / "assets"
    if assets.is_dir():
        application.mount("/assets", StaticFiles(directory=assets), name="assets")

    @application.get("/{full_path:path}", include_in_schema=False)
    def spa_fallback(full_path: str) -> FileResponse:
        candidate = (FRONTEND_DIST / full_path).resolve()
        if (
            full_path
            and FRONTEND_DIST in candidate.parents
            and candidate.is_file()
        ):
            return FileResponse(candidate)
        return FileResponse(index)


def register_routes() -> None:
    """Attach the API routers. Must run before the SPA fallback is mounted,
    so /api/* is matched by a real endpoint rather than the catch-all."""
    from backend.app.routes import reports, tasks

    app.include_router(tasks.router)
    app.include_router(reports.router)


# Deliberately not wrapped in try/except: a router that fails to import must
# crash at startup. Swallowing it yields a server that answers /health happily
# and returns 405 for every API call, which is a miserable thing to debug.
register_routes()

_mount_frontend(app)
