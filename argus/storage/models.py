"""SQLAlchemy ORM table definitions."""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, DateTime, Float, Index, PrimaryKeyConstraint, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class PriceSnapshot(Base):
    """
    Periodic best bid/ask samples used for historical price analysis.

    Uses a composite primary key (ts, exchange, symbol) so that TimescaleDB
    can partition on ``ts`` without conflict.  No surrogate ``id`` column —
    the composite key is both unique and hypertable-compatible.
    """

    __tablename__ = "price_snapshots"

    # ts must be part of the PK for TimescaleDB hypertable partitioning.
    ts:       Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    exchange: Mapped[str]      = mapped_column(Text, nullable=False)
    symbol:   Mapped[str]      = mapped_column(Text, nullable=False)
    bid:      Mapped[float]    = mapped_column(Float, nullable=False)
    ask:      Mapped[float]    = mapped_column(Float, nullable=False)

    __table_args__ = (
        # Composite PK includes ts → satisfies TimescaleDB partitioning requirement.
        PrimaryKeyConstraint("ts", "exchange", "symbol", name="pk_price_snapshots"),
        Index("ix_price_snapshots_symbol_ts",   "symbol",   "ts"),
        Index("ix_price_snapshots_exchange_ts", "exchange", "ts"),
    )


class OpportunityRecord(Base):
    """Persisted arbitrage opportunity as recorded by the detector."""

    __tablename__ = "opportunities"

    id:               Mapped[int]      = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    detected_at:      Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    symbol:           Mapped[str]      = mapped_column(Text, nullable=False)
    buy_exchange:     Mapped[str]      = mapped_column(Text, nullable=False)
    sell_exchange:    Mapped[str]      = mapped_column(Text, nullable=False)
    buy_price:        Mapped[float]    = mapped_column(Float, nullable=False)
    sell_price:       Mapped[float]    = mapped_column(Float, nullable=False)
    gross_spread_pct: Mapped[float]    = mapped_column(Float, nullable=False)
    net_spread_pct:   Mapped[float]    = mapped_column(Float, nullable=False)
    buy_fee_pct:      Mapped[float]    = mapped_column(Float, nullable=False)
    sell_fee_pct:     Mapped[float]    = mapped_column(Float, nullable=False)

    __table_args__ = (
        Index("ix_opportunities_detected_at",        "detected_at"),
        Index("ix_opportunities_symbol_detected_at", "symbol", "detected_at"),
    )
