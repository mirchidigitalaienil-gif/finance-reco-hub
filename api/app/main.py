from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

from app.config import get_settings
from app.routes import auth, bank, cms_reco, revenue_close, revenue_stage2, revenue_stage3, rules, runs, uploads, users

WEB_DIST = Path(__file__).resolve().parents[2] / "web" / "dist"

# Sent with every response: no framing (clickjacking), no MIME sniffing, no referrer leaking run URLs.
SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "same-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
}


def create_app() -> FastAPI:
    settings = get_settings()
    if settings.production:  # no public map of the API on the server
        app = FastAPI(title="Finance Reco Hub", docs_url=None, redoc_url=None, openapi_url=None)
    else:
        app = FastAPI(title="Finance Reco Hub", docs_url="/api/docs", openapi_url="/api/openapi.json")
    app.add_middleware(
        SessionMiddleware, secret_key=settings.secret_key, session_cookie="reco_hub_session",
        same_site="strict", https_only=settings.cookie_secure, max_age=8 * 3600,
    )
    app.add_middleware(
        CORSMiddleware, allow_origins=[settings.web_origin], allow_credentials=True,
        allow_methods=["*"], allow_headers=["*"],
    )

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        for name, value in SECURITY_HEADERS.items():
            response.headers.setdefault(name, value)
        if request.url.path.startswith("/api/"):
            response.headers.setdefault("Cache-Control", "no-store")  # finance data stays out of browser caches
        return response

    for router in (auth.router, uploads.router, runs.router, rules.router, bank.router, cms_reco.router, revenue_stage2.router, revenue_stage3.router,
                   revenue_close.router, users.router):
        app.include_router(router)

    @app.get("/api/health")
    def health():
        return {"ok": True}

    # Serve the built React app when present (production: one server, one origin).
    if WEB_DIST.exists():
        app.mount("/assets", StaticFiles(directory=WEB_DIST / "assets"), name="assets")
        root = WEB_DIST.resolve()

        @app.get("/{path:path}", include_in_schema=False)
        def spa(path: str):
            if path.startswith("api/"):
                raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
            file = (root / path).resolve()
            if path and file.is_file() and file.is_relative_to(root):  # logo, favicon (web/public)
                return FileResponse(file)
            # Every other path is a screen of the app; index.html is never cached so a new build shows at once.
            return FileResponse(root / "index.html", headers={"Cache-Control": "no-cache"})

    return app


app = create_app()
