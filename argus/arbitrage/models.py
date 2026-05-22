"""Data model for a detected arbitrage opportunity."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone


@dataclass
class Opportunity:
    """
    A single cross-exchange arbitrage opportunity detected at a point in time.

    Arbitrage direction:
        Buy  on ``buy_exchange``  at ``buy_price``  (taker — takes liquidity)
        Sell on ``sell_exchange`` at ``sell_price`` (maker — provides liquidity)
    """

    symbol:          str    # Unified CCXT pair, e.g. "BTC/USDT"
    buy_exchange:    str    # Exchange to buy on  (lower ask)
    sell_exchange:   str    # Exchange to sell on (higher bid)
    buy_price:       float  # Best ask on buy_exchange
    sell_price:      float  # Best bid on sell_exchange
    gross_spread_pct: float  # (sell_price - buy_price) / buy_price × 100
    net_spread_pct:  float  # gross_spread_pct minus total fees
    buy_fee_pct:     float  # Taker fee on buy_exchange (%)
    sell_fee_pct:    float  # Maker fee on sell_exchange (%)
    detected_at: datetime = field(
        default_factory=lambda: datetime.now(timezone.utc)
    )

    def __str__(self) -> str:
        return (
            f"[{self.symbol}] "
            f"BUY  {self.buy_exchange:<12} @ {self.buy_price:>14.6f}  "
            f"SELL {self.sell_exchange:<12} @ {self.sell_price:>14.6f}  "
            f"gross={self.gross_spread_pct:+.4f}%  net={self.net_spread_pct:+.4f}%"
        )
