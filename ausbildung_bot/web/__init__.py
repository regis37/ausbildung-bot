from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse

from .. import storage
from ..storage import SqliteStorage
from . import auth, i18n
from .candidate_routes import router as candidate_router
from .document_routes import router as document_router
from .priority_routes import router as priority_router
from .settings_routes import router as settings_router
from .template_routes import router as template_router
from .routes import router

STATIC_DIR = Path(__file__).parent / "static"
# The browser tab icon: public (browsers ask for it before login) and cacheable, unlike the pages.
ICONS = {
    "/favicon.ico": ("favicon.ico", "image/x-icon"),
    "/favicon.svg": ("favicon.svg", "image/svg+xml"),
    "/apple-touch-icon.png": ("apple-touch-icon.png", "image/png"),
}


def _icon_route(name: str, media_type: str):
    def icon():
        return FileResponse(STATIC_DIR / name, media_type=media_type, headers={"Cache-Control": "public, max-age=604800"})
    return icon


def create_app() -> FastAPI:
    if not isinstance(storage.current(), SqliteStorage):
        raise RuntimeError("the web app needs the SQLite database: run 'python -m ausbildung_bot migrate' first")
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.include_router(candidate_router)
    app.include_router(document_router)
    app.include_router(priority_router)
    app.include_router(settings_router)
    app.include_router(template_router)
    app.include_router(router)
    for path, (name, media_type) in ICONS.items():
        app.add_api_route(path, _icon_route(name, media_type), methods=["GET"], include_in_schema=False)

    @app.middleware("http")
    async def language(request: Request, call_next):
        request.state.lang = i18n.pick(request.cookies.get(i18n.COOKIE), request.headers.get("accept-language"))
        return await call_next(request)

    @app.middleware("http")
    async def never_cache(request: Request, call_next):
        # Browsers restored old tabs from their cache and showed days-old numbers; private pages and documents are also kept off disk.
        response = await call_next(request)
        response.headers.setdefault("Cache-Control", "no-store")
        return response

    @app.exception_handler(auth.NotLoggedIn)
    def not_logged_in(request: Request, error: auth.NotLoggedIn):
        return RedirectResponse("/login", status_code=303)

    @app.exception_handler(auth.NotActive)
    def not_active(request: Request, error: auth.NotActive):
        return RedirectResponse("/pending", status_code=303)

    @app.exception_handler(auth.Forbidden)
    def forbidden(request: Request, error: auth.Forbidden):
        return HTMLResponse("<h1>403 Forbidden</h1>", status_code=403)

    return app
