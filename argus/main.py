"""Application entry point — wires all components and manages the async lifecycle."""
from __future__ import annotations

import asyncio
import logging
import signal
import sys
from datetime import datetime, timezone

from argus.config import config
from argus.exchanges.manager import ExchangeManager
from argus.arbitrage.detector import ArbitrageDetector
from argus.storage.database import Database
from argus.storage.repository import OpportunityRepository, PriceSnapshotRepository
from argus.dashboard import price_dashboard_task


def _setup_logging() -> None:
    logging.basicConfig(
        level=getattr(logging, config.log_level.upper(), logging.INFO),
        format="%(asctime)s  %(levelname)-8s  %(name)-30s  %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        stream=sys.stdout,
    )


# ─── Background tasks ─────────────────────────────────────────────────────────

async def _stats_reporter(opp_repo: OpportunityRepository, interval: int = 60) -> None:
    """Periodically log cumulative opportunity statistics to stdout."""
    logger = logging.getLogger("argus.stats")
    while True:
        await asyncio.sleep(interval)
        try:
            total = await opp_repo.count_total()
            by_symbol = await opp_repo.count_by_symbol()
            by_pair = await opp_repo.count_by_exchange_pair()

            logger.info("─" * 55)
            logger.info("ARBITRAGE OPPORTUNITY STATS  (total: %d)", total)
            if by_symbol:
                logger.info("  By symbol:")
                for sym, cnt in by_symbol.items():
                    logger.info("    %-15s  %4d", sym, cnt)
            if by_pair:
                logger.info("  By route (buy → sell):")
                for (buy_ex, sell_ex), cnt in by_pair.items():
                    logger.info("    %-12s → %-12s  %4d", buy_ex, sell_ex, cnt)
            logger.info("─" * 55)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.error("Stats reporter error: %s", e)


async def _snapshot_sampler(
    exchange_manager: ExchangeManager,
    snap_repo: PriceSnapshotRepository,
    interval: int = 60,
) -> None:
    """Periodically persist a price snapshot to the price_snapshots table."""
    logger = logging.getLogger("argus.sampler")
    while True:
        await asyncio.sleep(interval)
        try:
            snapshot = exchange_manager.price_book.snapshot()
            if snapshot:
                now = datetime.now(timezone.utc)
                saved = await snap_repo.save_snapshot(snapshot, now)
                logger.debug("Saved %d price snapshot rows", saved)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.error("Snapshot sampler error: %s", e)


# ─── Main ─────────────────────────────────────────────────────────────────────

async def main() -> None:
    _setup_logging()
    logger = logging.getLogger("argus.main")

    logger.info("╔══════════════════════════════════════╗")
    logger.info("║   Argus Arbitrage Monitor  v0.1.0    ║")
    logger.info("╚══════════════════════════════════════╝")
    logger.info("Exchanges  : %s", ", ".join(config.exchange_ids))
    logger.info("Threshold  : %.4f%% net profit", config.arbitrage_threshold_pct)
    logger.info("Symbols    : %s", ", ".join(config.symbols))

    # ── Database ──────────────────────────────────────────────────────────────
    db = Database(config.database_url)
    await db.init()
    opp_repo  = OpportunityRepository(db)
    snap_repo = PriceSnapshotRepository(db)

    # ── Exchange WebSocket connections ────────────────────────────────────────
    exchange_manager = ExchangeManager(config)

    # ── Arbitrage detector ────────────────────────────────────────────────────
    detector = ArbitrageDetector(config, exchange_manager.price_book, opp_repo)

    # ── Graceful shutdown plumbing ────────────────────────────────────────────
    loop = asyncio.get_running_loop()
    shutdown_event = asyncio.Event()

    def _handle_signal() -> None:
        logger.info("Shutdown signal received")
        shutdown_event.set()

    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, _handle_signal)

    # ── Launch all tasks ──────────────────────────────────────────────────────
    watcher_tasks = await exchange_manager.start()

    background_tasks = [
        asyncio.create_task(detector.run(interval=0.5),               name="detector"),
        asyncio.create_task(_stats_reporter(opp_repo, interval=60),   name="stats-reporter"),
        asyncio.create_task(
            _snapshot_sampler(exchange_manager, snap_repo, config.snapshot_interval),
            name="snapshot-sampler",
        ),
        asyncio.create_task(
            price_dashboard_task(config, exchange_manager.price_book, interval=config.dashboard_interval),
            name="price-dashboard",
        ),
    ]

    all_tasks     = watcher_tasks + background_tasks
    shutdown_task = asyncio.create_task(shutdown_event.wait(), name="shutdown-wait")

    # Wait until a shutdown signal arrives OR any task unexpectedly finishes
    done, _ = await asyncio.wait(
        [shutdown_task, *all_tasks],
        return_when=asyncio.FIRST_COMPLETED,
    )

    # Surface any unexpected task failures
    for task in done:
        if task.get_name() != "shutdown-wait" and not task.cancelled():
            exc = task.exception()
            if exc:
                logger.error("Task '%s' crashed: %s", task.get_name(), exc, exc_info=exc)

    # ── Shutdown sequence ─────────────────────────────────────────────────────
    logger.info("Shutting down gracefully…")

    for task in all_tasks:
        task.cancel()
    if not shutdown_task.done():
        shutdown_task.cancel()

    await asyncio.gather(*all_tasks, shutdown_task, return_exceptions=True)
    await exchange_manager.close()
    await db.close()

    logger.info("Argus stopped cleanly. Goodbye!")


if __name__ == "__main__":
    asyncio.run(main())
