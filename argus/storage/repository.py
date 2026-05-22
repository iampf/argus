"""
Repository classes for reading/writing persistent data.

``OpportunityRepository``  — write/query arbitrage opportunities.
``PriceSnapshotRepository`` — bulk-insert periodic price snapshots.
"""
from __future__ import annotations

import logging
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import func, select

from argus.arbitrage.models import Opportunity
from argus.storage.models import OpportunityRecord, PriceSnapshot

if TYPE_CHECKING:
    from argus.storage.database import Database

logger = logging.getLogger(__name__)


# ─── Opportunity repository ───────────────────────────────────────────────────

class OpportunityRepository:
    def __init__(self, db: Database) -> None:
        self.db = db

    async def save_many(self, opportunities: list[Opportunity]) -> None:
        """Persist a batch of Opportunity domain objects."""
        if not opportunities:
            return
        async with self.db.session_factory() as session:
            records = [
                OpportunityRecord(
                    detected_at=opp.detected_at,
                    symbol=opp.symbol,
                    buy_exchange=opp.buy_exchange,
                    sell_exchange=opp.sell_exchange,
                    buy_price=opp.buy_price,
                    sell_price=opp.sell_price,
                    gross_spread_pct=opp.gross_spread_pct,
                    net_spread_pct=opp.net_spread_pct,
                    buy_fee_pct=opp.buy_fee_pct,
                    sell_fee_pct=opp.sell_fee_pct,
                )
                for opp in opportunities
            ]
            session.add_all(records)
            await session.commit()
        logger.debug("Saved %d opportunity record(s)", len(records))

    # ── Analytics queries ─────────────────────────────────────────────────────

    async def count_total(self) -> int:
        """Total number of opportunities ever recorded."""
        async with self.db.session_factory() as session:
            result = await session.execute(
                select(func.count()).select_from(OpportunityRecord)
            )
            return result.scalar_one()

    async def count_by_symbol(self) -> dict[str, int]:
        """Opportunity count grouped by trading pair, descending."""
        async with self.db.session_factory() as session:
            result = await session.execute(
                select(OpportunityRecord.symbol, func.count())
                .group_by(OpportunityRecord.symbol)
                .order_by(func.count().desc())
            )
            return {row[0]: row[1] for row in result.fetchall()}

    async def count_by_exchange_pair(self) -> dict[tuple[str, str], int]:
        """Opportunity count grouped by (buy_exchange, sell_exchange), descending."""
        async with self.db.session_factory() as session:
            result = await session.execute(
                select(
                    OpportunityRecord.buy_exchange,
                    OpportunityRecord.sell_exchange,
                    func.count(),
                )
                .group_by(
                    OpportunityRecord.buy_exchange,
                    OpportunityRecord.sell_exchange,
                )
                .order_by(func.count().desc())
            )
            return {(row[0], row[1]): row[2] for row in result.fetchall()}

    async def best_net_spread(self, symbol: str | None = None) -> float | None:
        """Highest net spread (%) ever recorded, optionally filtered by symbol."""
        async with self.db.session_factory() as session:
            q = select(func.max(OpportunityRecord.net_spread_pct))
            if symbol:
                q = q.where(OpportunityRecord.symbol == symbol)
            result = await session.execute(q)
            return result.scalar_one_or_none()


# ─── Price snapshot repository ────────────────────────────────────────────────

class PriceSnapshotRepository:
    def __init__(self, db: Database) -> None:
        self.db = db

    async def save_snapshot(
        self,
        snapshot: dict[str, dict[str, dict[str, float]]],
        ts: datetime,
    ) -> int:
        """
        Persist one price-book snapshot to the database.

        *snapshot* has the shape::

            { symbol: { exchange_id: { "bid": float, "ask": float, "ts": float } } }

        Returns the number of rows inserted.
        """
        records: list[PriceSnapshot] = []
        for symbol, exchange_data in snapshot.items():
            for exchange_id, prices in exchange_data.items():
                records.append(
                    PriceSnapshot(
                        ts=ts,
                        exchange=exchange_id,
                        symbol=symbol,
                        bid=prices["bid"],
                        ask=prices["ask"],
                    )
                )

        if not records:
            return 0

        async with self.db.session_factory() as session:
            session.add_all(records)
            await session.commit()

        return len(records)
