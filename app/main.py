"""App factory: mounts static files, templates and routers."""

from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from app.config import get_settings
from app.i18n import get_strings

APP_DIR = Path(__file__).parent
templates = Jinja2Templates(directory=APP_DIR / "templates")


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(title="Kaarigar Hisaab", docs_url=None if settings.app_env == "prod" else "/docs")
    app.mount("/static", StaticFiles(directory=APP_DIR / "static"), name="static")

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/", response_class=HTMLResponse)
    def home(request: Request) -> HTMLResponse:
        return templates.TemplateResponse(
            request, "pages/placeholder.html", {"t": get_strings("hinglish")}
        )

    return app


app = create_app()
