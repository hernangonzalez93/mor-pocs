from collections.abc import Iterator
from datetime import datetime, timezone

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from .config import settings

engine = create_engine(settings.database_url, pool_pre_ping=True)
SessionLocal = sessionmaker(engine, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


def ensure_columns(table: str, columns: dict[str, str]) -> list[str]:
    """Migración mínima para el POC: agrega columnas nuevas a tablas ya existentes.
    (En producción esto se haría con Alembic.)"""
    from sqlalchemy import inspect, text

    existing = {c["name"] for c in inspect(engine).get_columns(table)}
    added = []
    with engine.begin() as conn:
        for name, ddl in columns.items():
            if name not in existing:
                conn.execute(text(f'ALTER TABLE {table} ADD COLUMN {name} {ddl}'))
                added.append(name)
    return added


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def get_db() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
