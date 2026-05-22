"""Exchange connectivity layer — one async task per (exchange, symbol) pair."""
from __future__ import annotations

import asyncio
import logging
from typing import TYPE_CHECKING

import ccxt.pro as ccxtpro

if TYPE_CHECKING:
    from argus.config import AppConfig

logger = logging.getLogger(__name__)


# ─── Shared in-memory price book ─────────────────────────────────────────────

class PriceBook:
    """
    Asyncio-safe in-memory store for the latest best bid/ask per exchange+symbol.

    Structure::

        {
            "BTC/USDT": {
                "binance":  {"bid": 43000.0, "ask": 43001.0, "ts": 1712345678000},
                "okx":      {"bid": 43002.0, "ask": 43003.0, "ts": 1712345678100},
                "poloniex": {"bid": 42998.0, "ask": 43000.5, "ts": 1712345678050},
            },
            ...
        }

    Since asyncio runs on a single thread, plain dict operations are safe without
    explicit locking — task switches only occur at ``await`` boundaries.
    """

    def __init__(self) -> None:
        self._data: dict[str, dict[str, dict[str, float]]] = {}

    def update(
        self,
        symbol: str,
        exchange_id: str,
        bid: float,
        ask: float,
        ts: float,
    ) -> None:
        """Write (or overwrite) the latest bid/ask for a given symbol+exchange."""
        if symbol not in self._data:
            self._data[symbol] = {}
        self._data[symbol][exchange_id] = {"bid": bid, "ask": ask, "ts": ts}

    def snapshot(self) -> dict[str, dict[str, dict[str, float]]]:
        """
        Return a shallow copy of the current price book.
        The outer dict is new; inner exchange dicts are shared references
        (safe to read, must not be mutated by callers).
        """
        return {symbol: dict(exchanges) for symbol, exchanges in self._data.items()}

    def exchange_count(self, symbol: str) -> int:
        """How many exchanges currently have a price for this symbol."""
        return len(self._data.get(symbol, {}))


# ─── Exchange manager ─────────────────────────────────────────────────────────

class ExchangeManager:
    """
    Creates one ccxt.pro exchange instance per exchange and launches one
    ``watch_ticker`` asyncio task per (exchange, symbol) pair.

    ccxt.pro transparently multiplexes all subscriptions for the same exchange
    over a single underlying WebSocket connection, so spawning many tasks for
    the same exchange does NOT create many connections.
    """

    def __init__(self, config: AppConfig) -> None:
        self.config = config
        self.price_book = PriceBook()
        self._exchanges: dict[str, ccxtpro.Exchange] = {}
        self._tasks: list[asyncio.Task] = []

    # ── Internals ─────────────────────────────────────────────────────────────

    # Exchange-specific option overrides on top of the common defaults.
    _EXCHANGE_OPTIONS: dict[str, dict] = {
        # Bybit's ccxt.pro implementation defaults to linear (perpetual) markets;
        # must explicitly request spot to get spot order books.
        "bybit": {"defaultType": "spot", "type": "spot"},
    }

    # Some exchanges reject limit=5 for watch_order_book; map to their minimum.
    _OB_LIMIT: dict[str, int] = {
        "bybit": 1,   # spot only accepts [1, 50, 200, 1000]
    }
    _DEFAULT_OB_LIMIT = 5

    def _build_exchange(self, exchange_id: str) -> ccxtpro.Exchange:
        cls = getattr(ccxtpro, exchange_id)
        options: dict = {"defaultType": "spot"}
        options.update(self._EXCHANGE_OPTIONS.get(exchange_id, {}))
        return cls({
            "enableRateLimit": True,
            "options": options,
        })

    async def _watch_symbol(self, exchange_id: str, symbol: str) -> None:
        """
        Continuously stream the best bid/ask for *symbol* on *exchange_id*
        via the order book WebSocket channel.

        We use ``watch_order_book`` (limit=5) instead of ``watch_ticker``
        because some exchanges (notably Poloniex) do not populate bid/ask
        fields in their ticker stream — the order book top always has
        reliable bid/ask data on all three exchanges.
        """
        exchange = self._exchanges[exchange_id]
        backoff = 5  # initial reconnect delay in seconds
        ob_limit = self._OB_LIMIT.get(exchange_id, self._DEFAULT_OB_LIMIT)

        while True:
            try:
                ob = await exchange.watch_order_book(symbol, limit=ob_limit)
                bids = ob.get("bids", [])
                asks = ob.get("asks", [])

                if bids and asks:
                    best_bid = float(bids[0][0])
                    best_ask = float(asks[0][0])
                    ts = float(ob.get("timestamp") or 0)

                    if best_bid > 0 and best_ask > 0:
                        self.price_book.update(
                            symbol, exchange_id, best_bid, best_ask, ts
                        )
                        backoff = 5  # reset backoff on successful update

            except ccxtpro.NetworkError as exc:
                logger.warning(
                    "[%s][%s] Network error: %s — reconnecting in %ds",
                    exchange_id, symbol, exc, backoff,
                )
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 60)  # cap at 60s

            except ccxtpro.ExchangeNotAvailable as exc:
                logger.warning(
                    "[%s][%s] Exchange unavailable: %s — retrying in 30s",
                    exchange_id, symbol, exc,
                )
                await asyncio.sleep(30)

            except ccxtpro.ExchangeError as exc:
                logger.error(
                    "[%s][%s] Exchange error: %s — retrying in 15s",
                    exchange_id, symbol, exc,
                )
                await asyncio.sleep(15)

            except asyncio.CancelledError:
                logger.debug("[%s][%s] Watcher cancelled", exchange_id, symbol)
                raise

            except Exception as exc:  # noqa: BLE001
                logger.exception(
                    "[%s][%s] Unexpected error: %s", exchange_id, symbol, exc
                )
                await asyncio.sleep(10)

    async def _resolve_symbols(self) -> list[str]:
        """
        Load markets from every exchange and return only those symbols that are:
        - Listed on ALL configured exchanges as an active spot pair, AND
        - Present in the configured ``SYMBOLS`` list.

        Falls back to the raw configured list if market loading fails.
        """
        market_sets: list[set[str]] = []

        for exchange_id, exchange in self._exchanges.items():
            try:
                markets = await exchange.load_markets()
                active_spot = {
                    symbol
                    for symbol, market in markets.items()
                    if market.get("spot") and market.get("active")
                }
                market_sets.append(active_spot)
                logger.info("[%s] %d active spot markets available", exchange_id, len(active_spot))
            except Exception as exc:  # noqa: BLE001
                logger.error("[%s] Could not load markets: %s", exchange_id, exc)

        configured = set(self.config.symbols)

        if not market_sets:
            logger.warning("Market loading failed for all exchanges — using config symbols as-is")
            return list(configured)

        # Intersection: only pairs available on every exchange
        common_across_all = market_sets[0].intersection(*market_sets[1:])
        resolved = sorted(configured & common_across_all)

        if not resolved:
            logger.warning(
                "Configured symbols %s not found on all exchanges — "
                "falling back to configured list.",
                list(configured),
            )
            return list(configured)

        logger.info(
            "Monitoring %d symbols (intersection of config + all exchanges): %s",
            len(resolved), resolved,
        )
        return resolved

    # ── Public API ────────────────────────────────────────────────────────────

    async def start(self) -> list[asyncio.Task]:
        """
        Load markets, resolve common symbols, and launch one watcher task
        per (exchange, symbol) pair.

        Returns the list of all created tasks so ``main`` can await them.
        """
        for exchange_id in self.config.exchange_ids:
            self._exchanges[exchange_id] = self._build_exchange(exchange_id)

        symbols = await self._resolve_symbols()

        for exchange_id in self.config.exchange_ids:
            for symbol in symbols:
                safe_sym = symbol.replace("/", "_")
                task = asyncio.create_task(
                    self._watch_symbol(exchange_id, symbol),
                    name=f"watcher-{exchange_id}-{safe_sym}",
                )
                self._tasks.append(task)

        logger.info(
            "Launched %d watcher tasks  (%d exchanges × %d symbols)",
            len(self._tasks),
            len(self.config.exchange_ids),
            len(symbols),
        )
        return self._tasks

    async def close(self) -> None:
        """Cancel all watcher tasks and close every exchange WebSocket connection."""
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)

        for exchange_id, exchange in self._exchanges.items():
            try:
                await exchange.close()
                logger.info("[%s] Connection closed", exchange_id)
            except Exception as exc:  # noqa: BLE001
                logger.warning("[%s] Error while closing: %s", exchange_id, exc)
