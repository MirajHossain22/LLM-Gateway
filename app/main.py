"""FastAPI app: OpenAI-compatible endpoint + admin + health + metrics."""
from __future__ import annotations

import hmac
import logging
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from pydantic import BaseModel

from . import __version__
from .config import GatewayConfig, load_config
from .errors import GatewayError
from .gateway import Gateway, build_gateway
from .providers.mock import MockProvider
from .router import RouteMeta
from .schemas import ChatRequest
from .settings import Settings
from .telemetry import setup_tracing

DASHBOARD_DIR = Path(__file__).resolve().parent / "static"


class FailToggle(BaseModel):
    fail: bool


def _bearer(request: Request) -> str:
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise GatewayError(
            401, "invalid_api_key", "Missing or malformed Authorization header; expected 'Bearer <key>'.",
            headers={"www-authenticate": "Bearer"},
        )
    return token.strip()


def get_team(request: Request) -> Any:
    team = request.app.state.gateway.authenticate(_bearer(request))
    if team is None:
        raise GatewayError(401, "invalid_api_key", "Invalid API key.", headers={"www-authenticate": "Bearer"})
    return team


def require_admin(request: Request) -> None:
    expected = request.app.state.settings.admin_api_key
    if not expected:
        raise GatewayError(403, "admin_disabled", "Set ADMIN_API_KEY to enable admin endpoints.")
    if not hmac.compare_digest(_bearer(request), expected):
        raise GatewayError(401, "invalid_api_key", "Invalid admin key.")


def _meta_headers(meta: RouteMeta, request_id: str) -> dict[str, str]:
    return {
        "x-request-id": request_id,
        "x-gateway-provider": meta.provider,
        "x-gateway-upstream-model": meta.upstream_model,
        "x-gateway-fallback": str(meta.fallback_used).lower(),
        "x-gateway-attempts": str(len(meta.attempts)),
    }


def create_app(settings: Settings | None = None, cfg: GatewayConfig | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    cfg = cfg or load_config(settings.config_path)
    logging.basicConfig(level=settings.log_level, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    setup_tracing(settings.otel_enabled, settings.otel_endpoint, settings.service_name)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.gateway = build_gateway(settings, cfg)
        yield
        await app.state.gateway.aclose()

    app = FastAPI(title="LLM Gateway", version=__version__, lifespan=lifespan)
    app.state.settings = settings

    if (DASHBOARD_DIR / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=DASHBOARD_DIR / "assets"), name="dashboard-assets")

    @app.get("/", include_in_schema=False)
    async def dashboard():
        if not (DASHBOARD_DIR / "index.html").is_file():
            raise GatewayError(503, "dashboard_not_built", "Build the dashboard: cd frontend && npm ci && npm run build")
        return FileResponse(DASHBOARD_DIR / "index.html", headers={"cache-control": "no-cache"})

    @app.exception_handler(GatewayError)
    async def gateway_error_handler(_: Request, exc: GatewayError) -> JSONResponse:
        return JSONResponse(exc.body(), status_code=exc.status, headers=exc.headers)

    # ---------------------------------------------------------------- public API
    @app.post("/v1/chat/completions")
    async def chat_completions(body: ChatRequest, request: Request, team: Any = Depends(get_team)):
        gateway: Gateway = request.app.state.gateway
        payload = body.model_dump(exclude_none=True)
        request_id = request.headers.get("x-request-id") or uuid.uuid4().hex
        if body.stream:
            events, meta = await gateway.chat_stream(team, payload)
            headers = {**_meta_headers(meta, request_id), "cache-control": "no-cache", "x-accel-buffering": "no"}
            return StreamingResponse(events, media_type="text/event-stream", headers=headers)
        response, meta = await gateway.chat(team, payload)
        return JSONResponse(response, headers=_meta_headers(meta, request_id))

    @app.get("/v1/models")
    async def list_models(request: Request, team: Any = Depends(get_team)):
        gateway: Gateway = request.app.state.gateway
        data = [{"id": m, "object": "model", "owned_by": "llm-gateway"} for m in gateway.visible_models(team)]
        return {"object": "list", "data": data}

    # ---------------------------------------------------------------- ops
    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    @app.get("/ready")
    async def ready(request: Request):
        ok = await request.app.state.gateway.ready()
        return JSONResponse({"ready": ok}, status_code=200 if ok else 503)

    @app.get("/metrics")
    async def metrics_endpoint(request: Request) -> Response:
        request.app.state.gateway.refresh_gauges()
        return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)

    # ---------------------------------------------------------------- admin
    @app.get("/admin/status", dependencies=[Depends(require_admin)])
    async def admin_status(request: Request):
        return await request.app.state.gateway.status()

    @app.post("/admin/providers/{name}/fail", dependencies=[Depends(require_admin)])
    async def admin_toggle_failure(name: str, body: FailToggle, request: Request):
        provider = request.app.state.gateway.providers.get(name)
        if not isinstance(provider, MockProvider):
            raise GatewayError(404, "not_a_mock_provider", f"'{name}' is not a mock provider.")
        provider.force_fail = body.fail
        return {"provider": name, "force_fail": provider.force_fail}

    return app
