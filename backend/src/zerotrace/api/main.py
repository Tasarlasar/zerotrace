"""FastAPI application: /api/v1. Every route except health and login carries a permission."""
from __future__ import annotations

import json
import logging
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from zerotrace import config, rbac
from zerotrace.api.routers import analytics, checklists, complaints, incidents, investigation, resolution, system
from zerotrace.db import init_db, make_engine, session_scope
from zerotrace.errors import ZeroTraceError

log = logging.getLogger("zerotrace.api")
PREFIX = "/api/v1"


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        data = {"level": record.levelname, "logger": record.name, "msg": record.getMessage()}
        data.update(getattr(record, "extra_fields", {}))
        return json.dumps(data, default=str)


def _configure_logging() -> None:
    if log.handlers:
        return
    h = logging.StreamHandler()
    h.setFormatter(JsonFormatter())
    log.addHandler(h)
    log.setLevel(logging.INFO)
    log.propagate = False


def _body(code: str, message: str, request: Request, details: dict | None = None) -> dict:
    return {"error": {"code": code, "message": message, "details": details or {},
                      "request_id": getattr(request.state, "request_id", uuid.uuid4().hex)}}


def create_app(db_url: str | None = None, models_dir=None, load_models_on_start: bool = True) -> FastAPI:
    _configure_logging()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        engine = make_engine(db_url)
        init_db(engine)
        with session_scope(engine) as s:
            for name in config.CONFIG_NAMES:
                config.register_config(s, name, reason="api start")
        app.state.engine = engine
        app.state.models = None
        if load_models_on_start:
            from sqlalchemy.orm import Session

            from zerotrace.nlp.pipeline import load_models
            try:
                with Session(engine) as s:
                    app.state.models = load_models(s, models_dir)
            except (FileNotFoundError, ValueError) as exc:
                log.warning("models not loaded: %s", exc)
        yield
        engine.dispose()

    app = FastAPI(title="ZeroTrace API", version="0.1.0", lifespan=lifespan)

    @app.middleware("http")
    async def request_context(request: Request, call_next):
        request.state.request_id = request.headers.get("x-request-id") or uuid.uuid4().hex
        t0 = time.perf_counter()
        response = await call_next(request)
        response.headers["x-request-id"] = request.state.request_id
        log.info("request", extra={"extra_fields": {
            "request_id": request.state.request_id, "method": request.method, "path": request.url.path,
            "status": response.status_code, "ms": round((time.perf_counter() - t0) * 1000, 1)}})
        return response

    @app.exception_handler(ZeroTraceError)
    async def _zt(request: Request, exc: ZeroTraceError):
        return JSONResponse(status_code=exc.status, content=_body(exc.code, exc.message, request, exc.details))

    @app.exception_handler(RequestValidationError)
    async def _validation(request: Request, exc: RequestValidationError):
        details = {"fields": [{"loc": list(e["loc"]), "msg": e["msg"]} for e in exc.errors()]}
        return JSONResponse(status_code=422, content=_body("validation_failed", "request is not valid", request, details))

    @app.exception_handler(StarletteHTTPException)
    async def _http(request: Request, exc: StarletteHTTPException):
        return JSONResponse(status_code=exc.status_code, content=_body("http_error", str(exc.detail), request))

    @app.exception_handler(Exception)
    async def _unhandled(request: Request, exc: Exception):
        log.exception("unhandled error", extra={"extra_fields": {"request_id": request.state.request_id}})
        return JSONResponse(status_code=500, content=_body("internal_error", "unexpected error", request))

    for r in (system.router, complaints.router, incidents.router, investigation.router, resolution.router,
              analytics.router, checklists.router):
        app.include_router(r, prefix=PREFIX)
    rbac.assert_all_routes_have_permission(app)
    return app


app = create_app()
