"""
Unit tests for argus.arbitrage.calculator and argus.arbitrage.detector.
"""
import pytest
from datetime import datetime, timezone

from argus.arbitrage.calculator import calculate_net_spread
from argus.arbitrage.models import Opportunity
from argus.config import ExchangeFees


BINANCE_FEES  = ExchangeFees(maker=0.001,   taker=0.001)
OKX_FEES      = ExchangeFees(maker=0.0008,  taker=0.001)
POLONIEX_FEES = ExchangeFees(maker=0.00145, taker=0.00145)


class TestCalculateNetSpread:
    def test_profitable_opportunity(self):
        """A clearly profitable spread should produce a positive net_spread_pct."""
        opp = calculate_net_spread(
            symbol="BTC/USDT",
            buy_exchange="poloniex",
            sell_exchange="okx",
            buy_ask=43_000.00,
            sell_bid=43_250.00,   # 0.581% gross spread
            buy_fees=POLONIEX_FEES,
            sell_fees=OKX_FEES,
        )
        assert opp is not None
        assert isinstance(opp, Opportunity)
        assert opp.gross_spread_pct == pytest.approx((43_250 - 43_000) / 43_000 * 100, rel=1e-6)
        # net = gross - poloniex_taker(0.145%) - okx_maker(0.08%) = ~0.356%
        assert opp.net_spread_pct == pytest.approx(
            opp.gross_spread_pct - POLONIEX_FEES.taker * 100 - OKX_FEES.maker * 100,
            rel=1e-6,
        )
        assert opp.net_spread_pct > 0

    def test_unprofitable_after_fees(self):
        """A tiny gross spread eaten by fees should result in negative net_spread_pct."""
        opp = calculate_net_spread(
            symbol="ETH/USDT",
            buy_exchange="binance",
            sell_exchange="poloniex",
            buy_ask=2_000.00,
            sell_bid=2_002.00,   # 0.1% gross
            buy_fees=BINANCE_FEES,
            sell_fees=POLONIEX_FEES,
        )
        assert opp is not None
        # gross=0.1%, fees = 0.1+0.145 = 0.245% → net < 0
        assert opp.net_spread_pct < 0

    def test_zero_buy_ask_returns_none(self):
        opp = calculate_net_spread(
            symbol="BTC/USDT",
            buy_exchange="binance",
            sell_exchange="okx",
            buy_ask=0.0,
            sell_bid=43_000.0,
            buy_fees=BINANCE_FEES,
            sell_fees=OKX_FEES,
        )
        assert opp is None

    def test_zero_sell_bid_returns_none(self):
        opp = calculate_net_spread(
            symbol="BTC/USDT",
            buy_exchange="binance",
            sell_exchange="okx",
            buy_ask=43_000.0,
            sell_bid=0.0,
            buy_fees=BINANCE_FEES,
            sell_fees=OKX_FEES,
        )
        assert opp is None

    def test_negative_spread(self):
        """sell_bid < buy_ask → negative gross AND negative net."""
        opp = calculate_net_spread(
            symbol="SOL/USDT",
            buy_exchange="binance",
            sell_exchange="okx",
            buy_ask=100.0,
            sell_bid=99.0,
            buy_fees=BINANCE_FEES,
            sell_fees=OKX_FEES,
        )
        assert opp is not None
        assert opp.gross_spread_pct < 0
        assert opp.net_spread_pct < 0

    def test_opportunity_fields(self):
        """Verify all Opportunity fields are populated correctly."""
        opp = calculate_net_spread(
            symbol="XRP/USDT",
            buy_exchange="okx",
            sell_exchange="binance",
            buy_ask=0.50,
            sell_bid=0.51,
            buy_fees=OKX_FEES,
            sell_fees=BINANCE_FEES,
        )
        assert opp is not None
        assert opp.symbol        == "XRP/USDT"
        assert opp.buy_exchange  == "okx"
        assert opp.sell_exchange == "binance"
        assert opp.buy_price     == 0.50
        assert opp.sell_price    == 0.51
        assert opp.buy_fee_pct   == pytest.approx(OKX_FEES.taker  * 100)
        assert opp.sell_fee_pct  == pytest.approx(BINANCE_FEES.maker * 100)
        assert isinstance(opp.detected_at, datetime)
        assert opp.detected_at.tzinfo == timezone.utc
