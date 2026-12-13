"""Application factory: routers, settings, event wiring, error mapping."""
from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app import __version__
from app.api.dedup import router
from app.config import Settings, load_settings
from app.db import build_engine, build_session_factory, create_schema
from app.errors import DedupError
from app.services.ai_judge import build_ai_gateway
from app.services.crm_client import build_crm_client
from app.services.dedup import handle_lead_created
from app.services.events import LEAD_CREATED, EventBus


def create_app(*, settings: Settings | None = None, session_factory=None) -> FastAPI:
    settings = settings or load_settings()
    if session_factory is None:
        engine = build_engine(settings.database_url)
        create_schema(engine)
        session_factory = build_session_factory(engine)

    app = FastAPI(
        title="Member-space lead dedup API",
        version=__version__,
        description="Recall, ranked duplicate list and resolve actions for member-space leads.",
    )
    app.state.settings = settings
    app.state.session_factory = session_factory
    app.state.ai_gateway = build_ai_gateway(settings)
    app.state.crm_client = build_crm_client(settings)
    app.state.event_bus = EventBus()
    app.state.event_bus.subscribe(LEAD_CREATED, handle_lead_created)

    app.include_router(router)

    @app.exception_handler(DedupError)
    async def dedup_error_handler(request: Request, exc: DedupError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={"detail": {"code": exc.code, "message": exc.message}},
        )

    @app.get("/healthz", tags=["ops"])
    def healthz() -> dict:
        return {"status": "ok", "service": settings.service_name, "version": __version__}

    return app


app = create_app()
