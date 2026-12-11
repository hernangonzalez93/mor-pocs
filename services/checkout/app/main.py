import contextlib
import logging
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from . import api
from .audit import current_actor, register_audit
from .db import Base, SessionLocal, engine, ensure_columns
from .models import AuditLog
from .seed import backfill, seed

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
STATIC = Path(__file__).parent / "static"

register_audit(AuditLog)


@contextlib.asynccontextmanager
async def lifespan(_app: FastAPI):
    Base.metadata.create_all(engine)
    ensure_columns("country_checkout_configs", {"delivery_min_days": "INTEGER", "delivery_max_days": "INTEGER"})
    with SessionLocal() as db:
        seed(db)
        backfill(db)
    yield


app = FastAPI(
    title="MoR · POC 2 Checkout",
    description=(
        "Checkout multi-país del Merchant of Record. Integraciones: API REST, hosted page (redirect), "
        "iframe embebido, widget JS (/sdk/mor-checkout.js) y MCP (servicio checkout-mcp)."
    ),
    version="0.1.0",
    lifespan=lifespan,
)
# El control fino de orígenes se hace con allowed_origins de cada merchant (publishable key).
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


@app.middleware("http")
async def actor_middleware(request: Request, call_next):
    auth = request.headers.get("Authorization", "")
    who = request.headers.get("X-Actor") or (
        "merchant:secret-key" if "sk_" in auth else "merchant:publishable-key" if "pk_" in auth else "buyer")
    token = current_actor.set(who[:100])
    try:
        response = await call_next(request)
    finally:
        current_actor.reset(token)
    if request.url.path.startswith("/c/"):
        # La página de checkout se puede embeber (iframe). En producción: frame-ancestors con allowed_origins.
        response.headers["Content-Security-Policy"] = "frame-ancestors *"
    return response


app.include_router(api.router)
app.mount("/static", StaticFiles(directory=STATIC), name="static")
app.mount("/sdk", StaticFiles(directory=STATIC / "sdk"), name="sdk")


@app.get("/health", include_in_schema=False)
def health() -> dict:
    return {"status": "ok"}


@app.get("/", include_in_schema=False)
def root() -> RedirectResponse:
    return RedirectResponse("/admin")


@app.get("/c/{session_id}", include_in_schema=False)
def checkout_page(session_id: str) -> FileResponse:
    """Hosted checkout (redirect) y, con ?embed=1, la versión para iframe/widget."""
    return FileResponse(STATIC / "checkout.html")


@app.get("/admin", include_in_schema=False)
def admin() -> FileResponse:
    return FileResponse(STATIC / "admin.html")
