from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.gzip import GZipMiddleware

import app.db.all_models  # noqa: F401  (registra os modelos no metadata)
from app.api.router import api_router
from app.copilot.factory import build_provider
from app.core.config import Settings, get_settings
from app.core.errors import register_exception_handlers
from app.core.logging import configure_logging, get_logger
from app.core.middleware import (
    BodySizeLimitMiddleware,
    RequestContextMiddleware,
    SecurityHeadersMiddleware,
)
from app.db.session import create_engine, create_session_factory
from app.mail.dispatcher import EmailDispatcher
from app.mail.sender import build_sender


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level, settings.log_format)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        engine = create_engine(settings)
        session_factory = create_session_factory(engine)
        app.state.engine = engine
        app.state.session_factory = session_factory
        dispatcher = EmailDispatcher(
            session_factory, build_sender(settings), settings.email_dispatch_interval_seconds
        )
        if settings.email_dispatcher_enabled:
            dispatcher.start()
        get_logger("app").info("startup", env=settings.env.value)
        yield
        await dispatcher.stop()
        await engine.dispose()

    docs = settings.enable_api_docs
    app = FastAPI(
        title=settings.app_name,
        version="0.1.0",
        lifespan=lifespan,
        docs_url="/docs" if docs else None,
        redoc_url=None,
        openapi_url="/openapi.json" if docs else None,
    )
    app.state.settings = settings
    # Sem IA configurada fica `None`: o Copilot some e o resto do sistema segue normal.
    app.state.ai_provider = build_provider(settings)

    register_exception_handlers(app)

    # Ordem: o último adicionado é o mais externo.
    if settings.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origins,
            allow_credentials=True,
            allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
            allow_headers=["Authorization", "Content-Type", "X-Requested-With", "X-Request-ID"],
            expose_headers=["Content-Disposition", "X-Export-Truncated"],
        )
    # Respostas comprimidas (o relatório grande na tela tem vários MB de texto repetitivo). Em
    # partes (NDJSON), cada parte sai comprimida na hora, sem segurar o andamento.
    app.add_middleware(GZipMiddleware, minimum_size=1024, compresslevel=5)
    app.add_middleware(BodySizeLimitMiddleware, max_bytes=settings.max_request_bytes)
    app.add_middleware(SecurityHeadersMiddleware)
    app.add_middleware(RequestContextMiddleware)

    app.include_router(api_router)
    return app
