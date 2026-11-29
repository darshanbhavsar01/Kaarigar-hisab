"""App factory: database setup, demo seed, static files and routers."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from sqlmodel import Session

from app.config import get_settings
from app.db import get_engine, init_db
from app.routers import compose, media, onboarding, pages
from app.seed import seed_demo
from app.web import APP_DIR, NeedsOnboarding


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    init_db()
    if get_settings().seed_demo_data:
        with Session(get_engine()) as session:
            seed_demo(session)
    yield


def _to_onboarding(request: Request, exc: NeedsOnboarding) -> Response:
    # HTMX requests need a header, not a 303, or the redirect lands inside a fragment.
    if "HX-Request" in request.headers:
        return Response(status_code=204, headers={"HX-Redirect": "/onboarding"})
    return RedirectResponse("/onboarding", status_code=303)


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="Kaarigar Hisaab",
        docs_url=None if settings.app_env == "prod" else "/docs",
        lifespan=lifespan,
    )
    app.mount("/static", StaticFiles(directory=APP_DIR / "static"), name="static")
    app.add_exception_handler(NeedsOnboarding, _to_onboarding)  # type: ignore[arg-type]

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

    app.include_router(onboarding.router)
    app.include_router(compose.router)
    app.include_router(media.router)
    app.include_router(pages.router)
    return app


app = create_app()
