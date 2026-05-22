# Argus — Cross-Exchange Crypto Arbitrage Monitor

Real-time arbitrage opportunity detector across **Binance**, **OKX**, and **Poloniex** using WebSocket streams. All detected opportunities are persisted to PostgreSQL (TimescaleDB) for long-term statistical analysis.

---

## Architecture

```
┌──────────────────────────────────────────────────────────┐
│                        argus app                         │
│                                                          │
│  ExchangeManager                                         │
│  ┌────────────┐  ┌────────────┐  ┌────────────────────┐  │
│  │  Binance   │  │    OKX     │  │     Poloniex       │  │
│  │ WebSocket  │  │ WebSocket  │  │    WebSocket       │  │
│  └─────┬──────┘  └─────┬──────┘  └────────┬───────────┘  │
│        └───────────────┴──────────────────┘              │
│                        │ bid/ask                          │
│                   PriceBook (in-memory)                   │
│                        │                                  │
│              ArbitrageDetector (0.5s loop)                │
│                        │ net_spread ≥ threshold           │
│               OpportunityRepository                       │
└──────────────────────────┬───────────────────────────────┘
                           │
              ┌────────────▼────────────┐
              │  PostgreSQL + TimescaleDB│
              │  • opportunities         │
              │  • price_snapshots       │
              └─────────────────────────┘
```

**Data flow:**
1. One async task per `(exchange, symbol)` streams live bid/ask via `ccxt.pro`.
2. The `ArbitrageDetector` scans the shared `PriceBook` every 0.5 s.
3. For every `(buy_exchange, sell_exchange)` permutation, net profit is calculated after subtracting maker/taker fees.
4. Opportunities above the configured threshold are logged and written to PostgreSQL.
5. A stats reporter logs cumulative counts every 60 s.
6. A snapshot sampler persists the full price book to `price_snapshots` every `SNAPSHOT_INTERVAL` seconds.

---

## Quick Start

### 1. Prerequisites

- [Docker](https://docs.docker.com/get-docker/) + [Docker Compose](https://docs.docker.com/compose/)

### 2. Configure environment

```bash
cp .env.example .env
# Edit .env — set POSTGRES_PASSWORD and tweak ARBITRAGE_THRESHOLD_PCT / SYMBOLS
```

### 3. Start the system

```bash
docker compose up --build
```

### 4. Stop the system

```bash
docker compose down          # keep DB data
docker compose down -v       # also delete DB volume
```

---

## Configuration (`.env`)

| Variable | Default | Description |
|---|---|---|
| `POSTGRES_PASSWORD` | *(required)* | PostgreSQL password |
| `ARBITRAGE_THRESHOLD_PCT` | `0.1` | Minimum **net** profit % to record an opportunity |
| `SYMBOLS` | 9 major pairs | Comma-separated CCXT-format pairs (`BTC/USDT,ETH/USDT,...`) |
| `SNAPSHOT_INTERVAL` | `60` | Seconds between price_snapshots DB writes |
| `LOG_LEVEL` | `INFO` | `DEBUG` / `INFO` / `WARNING` / `ERROR` |

---

## Exchange Fees Used

| Exchange | Maker | Taker |
|---|---|---|
| Binance | 0.10% | 0.10% |
| OKX | 0.08% | 0.10% |
| Poloniex | 0.145% | 0.145% |

> Adjust in `argus/config.py` if you have a VIP tier discount.

---

## Database Schema

### `opportunities`
Records every detected arbitrage opportunity.

| Column | Type | Description |
|---|---|---|
| `detected_at` | timestamptz | When the opportunity was found |
| `symbol` | varchar | Trading pair, e.g. `BTC/USDT` |
| `buy_exchange` | varchar | Exchange to buy on |
| `sell_exchange` | varchar | Exchange to sell on |
| `buy_price` | float8 | Best ask on buy exchange |
| `sell_price` | float8 | Best bid on sell exchange |
| `gross_spread_pct` | float8 | Raw spread % |
| `net_spread_pct` | float8 | Spread after fees |

### `price_snapshots` *(TimescaleDB hypertable)*
Periodic best bid/ask samples for historical price analysis.

---

## Useful Queries

```sql
-- Total opportunities recorded
SELECT count(*) FROM opportunities;

-- Opportunities per symbol
SELECT symbol, count(*) FROM opportunities GROUP BY symbol ORDER BY 2 DESC;

-- Best routes (buy → sell)
SELECT buy_exchange, sell_exchange, count(*), avg(net_spread_pct)
FROM   opportunities
GROUP  BY 1, 2
ORDER  BY 3 DESC;

-- Opportunities over time (hourly buckets — TimescaleDB)
SELECT time_bucket('1 hour', detected_at) AS bucket, count(*)
FROM   opportunities
GROUP  BY 1
ORDER  BY 1;
```

---

## Project Structure

```
argus/
├── docker-compose.yml
├── Dockerfile
├── requirements.txt
├── .env.example
├── argus/
│   ├── config.py              # All settings loaded from env vars
│   ├── main.py                # Entry point + lifecycle management
│   ├── exchanges/
│   │   └── manager.py         # PriceBook + ExchangeManager (ccxt.pro)
│   ├── arbitrage/
│   │   ├── models.py          # Opportunity dataclass
│   │   ├── calculator.py      # Net spread calculation
│   │   └── detector.py        # Detection loop
│   └── storage/
│       ├── models.py          # SQLAlchemy ORM tables
│       ├── database.py        # Async engine + TimescaleDB init
│       └── repository.py      # DB read/write operations
└── tests/
    └── test_calculator.py
```

