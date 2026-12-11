"""Tracking automático del catálogo del merchant.

Tres disparadores llevan al mismo proceso (sync_merchant):
  - schedule: el scheduler revisa cada N segundos qué merchants "tocan" (polling)
  - webhook:  el merchant nos avisa que algo cambió (push)
  - manual:   botón "Sincronizar ahora" del admin
Los cambios quedan en audit_log automáticamente y el resumen en sync_runs.
"""
from __future__ import annotations

import asyncio
import logging
import threading
from datetime import timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..audit import current_actor, jsonable
from ..config import settings
from ..db import SessionLocal, utcnow
from ..fx import refresh_rates
from ..models import Merchant, Product, SyncRun
from .adapters import get_adapter

log = logging.getLogger("pricing.sync")
_sync_lock = threading.Lock()
_last_fx_refresh = None


def _changed(a, b) -> bool:
    if isinstance(a, Decimal) or isinstance(b, Decimal):
        return Decimal(str(a)) != Decimal(str(b))
    return a != b


def sync_merchant(db: Session, merchant_id: str, trigger: str) -> SyncRun:
    with _sync_lock:
        merchant = db.get(Merchant, merchant_id)
        if merchant is None:
            raise ValueError(f"Merchant {merchant_id} no existe")
        run = SyncRun(merchant_id=merchant.id, trigger=trigger, status="running", started_at=utcnow())
        db.add(run)
        db.commit()
        token = current_actor.set(f"system:catalog-sync({trigger})")
        try:
            items = get_adapter(merchant.catalog_adapter).fetch(merchant.catalog_url)
            existing = {p.sku: p for p in db.scalars(select(Product).where(Product.merchant_id == merchant.id))}
            now = utcnow()
            summary = {"items_read": len(items), "created": [], "price_changes": [],
                       "updated": [], "deactivated": [], "reactivated": []}
            seen = set()
            for it in items:
                seen.add(it.sku)
                p = existing.get(it.sku)
                if p is None:
                    db.add(Product(merchant_id=merchant.id, sku=it.sku, name=it.name, description=it.description,
                                   category=it.category, image_url=it.image_url, base_price=it.price,
                                   currency=it.currency, active=it.available, last_seen_at=now))
                    summary["created"].append(it.sku)
                    continue
                if _changed(p.base_price, it.price):
                    summary["price_changes"].append({"sku": it.sku, "old": jsonable(p.base_price),
                                                     "new": jsonable(it.price)})
                    p.base_price = it.price
                fields = {"name": it.name, "description": it.description, "category": it.category,
                          "image_url": it.image_url, "currency": it.currency}
                changed_fields = [k for k, v in fields.items() if _changed(getattr(p, k), v)]
                for k in changed_fields:
                    setattr(p, k, fields[k])
                if changed_fields:
                    summary["updated"].append({"sku": it.sku, "fields": changed_fields})
                if p.active != it.available:
                    summary["reactivated" if it.available else "deactivated"].append(it.sku)
                    p.active = it.available
                p.last_seen_at = now
            for sku, p in existing.items():
                if sku not in seen and p.active:
                    p.active = False
                    summary["deactivated"].append(sku)
            merchant.last_sync_at = now
            merchant.last_sync_status = "ok"
            run.status = "success"
            run.finished_at = utcnow()
            run.summary = summary
            db.commit()
        except Exception as exc:  # noqa: BLE001 - registrar cualquier fallo del origen
            db.rollback()
            log.warning("Sync %s falló: %s", merchant_id, exc)
            run = db.get(SyncRun, run.id)
            merchant = db.get(Merchant, merchant_id)
            run.status = "error"
            run.finished_at = utcnow()
            run.summary = {"error": str(exc)[:500]}
            merchant.last_sync_at = utcnow()
            merchant.last_sync_status = f"error: {str(exc)[:200]}"
            db.commit()
        finally:
            current_actor.reset(token)
        return run


def run_in_background(merchant_id: str, trigger: str) -> None:
    def _job() -> None:
        with SessionLocal() as db:
            sync_merchant(db, merchant_id, trigger)

    threading.Thread(target=_job, daemon=True).start()


def run_due_jobs() -> None:
    global _last_fx_refresh
    now = utcnow()
    with SessionLocal() as db:
        due = [
            m.id for m in db.scalars(select(Merchant).where(Merchant.sync_enabled.is_(True)))
            if m.last_sync_at is None or now - m.last_sync_at >= timedelta(seconds=m.sync_interval_seconds)
        ]
        for merchant_id in due:
            sync_merchant(db, merchant_id, "schedule")
        if settings.fx_provider != "static" and (
            _last_fx_refresh is None or now - _last_fx_refresh >= timedelta(minutes=settings.fx_refresh_minutes)
        ):
            _last_fx_refresh = now
            try:
                refresh_rates(db, settings.fx_provider)
            except Exception as exc:  # noqa: BLE001
                log.warning("Refresh FX falló: %s", exc)


async def scheduler_loop() -> None:
    while True:
        try:
            await asyncio.to_thread(run_due_jobs)
        except Exception:  # noqa: BLE001
            log.exception("Error en el scheduler")
        await asyncio.sleep(settings.scheduler_tick_seconds)
