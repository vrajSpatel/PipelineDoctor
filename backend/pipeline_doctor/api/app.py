"""FastAPI application factory."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from pipeline_doctor import __version__
from pipeline_doctor.alerts import AlertSender
from pipeline_doctor.api.routes import router
from pipeline_doctor.config import AppConfig, load_config
from pipeline_doctor.db import MetadataStore
from pipeline_doctor.runner import Runner
from pipeline_doctor.scheduler import CheckScheduler
from pipeline_doctor.settings import Settings, get_settings
from pipeline_doctor.sources import SourceRegistry

log = logging.getLogger(__name__)


@dataclass
class AppContext:
    settings: Settings
    config: AppConfig
    store: MetadataStore
    sources: SourceRegistry
    runner: Runner
    alert_sender: AlertSender
    scheduler: CheckScheduler | None = None


def build_context(
    settings: Settings | None = None,
    config: AppConfig | None = None,
    store: MetadataStore | None = None,
    alert_transport: httpx.BaseTransport | None = None,
) -> AppContext:
    settings = settings or get_settings()
    config = config or load_config(settings.config_path)
    store = store or MetadataStore(settings.database_url)
    sources = SourceRegistry({name: ds.url for name, ds in config.datasources.items()})
    sender = AlertSender(
        store,
        dashboard_url=settings.dashboard_url,
        discord_url=settings.discord_webhook_url,
        slack_url=settings.slack_webhook_url,
        rate_limit_max=settings.alert_rate_limit_max,
        rate_limit_window_seconds=settings.alert_rate_limit_window_seconds,
        timeout_seconds=settings.alert_timeout_seconds,
        transport=alert_transport,
    )
    runner = Runner(config, store, sources, alert_sender=sender,
                    sample_limit=settings.sample_rows_limit,
                    mask_sensitive=settings.mask_sensitive)
    return AppContext(settings, config, store, sources, runner, sender)


def create_app(
    context: AppContext | None = None, start_scheduler: bool | None = None
) -> FastAPI:
    app_ctx = context or build_context()
    run_scheduler = (
        app_ctx.settings.scheduler_enabled if start_scheduler is None else start_scheduler
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app_ctx.store.create_all()
        if run_scheduler:
            app_ctx.scheduler = CheckScheduler(app_ctx.runner, app_ctx.config)
            app_ctx.scheduler.start()
        yield
        if app_ctx.scheduler:
            app_ctx.scheduler.shutdown()
        app_ctx.sources.dispose()

    app = FastAPI(
        title="Pipeline Doctor",
        version=__version__,
        description="Data observability: freshness, volume, schema, completeness, "
                    "uniqueness and distribution checks with incidents and alerts.",
        lifespan=lifespan,
    )
    app.state.ctx = app_ctx
    app.add_middleware(
        CORSMiddleware,
        allow_origins=app_ctx.settings.cors_origins,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.include_router(router)
    _mount_frontend(app)
    return app


def _mount_frontend(app: FastAPI) -> None:
    """Serve the built dashboard from the API process when it exists (handy without
    Docker: `npm run build` once, then only the API needs to run)."""
    dist = Path(__file__).resolve().parents[3] / "frontend" / "dist"
    if not (dist / "index.html").exists():
        return
    app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        if path.startswith("api/"):
            raise HTTPException(404, "not found")
        candidate = dist / path
        if path and candidate.is_file() and dist in candidate.resolve().parents:
            return FileResponse(candidate)
        return FileResponse(dist / "index.html")
