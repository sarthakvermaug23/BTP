"""The web server. Pages are plain HTML files in app/static; data goes through /api/... routes."""
import importlib
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.config import ROOT
from app.db import Store

STATIC = ROOT / "app" / "static"
STUDY_PARTS = ["export", "label_api", "study_api", "audit", "live_api"]          # API modules used in study mode (each has a mount() function)
DEMO_PARTS = ["demo_api"]           # API modules used in demo mode
PAGES = ["index", "label", "study", "audit", "live"]         # each name is served at /name from app/static/name.html


def create_app(cfg):
    demo = cfg.get("mode") == "demo"
    # Demo mode never opens the study database, so it cannot write to it.
    store = None if demo else Store(cfg["database"])

    @asynccontextmanager
    async def lifespan(_app):
        try:
            yield
        finally:
            if store is not None:
                store.close()

    app = FastAPI(title="Ask Less, Undo More", docs_url=None, redoc_url=None, lifespan=lifespan)
    for name in (DEMO_PARTS if demo else STUDY_PARTS):
        importlib.import_module(f"app.{name}").mount(app, cfg, store)

    @app.get("/api/info")
    def info():
        return {"mode": cfg.get("mode", "study"), "synthetic": bool(store and store.is_synthetic()),
                "condition": cfg.get("condition"), "cover_task": cfg.get("cover_task"), "protocol": cfg.get("protocol", "approval")}

    @app.get("/")
    def home():
        return FileResponse(STATIC / ("demo.html" if demo else "index.html"))

    def add_page(name):
        @app.get(f"/{name}")
        def page():
            return FileResponse(STATIC / f"{name}.html")

    for name in PAGES:
        add_page(name)
    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app
