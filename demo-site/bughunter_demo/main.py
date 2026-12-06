"""Application factory for the demo shop."""

import logging

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from bughunter_demo import __version__, api, pages
from bughunter_demo.config import Settings
from bughunter_demo.web import PACKAGE_DIR, render

log = logging.getLogger("bughunter_demo")


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()
    # No /docs or /openapi.json: the agent should explore the shop, not the framework.
    app = FastAPI(
        title="Pebble & Pine", version=__version__, docs_url=None, redoc_url=None, openapi_url=None
    )
    app.state.settings = settings
    app.state.sessions = {}  # session token -> signed-in account
    app.mount("/static", StaticFiles(directory=PACKAGE_DIR / "static"), name="static")
    app.include_router(pages.router)
    app.include_router(api.router)

    @app.get("/favicon.ico", include_in_schema=False)
    async def favicon() -> FileResponse:
        return FileResponse(PACKAGE_DIR / "static/img/favicon.svg", media_type="image/svg+xml")

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, exc: StarletteHTTPException) -> Response:
        if request.url.path.startswith("/api/"):
            return Response(status_code=exc.status_code)
        return render(request, "error.html", status_code=exc.status_code, status=exc.status_code)

    @app.exception_handler(Exception)
    async def server_error(request: Request, exc: Exception) -> HTMLResponse:
        log.error("unhandled error on %s: %s", request.url.path, exc)
        return render(request, "error.html", status_code=500, status=500)

    log.info("demo shop started with %d planted bugs enabled", len(settings.enabled_bugs))
    return app


app = create_app()
