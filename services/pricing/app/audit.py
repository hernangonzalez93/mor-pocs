"""Registro general de cambios (audit log) automático.

Se engancha al evento "after_flush" de SQLAlchemy: cada vez que se guarda cualquier
entidad, compara valores antiguos y nuevos y escribe una fila en audit_log dentro de
la misma transacción. Así ningún endpoint ni proceso (sync, FX, admin) puede olvidar
registrar un cambio. El "actor" se toma de un contextvar (cabecera X-Actor o el
nombre del proceso automático).
"""
from __future__ import annotations

import contextvars
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy import event, insert, inspect
from sqlalchemy.orm import Session

current_actor: contextvars.ContextVar[str] = contextvars.ContextVar("current_actor", default="system")


def jsonable(value: Any) -> Any:
    if isinstance(value, Decimal):
        return format(value.normalize(), "f")
    if isinstance(value, datetime):
        return value.isoformat()
    return value


def _same(a: Any, b: Any) -> bool:
    if isinstance(a, Decimal) or isinstance(b, Decimal):
        try:
            return Decimal(str(a)) == Decimal(str(b))
        except Exception:  # noqa: BLE001
            return False
    return a == b


def register_audit(audit_model: type) -> None:
    table = audit_model.__table__

    @event.listens_for(Session, "after_flush")
    def _after_flush(session: Session, _ctx: Any) -> None:
        now = datetime.now(timezone.utc)
        rows = []
        pending = (
            [(o, "create") for o in session.new]
            + [(o, "update") for o in session.dirty]
            + [(o, "delete") for o in session.deleted]
        )
        for obj, action in pending:
            if isinstance(obj, audit_model) or not getattr(obj, "__audited__", True):
                continue
            state = inspect(obj)
            exclude = getattr(obj, "__audit_exclude__", set())
            changes: dict[str, list] = {}
            for attr in state.mapper.column_attrs:
                key = attr.key
                if key in exclude:
                    continue
                if action == "create":
                    value = getattr(obj, key)
                    if value is not None:
                        changes[key] = [None, jsonable(value)]
                elif action == "delete":
                    changes[key] = [jsonable(state.dict.get(key)), None]
                else:
                    hist = state.attrs[key].history
                    if not hist.has_changes():
                        continue
                    old = hist.deleted[0] if hist.deleted else None
                    new = hist.added[0] if hist.added else None
                    if not _same(old, new):
                        changes[key] = [jsonable(old), jsonable(new)]
            if action == "update" and not changes:
                continue
            pk = state.mapper.primary_key_from_instance(obj)
            rows.append({
                "at": now,
                "actor": current_actor.get(),
                "entity": obj.__tablename__,
                "entity_id": ":".join(str(v) for v in pk if v is not None) or None,
                "action": action,
                "changes": changes,
            })
        if rows:
            session.connection().execute(insert(table), rows)
