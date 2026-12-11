import asyncio
import contextlib
import logging
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from . import api_admin, api_public
from .audit import current_actor, register_audit
from .catalog.sync import scheduler_loop
from .db import Base, SessionLocal, engine, ensure_columns
from .models import AuditLog
from .seed import backfill, seed

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
STATIC = Path(__file__).parent / "static"

register_audit(AuditLog)


@contextlib.asynccontextmanager
async def lifespan(_app: FastAPI):
    Base.metadata.create_all(engine)
    ensure_columns("countries", {"price_ending": "VARCHAR(10)"})
    with SessionLocal() as db:
        seed(db)
        backfill(db)
    task = asyncio.create_task(scheduler_loop())
    yield
    task.cancel()


app = FastAPI(
    title="MoR · POC 1 Pricing",
    description="Precios por país con FX, aranceles, impuestos, fees, promociones, tracking de catálogo y auditoría.",
    version="0.1.0",
    lifespan=lifespan,
)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


@app.middleware("http")
async def actor_middleware(request: Request, call_next):
    """Quién hace el cambio: cabecera X-Actor (el admin la envía) o 'api' por defecto."""
    token = current_actor.set(request.headers.get("X-Actor", "api")[:100])
    try:
        return await call_next(request)
    finally:
        current_actor.reset(token)


app.include_router(api_public.router)
app.include_router(api_admin.router)
app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/health", include_in_schema=False)
def health() -> dict:
    return {"status": "ok"}


@app.get("/", include_in_schema=False)
def root() -> RedirectResponse:
    return RedirectResponse("/store")


@app.get("/store", include_in_schema=False)
def store() -> FileResponse:
    return FileResponse(STATIC / "store.html")


@app.get("/admin", include_in_schema=False)
def admin() -> FileResponse:
    return FileResponse(STATIC / "admin.html")
