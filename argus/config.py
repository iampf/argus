"""Application configuration — loaded once at import time from environment variables."""
from __future__ import annotations

import os
from dataclasses import dataclass, field

from dotenv import load_dotenv

load_dotenv()


# ─── Exchange fee rates ───────────────────────────────────────────────────────

@dataclass(frozen=True)
class ExchangeFees:
    """Maker and taker fee rates (decimals, e.g. 0.001 = 0.1%)."""
    maker: float
    taker: float


# Default VIP-0 / standard fee schedule as of 2024.
# Adjust if you have a discount tier or the exchange updates pricing.
EXCHANGE_FEES: dict[str, ExchangeFees] = {
    "binance":  ExchangeFees(maker=0.001,   taker=0.001),    # 0.10% / 0.10%
    "okx":      ExchangeFees(maker=0.0008,  taker=0.001),    # 0.08% / 0.10%
    "poloniex": ExchangeFees(maker=0.00145, taker=0.00145),  # 0.145% / 0.145%
    "bybit":    ExchangeFees(maker=0.001,   taker=0.001),    # 0.10% / 0.10%
    "bitget":   ExchangeFees(maker=0.001,   taker=0.001),    # 0.10% / 0.10%
    "htx":      ExchangeFees(maker=0.002,   taker=0.002),    # 0.20% / 0.20%
}

EXCHANGE_IDS: list[str] = ["binance", "okx", "poloniex", "bybit", "bitget", "htx"]

DEFAULT_SYMBOLS: list[str] = [
    "BTC/USDT", "ETH/USDT", "SOL/USDT",
    "XRP/USDT", "DOGE/USDT", "LTC/USDT",
    "LINK/USDT", "ADA/USDT", "DOT/USDT",
]


# ─── Helper loaders ──────────────────────────────────────────────────────────

def _env_float(key: str, default: float) -> float:
    try:
        return float(os.getenv(key, str(default)))
    except ValueError:
        return default


def _env_int(key: str, default: int) -> int:
    try:
        return int(os.getenv(key, str(default)))
    except ValueError:
        return default


def _env_symbols() -> list[str]:
    raw = os.getenv("SYMBOLS", "")
    if raw.strip():
        return [s.strip() for s in raw.split(",") if s.strip()]
    return list(DEFAULT_SYMBOLS)


def _build_db_url() -> str:
    host     = os.getenv("POSTGRES_HOST",     "db")
    port     = os.getenv("POSTGRES_PORT",     "5432")
    db       = os.getenv("POSTGRES_DB",       "argus")
    user     = os.getenv("POSTGRES_USER",     "argus")
    password = os.getenv("POSTGRES_PASSWORD", "changeme")
    return f"postgresql+asyncpg://{user}:{password}@{host}:{port}/{db}"


# ─── Main config dataclass ────────────────────────────────────────────────────

@dataclass
class AppConfig:
    # Database
    database_url: str = field(default_factory=_build_db_url)

    # Logging
    log_level: str = field(default_factory=lambda: os.getenv("LOG_LEVEL", "INFO"))

    # Arbitrage detection
    # Minimum NET profit % (after fees) required to record an opportunity.
    arbitrage_threshold_pct: float = field(
        default_factory=lambda: _env_float("ARBITRAGE_THRESHOLD_PCT", 0.1)
    )

    # How often (seconds) to persist a price snapshot to the DB
    snapshot_interval: int = field(
        default_factory=lambda: _env_int("SNAPSHOT_INTERVAL", 60)
    )

    # How often (seconds) to refresh the live price dashboard in logs
    dashboard_interval: int = field(
        default_factory=lambda: _env_int("DASHBOARD_INTERVAL", 30)
    )

    # Trading pairs to monitor
    symbols: list[str] = field(default_factory=_env_symbols)

    # Exchange IDs (ccxt.pro identifiers)
    exchange_ids: list[str] = field(default_factory=lambda: list(EXCHANGE_IDS))

    # Per-exchange fee schedule
    exchange_fees: dict[str, ExchangeFees] = field(
        default_factory=lambda: dict(EXCHANGE_FEES)
    )


# Singleton instance used throughout the application
config = AppConfig()
