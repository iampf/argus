"""
Real-time price dashboard — periodically prints a formatted comparison table
of all exchanges × symbols to stdout.

Sample output:

┌──────────────────────────── LIVE PRICES  2026-04-15 08:12:30 UTC ─────────────────────────────────────────────────┐
│ Symbol       │       binance bid / ask       │         okx bid / ask         │      poloniex bid / ask       │       spread │          best route │
├──────────────┼───────────────────────────────┼───────────────────────────────┼───────────────────────────────┼──────────────┼─────────────────────┤
│ BTC/USDT     │   84,520.10  /   84,521.30    │   84,519.80  /   84,522.00    │   84,518.50  /   84,523.00    │     +0.0024% │  poloniex→binance   │
│ ETH/USDT     │    1,612.40  /    1,612.80    │    1,612.20  /    1,613.00    │    1,611.90  /    1,613.50    │     +0.0310% │  poloniex→binance   │
└──────────────┴───────────────────────────────┴───────────────────────────────┴───────────────────────────────┴──────────────┴─────────────────────┘
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from itertools import permutations
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from argus.config import AppConfig
    from argus.exchanges.manager import PriceBook

logger = logging.getLogger(__name__)


# ─── Formatting helpers ───────────────────────────────────────────────────────

def _fmt_price(price: float) -> str:
    """Format a price with thousand separators, adapting decimal places to magnitude."""
    if price >= 1_000:
        return f"{price:>13,.2f}"
    elif price >= 1:
        return f"{price:>13,.4f}"
    else:
        return f"{price:>13,.6f}"


def _best_gross_spread(ex_data: dict[str, dict[str, float]]) -> float | None:
    """Return the best gross spread % across all (buy, sell) exchange permutations."""
    if len(ex_data) < 2:
        return None
    best: float | None = None
    for buy_ex, sell_ex in permutations(ex_data.keys(), 2):
        ask = ex_data[buy_ex]["ask"]
        bid = ex_data[sell_ex]["bid"]
        if ask > 0:
            spread = (bid - ask) / ask * 100
            if best is None or spread > best:
                best = spread
    return best


def _best_route(ex_data: dict[str, dict[str, float]]) -> tuple[str, str] | None:
    """Return (buy_exchange, sell_exchange) for the highest gross spread."""
    if len(ex_data) < 2:
        return None
    best_spread: float | None = None
    best_pair: tuple[str, str] | None = None
    for buy_ex, sell_ex in permutations(ex_data.keys(), 2):
        ask = ex_data[buy_ex]["ask"]
        bid = ex_data[sell_ex]["bid"]
        if ask > 0:
            spread = (bid - ask) / ask * 100
            if best_spread is None or spread > best_spread:
                best_spread = spread
                best_pair = (buy_ex, sell_ex)
    return best_pair


# ─── Table builder ────────────────────────────────────────────────────────────

def build_table(
    snapshot: dict[str, dict[str, dict[str, float]]],
    exchange_ids: list[str],
) -> str:
    """Render a full price-comparison table from a PriceBook snapshot."""
    if not snapshot:
        return "  (waiting for price data…)"

    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")

    # Column widths
    sym_w    = 12   # symbol column
    ex_w     = 27   # per-exchange bid/ask column  "  13,000.12  /  13,001.34 "
    spread_w = 12   # "+0.0310%"
    route_w  = 21   # "poloniex→binance"

    lines: list[str] = []

    # ── Title bar ─────────────────────────────────────────────────────────
    n_ex  = len(exchange_ids)
    inner = (sym_w + 2) + n_ex * (ex_w + 3) + (spread_w + 3) + (route_w + 3)
    title = f" LIVE PRICES  {now} "
    pad   = max(inner - len(title), 0)
    lines.append(f"┌{'─' * (pad // 2)}{title}{'─' * (pad - pad // 2)}┐")

    # ── Header row ────────────────────────────────────────────────────────
    hdr = f"│ {'Symbol':<{sym_w}}"
    for ex_id in exchange_ids:
        label = f"{ex_id} bid / ask"
        hdr += f" │ {label:^{ex_w}}"
    hdr += f" │ {'spread':^{spread_w}}"
    hdr += f" │ {'best route':^{route_w}} │"
    lines.append(hdr)

    # ── Separator ─────────────────────────────────────────────────────────
    sep = f"├{'─' * (sym_w + 2)}"
    for _ in exchange_ids:
        sep += f"┼{'─' * (ex_w + 2)}"
    sep += f"┼{'─' * (spread_w + 2)}┼{'─' * (route_w + 2)}┤"
    lines.append(sep)

    # ── Data rows ─────────────────────────────────────────────────────────
    for symbol in sorted(snapshot.keys()):
        ex_data = snapshot[symbol]
        row = f"│ {symbol:<{sym_w}}"

        for ex_id in exchange_ids:
            if ex_id in ex_data:
                bid  = ex_data[ex_id]["bid"]
                ask  = ex_data[ex_id]["ask"]
                cell = f"{_fmt_price(bid)} / {_fmt_price(ask)}"
            else:
                cell = "—"
            row += f" │ {cell:^{ex_w}}"

        spread = _best_gross_spread(ex_data)
        spread_str = f"{spread:+.4f}%" if spread is not None else "—"
        row += f" │ {spread_str:>{spread_w}}"

        route = _best_route(ex_data)
        route_str = f"{route[0]}→{route[1]}" if route else "—"
        row += f" │ {route_str:^{route_w}} │"

        lines.append(row)

    # ── Bottom border ─────────────────────────────────────────────────────
    bot = f"└{'─' * (sym_w + 2)}"
    for _ in exchange_ids:
        bot += f"┴{'─' * (ex_w + 2)}"
    bot += f"┴{'─' * (spread_w + 2)}┴{'─' * (route_w + 2)}┘"
    lines.append(bot)

    return "\n".join(lines)


# ─── Async task ───────────────────────────────────────────────────────────────

async def price_dashboard_task(
    config: AppConfig,
    price_book: PriceBook,
    interval: float = 5.0,
) -> None:
    """
    Async task that prints a live price-comparison table every *interval* seconds.

    Prints directly to stdout (bypassing the logger prefix) so the table
    renders cleanly in Docker logs.
    """
    logger.info("Price dashboard started  (refresh every %.0fs)", interval)
    await asyncio.sleep(3)  # let watchers populate initial data

    while True:
        try:
            snapshot = price_book.snapshot()
            # Only include symbols that have data from ≥2 exchanges;
            # this avoids printing rows full of '—' and reduces log volume.
            filtered = {
                sym: ex_data
                for sym, ex_data in snapshot.items()
                if len(ex_data) >= 2
            }
            table = build_table(filtered, config.exchange_ids)
            print(f"\n{table}\n", flush=True)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            logger.error("Dashboard error: %s", exc)
        await asyncio.sleep(interval)
