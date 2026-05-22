"""
Database engine + session factory.

Responsibilities:
  • Create the async SQLAlchemy engine from DATABASE_URL.
  • Run ``create_all`` at startup (idempotent — safe to call on every launch).
  • Attempt to convert ``price_snapshots`` to a TimescaleDB hypertable
    (falls back gracefully if TimescaleDB is not installed or the table
    is already a hypertable).
"""
from __future__ import annotations

import logging

import sqlalchemy
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from argus.storage.models import Base

logger = logging.getLogger(__name__)

# ─── TimescaleDB hypertable creation (idempotent) ────────────────────────────
_HYPERTABLE_SQL = """
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM   timescaledb_information.hypertables
        WHERE  hypertable_name = 'price_snapshots'
    ) THEN
        PERFORM create_hypertable('price_snapshots', 'ts');
        RAISE NOTICE 'price_snapshots converted to hypertable';
    END IF;
END $$;
"""


class Database:
    """Thin wrapper around the async SQLAlchemy engine."""

    def __init__(self, database_url: str) -> None:
        self._engine: AsyncEngine = create_async_engine(
            database_url,
            pool_size=5,
            max_overflow=10,
            echo=False,
        )
        self.session_factory: async_sessionmaker[AsyncSession] = async_sessionmaker(
            bind=self._engine,
            expire_on_commit=False,
            class_=AsyncSession,
        )

    async def init(self) -> None:
        """Create all tables and configure the TimescaleDB hypertable."""
        async with self._engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        logger.info("Database tables verified / created.")

        # TimescaleDB hypertable (non-fatal if extension is absent)
        async with self._engine.connect() as conn:
            try:
                await conn.execute(sqlalchemy.text(_HYPERTABLE_SQL))
                await conn.commit()
                logger.info("TimescaleDB hypertable configuration applied.")
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "Could not configure TimescaleDB hypertable (non-fatal): %s", exc
                )

    async def close(self) -> None:
        await self._engine.dispose()
        logger.info("Database connection pool closed.")
