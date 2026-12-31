import asyncio
import logging
import warnings
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.security import HTTPBearer
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException

from .config import Settings
from .contracts import Approval, Detect, Failure, Final, Patch, Reply, Restored, Review
from .gliner import MultilingualDetector
from .http import Boundary, error, responses
from .store import Store


async def cleanup(store):
    while True:
        await asyncio.sleep(store.cfg.cleanup_interval_seconds)
        await asyncio.to_thread(store.cleanup)


def create_app(settings=None, factory=None):
    @asynccontextmanager
    async def lifespan(app):
        cfg = settings or Settings.load()
        try:
            if factory is None:
                detector = await asyncio.to_thread(
                    MultilingualDetector,
                    cfg.phone_default_region,
                    intra_op_threads=cfg.ort_intra_op_num_threads,
                    fallbacks=cfg.phone_fallback_regions,
                    batch_size=cfg.ort_batch_size,
                )
            else:
                detector = await asyncio.to_thread(factory, cfg.phone_default_region)
        except Exception:
            detector = None
        store = Store(cfg, detector)
        app.state.store = store
        task = asyncio.create_task(cleanup(store))
        try:
            yield
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
            del app.state.store

    app = FastAPI(
        title="PII Privacy Service",
        version="1.0.0",
        docs_url=None,
        redoc_url=None,
        lifespan=lifespan,
        redirect_slashes=False,
    )
    app.add_middleware(Boundary)
    app.mount("/static", StaticFiles(directory=Path(__file__).parent / "static"), name="static")

    @app.exception_handler(Failure)
    async def failure(request, exc):
        return error(request.scope, exc.code)

    @app.exception_handler(HTTPException)
    async def http_error(request, exc):
        if exc.status_code == 404:
            return error(request.scope, "SESSION_NOT_FOUND")
        return error(request.scope, "INVALID_INPUT")

    @app.exception_handler(RequestValidationError)
    async def invalid(request, exc):
        if any(e["loc"] == ("body", "approved") for e in exc.errors()):
            return error(request.scope, "APPROVAL_REQUIRED")
        return error(request.scope, "INVALID_INPUT")

    @app.get("/docs", include_in_schema=False)
    async def docs():
        return HTMLResponse(
            """<!doctype html><html><head><title>PII Privacy Service</title>
<link rel="icon" href="data:,"><link rel="stylesheet" href="/static/swagger-ui.css"></head>
<body><div id="ui"></div><script src="/static/swagger-ui-bundle.js"></script>
<script>SwaggerUIBundle({dom_id:'#ui',url:'/openapi.json',validatorUrl:null,
persistAuthorization:false,queryConfigEnabled:false})</script></body></html>""",
            headers={
                "Content-Security-Policy": "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'"
            },
        )

    @app.get(
        "/health",
        responses={
            503: {
                "description": "Detector unavailable",
                "content": {"application/json": {"example": {"status": "not_ready"}}},
            }
        },
    )
    async def health() -> dict[str, Literal["ready"]]:
        if app.state.store.detector is None:
            return JSONResponse({"status": "not_ready"}, 503)
        return {"status": "ready"}

    api = APIRouter(prefix="/v1", dependencies=[Depends(HTTPBearer(auto_error=False))])

    @api.post("/detect", responses=responses(429, 503))
    def detect(body: Detect, request: Request) -> Review:
        """Detect all supported types. Review for misses even when entities is empty."""
        review = app.state.store.detect(request.scope["owner"], body)
        if app.state.store.cfg.operational_logs:
            request.scope["span_count"] = sum(len(g.spans) for g in review.entities)
        return review

    @api.patch("/sessions/{id}", responses=responses(403, 404, 409))
    def patch(id: str, body: Patch, request: Request) -> Review:
        """Apply group decisions and CUSTOM code point selections [start,end) atomically."""
        return app.state.store.patch(request.scope["owner"], id, body)

    @api.post("/dehydrate", responses=responses(404, 409))
    def dehydrate(body: Approval, request: Request) -> Final:
        """Approve the current preview. Only finalized text can be forwarded."""
        return app.state.store.approve(request.scope["owner"], body)

    @api.post("/rehydrate", responses=responses(404, 409))
    def rehydrate(body: Reply, request: Request) -> Restored:
        """Restore one simulated reply or retry it exactly."""
        return app.state.store.reply(request.scope["owner"], body)

    @api.delete("/sessions/{id}", status_code=204, responses=responses(404))
    def delete(id: str, request: Request):
        app.state.store.delete(request.scope["owner"], id)
        return Response(status_code=204)

    app.include_router(api)
    return app


app = create_app()

if __name__ == "__main__":
    import sys

    import uvicorn

    logging.disable(logging.CRITICAL)
    warnings.filterwarnings("ignore")
    uvicorn.run(
        app,
        host="0.0.0.0" if "--container" in sys.argv else "127.0.0.1",
        port=8000,
        workers=1,
        access_log=False,
        log_config=None,
    )
