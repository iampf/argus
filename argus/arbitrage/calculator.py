"""
Spread / profit calculation for a single buy→sell arbitrage leg.

Net P&L model
─────────────
  gross_spread  = (sell_bid - buy_ask) / buy_ask × 100
  total_fees    = buy_taker_fee_pct + sell_maker_fee_pct
  net_spread    = gross_spread - total_fees

Assumptions:
  • We pay the *taker* fee on the buy side (we take liquidity with a market order).
  • We pay the *maker* fee on the sell side (we post a limit order to close the leg).
  • Transfer / withdrawal fees and slippage are NOT modelled here.
"""
from __future__ import annotations

from argus.arbitrage.models import Opportunity
from argus.config import ExchangeFees


def calculate_net_spread(
    symbol: str,
    buy_exchange: str,
    sell_exchange: str,
    buy_ask: float,
    sell_bid: float,
    buy_fees: ExchangeFees,
    sell_fees: ExchangeFees,
) -> Opportunity | None:
    """
    Compute the gross and net spread between two exchanges.

    Returns ``None`` if either price is non-positive (stale / missing data).
    """
    if buy_ask <= 0 or sell_bid <= 0:
        return None

    gross_spread_pct = (sell_bid - buy_ask) / buy_ask * 100
    buy_fee_pct      = buy_fees.taker  * 100   # e.g. 0.001 → 0.1
    sell_fee_pct     = sell_fees.maker * 100   # e.g. 0.0008 → 0.08
    net_spread_pct   = gross_spread_pct - buy_fee_pct - sell_fee_pct

    return Opportunity(
        symbol=symbol,
        buy_exchange=buy_exchange,
        sell_exchange=sell_exchange,
        buy_price=buy_ask,
        sell_price=sell_bid,
        gross_spread_pct=gross_spread_pct,
        net_spread_pct=net_spread_pct,
        buy_fee_pct=buy_fee_pct,
        sell_fee_pct=sell_fee_pct,
    )
