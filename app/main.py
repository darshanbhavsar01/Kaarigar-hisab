"""App factory: database setup, demo seed, static files and routers."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from sqlmodel import Session

from app.config import get_settings
from app.db import get_engine, init_db
from app.errors import server_error, setup_logging
from app.routers import (
    admin,
    auth,
    batches,
    compose,
    karkhana,
    media,
    onboarding,
    pages,
    parchi_link,
    phase7,
    pin,
    portal,
    trust,
)
from app.seed import seed_demo, seed_karkhana_demo, seed_samples
from app.web import (
    APP_DIR,
    UNLOCK_COOKIE,
    NeedsOnboarding,
    NeedsUnlock,
    WrongPortal,
    mark_unlocked,
    unlocked_worker_id,
)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    init_db()
    if get_settings().seed_demo_data:
        with Session(get_engine()) as session:
            seed_demo(session)
            seed_karkhana_demo(session)
            seed_samples(session)
    yield


def _redirect(request: Request, path: str) -> Response:
    # HTMX requests need a header, not a 303, or the redirect lands inside a fragment.
    if "HX-Request" in request.headers:
        return Response(status_code=204, headers={"HX-Redirect": path})
    return RedirectResponse(path, status_code=303)


def _to_onboarding(request: Request, exc: NeedsOnboarding) -> Response:
    return _redirect(request, "/onboarding")


def _to_unlock(request: Request, exc: NeedsUnlock) -> Response:
    return _redirect(request, "/unlock")


def _to_own_portal(request: Request, exc: WrongPortal) -> Response:
    return _redirect(request, exc.path)


async def _keep_unlocked(request: Request, call_next):
    """Sliding PIN timeout: any request while unlocked restarts the 30-minute clock,
    unless the route itself just locked or unlocked (it already set the cookie)."""
    response = await call_next(request)
    worker_id = unlocked_worker_id(request)
    touched = any(UNLOCK_COOKIE in v for v in response.headers.getlist("set-cookie"))
    if worker_id is not None and not touched:
        mark_unlocked(response, worker_id)
    return response


def create_app() -> FastAPI:
    settings = get_settings()
    prod = settings.app_env == "prod"
    setup_logging(as_json=prod)
    # The API description is for local work only; in production it would map every route.
    app = FastAPI(
        title="Kaarigar Hisaab",
        docs_url=None if prod else "/docs",
        redoc_url=None if prod else "/redoc",
        openapi_url=None if prod else "/openapi.json",
        lifespan=lifespan,
    )
    app.mount("/static", StaticFiles(directory=APP_DIR / "static"), name="static")
    app.add_exception_handler(NeedsOnboarding, _to_onboarding)  # type: ignore[arg-type]
    app.add_exception_handler(NeedsUnlock, _to_unlock)  # type: ignore[arg-type]
    app.add_exception_handler(WrongPortal, _to_own_portal)  # type: ignore[arg-type]
    app.add_exception_handler(Exception, server_error)
    app.middleware("http")(_keep_unlocked)

    # Cloud Run's front end reserves /healthz on run.app URLs, so /health is the one to
    # probe in production; /healthz stays for local tooling.
    @app.get("/health")
    @app.get("/healthz")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    app.include_router(auth.router)
    app.include_router(admin.router)
    app.include_router(onboarding.router)
    app.include_router(compose.router)
    app.include_router(media.router)
    app.include_router(pin.router)
    app.include_router(portal.router)
    app.include_router(phase7.router)
    app.include_router(parchi_link.router)
    app.include_router(trust.router)
    app.include_router(karkhana.router)
    app.include_router(batches.router)
    app.include_router(pages.router)
    return app


app = create_app()
