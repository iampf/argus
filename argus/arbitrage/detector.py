"""
Arbitrage detection loop.

On every scan cycle the detector:
  1. Takes a snapshot of the shared PriceBook.
  2. For every symbol that has prices from ≥ 2 exchanges, tries every
     ordered pair (buy_exchange, sell_exchange).
  3. Calls the calculator to get the net spread.
  4. Records any opportunity whose net spread ≥ configured threshold.
"""
from __future__ import annotations

import asyncio
import logging
from itertools import permutations
from typing import TYPE_CHECKING

from argus.arbitrage.calculator import calculate_net_spread
from argus.arbitrage.models import Opportunity

if TYPE_CHECKING:
    from argus.config import AppConfig
    from argus.exchanges.manager import PriceBook
    from argus.storage.repository import OpportunityRepository

logger = logging.getLogger(__name__)


class ArbitrageDetector:
    """
    Runs continuously in its own asyncio task, scanning the price book and
    persisting any opportunities that exceed the configured threshold.
    """

    def __init__(
        self,
        config: AppConfig,
        price_book: PriceBook,
        repository: OpportunityRepository,
    ) -> None:
        self.config     = config
        self.price_book = price_book
        self.repository = repository
        self._session_count: int = 0   # opportunities found since process start

    # ── Public ────────────────────────────────────────────────────────────────

    async def run(self, interval: float = 0.5) -> None:
        """Main detection loop — scans every *interval* seconds."""
        logger.info(
            "Detector started  (threshold=%.4f%%, interval=%.2fs)",
            self.config.arbitrage_threshold_pct, interval,
        )
        while True:
            try:
                await self._scan()
                await asyncio.sleep(interval)
            except asyncio.CancelledError:
                logger.info(
                    "Detector stopped. Opportunities found this session: %d",
                    self._session_count,
                )
                raise
            except Exception as exc:  # noqa: BLE001
                logger.exception("Unexpected detector error: %s", exc)
                await asyncio.sleep(1)

    # ── Internals ─────────────────────────────────────────────────────────────

    async def _scan(self) -> None:
        snapshot = self.price_book.snapshot()
        found: list[Opportunity] = []

        for symbol, exchange_data in snapshot.items():
            if len(exchange_data) < 2:
                continue  # need at least two exchange prices to compare

            for buy_ex, sell_ex in permutations(exchange_data.keys(), 2):
                buy_data  = exchange_data[buy_ex]
                sell_data = exchange_data[sell_ex]

                opp = calculate_net_spread(
                    symbol=symbol,
                    buy_exchange=buy_ex,
                    sell_exchange=sell_ex,
                    buy_ask=buy_data["ask"],
                    sell_bid=sell_data["bid"],
                    buy_fees=self.config.exchange_fees[buy_ex],
                    sell_fees=self.config.exchange_fees[sell_ex],
                )

                if opp and opp.net_spread_pct >= self.config.arbitrage_threshold_pct:
                    found.append(opp)

        if found:
            self._session_count += len(found)
            logger.info(
                "⚡ %d opportunit%s detected  (session total: %d)",
                len(found),
                "y" if len(found) == 1 else "ies",
                self._session_count,
            )
            for opp in found:
                logger.info("   %s", opp)
            await self.repository.save_many(found)
