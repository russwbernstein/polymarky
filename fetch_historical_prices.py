"""
Fetch historical 1-minute crypto price data from Binance public API.
Stores in polymarket_data.db for backtesting 15-minute market strategies.

Usage:
    python fetch_historical_prices.py [--days 21]
"""

import argparse
import time
import requests
import sqlite3
from datetime import datetime, timezone, timedelta

DB_PATH = "D:/fantasy_bot/scripts/polymarket/polymarket_data.db"

SYMBOLS = {
    "BTCUSDT": "BTC",
    "ETHUSDT": "ETH",
    "SOLUSDT": "SOL",
    "XRPUSDT": "XRP",
}

BINANCE_KLINES_URL = "https://api.binance.com/api/v3/klines"
LIMIT = 1000  # max per request
INTERVAL = "1m"


def init_price_table(con):
    """Create the crypto_prices_1m table if it doesn't exist."""
    con.execute("""
        CREATE TABLE IF NOT EXISTS crypto_prices_1m (
            crypto TEXT NOT NULL,
            timestamp TEXT NOT NULL,
            open REAL NOT NULL,
            high REAL NOT NULL,
            low REAL NOT NULL,
            close REAL NOT NULL,
            volume REAL NOT NULL,
            PRIMARY KEY (crypto, timestamp)
        )
    """)
    con.execute("""
        CREATE INDEX IF NOT EXISTS idx_prices_1m_ts
        ON crypto_prices_1m (timestamp)
    """)
    con.commit()


def fetch_klines(symbol, start_ms, end_ms):
    """Fetch up to 1000 klines from Binance. Returns list of candle lists."""
    params = {
        "symbol": symbol,
        "interval": INTERVAL,
        "startTime": start_ms,
        "endTime": end_ms,
        "limit": LIMIT,
    }
    resp = requests.get(BINANCE_KLINES_URL, params=params, timeout=15)
    resp.raise_for_status()
    return resp.json()


def ms_to_iso(ms):
    """Convert millisecond timestamp to ISO 8601 string (UTC)."""
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def fetch_and_store(con, symbol, crypto, start_dt, end_dt):
    """Fetch all 1m candles for a symbol between start_dt and end_dt, store in DB."""
    start_ms = int(start_dt.timestamp() * 1000)
    end_ms = int(end_dt.timestamp() * 1000)

    total_inserted = 0
    current_ms = start_ms

    while current_ms < end_ms:
        candles = fetch_klines(symbol, current_ms, end_ms)
        if not candles:
            break

        rows = []
        for c in candles:
            # Binance kline format:
            # [open_time, open, high, low, close, volume, close_time, ...]
            ts = ms_to_iso(c[0])
            rows.append((
                crypto,
                ts,
                float(c[1]),  # open
                float(c[2]),  # high
                float(c[3]),  # low
                float(c[4]),  # close
                float(c[5]),  # volume
            ))

        con.executemany("""
            INSERT OR IGNORE INTO crypto_prices_1m
                (crypto, timestamp, open, high, low, close, volume)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, rows)
        con.commit()

        total_inserted += len(rows)
        last_ts = ms_to_iso(candles[-1][0])

        # Advance past the last candle we received
        current_ms = candles[-1][0] + 60_000  # +1 minute

        # Progress
        pct = min(100, (current_ms - start_ms) / (end_ms - start_ms) * 100)
        print(f"    {crypto}: {total_inserted:,} candles fetched, through {last_ts} ({pct:.0f}%)")

        # Rate limit: Binance allows 1200 req/min, but be polite
        time.sleep(0.25)

    return total_inserted


def main():
    parser = argparse.ArgumentParser(description="Fetch historical 1m crypto prices from Binance")
    parser.add_argument("--days", type=int, default=21, help="Number of days to fetch (default: 21)")
    args = parser.parse_args()

    end_dt = datetime.now(timezone.utc)
    start_dt = end_dt - timedelta(days=args.days)

    print("=" * 60)
    print("Binance Historical Price Fetcher")
    print("=" * 60)
    print(f"  Range: {start_dt.strftime('%Y-%m-%d %H:%M')} -> {end_dt.strftime('%Y-%m-%d %H:%M')} UTC")
    print(f"  Days:  {args.days}")
    print(f"  Coins: {', '.join(SYMBOLS.values())}")
    print(f"  DB:    {DB_PATH}")
    expected_candles = args.days * 24 * 60
    print(f"  Expected: ~{expected_candles:,} candles per coin")
    print()

    con = sqlite3.connect(DB_PATH)
    con.execute("PRAGMA journal_mode=WAL")
    init_price_table(con)

    # Check existing data
    existing = con.execute("""
        SELECT crypto, COUNT(*) as cnt, MIN(timestamp) as first_ts, MAX(timestamp) as last_ts
        FROM crypto_prices_1m
        GROUP BY crypto
    """).fetchall()
    if existing:
        print("Existing data in DB:")
        for row in existing:
            print(f"  {row[0]}: {row[1]:,} candles ({row[2]} -> {row[3]})")
        print("  (new data will fill gaps, duplicates are skipped)")
        print()

    grand_total = 0
    for symbol, crypto in SYMBOLS.items():
        print(f"  Fetching {crypto} ({symbol})...")
        t0 = time.time()
        count = fetch_and_store(con, symbol, crypto, start_dt, end_dt)
        elapsed = time.time() - t0
        print(f"    Done: {count:,} candles in {elapsed:.1f}s")
        print()
        grand_total += count

    # Final summary
    print("=" * 60)
    print(f"Total candles fetched: {grand_total:,}")
    print()

    final = con.execute("""
        SELECT crypto, COUNT(*) as cnt, MIN(timestamp) as first_ts, MAX(timestamp) as last_ts
        FROM crypto_prices_1m
        GROUP BY crypto
    """).fetchall()
    print("Final DB contents:")
    for row in final:
        print(f"  {row[0]}: {row[1]:,} candles ({row[2]} -> {row[3]})")

    con.close()
    print("\nDone!")


if __name__ == "__main__":
    main()
