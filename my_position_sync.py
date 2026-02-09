# my_position_sync.py
"""
Auto-sync user's own Polymarket positions into the database.
Polls the data API every SYNC_INTERVAL seconds, diffs against previous
snapshot, and logs detected entries/exits to my_trades.
"""

import os
import time
import requests
from datetime import datetime
from typing import Dict, List, Optional
from dotenv import load_dotenv

from database import (
    get_my_positions, sync_my_positions, log_my_trade,
)

load_dotenv()

SYNC_INTERVAL = int(os.getenv("MY_POSITION_SYNC_INTERVAL", "60"))  # seconds


def derive_address() -> Optional[str]:
    """
    Derive wallet address from POLYMARKET_PRIVATE_KEY,
    or use POLYMARKET_ADDRESS if set directly.
    """
    # Prefer explicit address if provided
    address = os.getenv("POLYMARKET_ADDRESS", "").strip()
    if address:
        return address.lower()

    # Derive from private key
    private_key = os.getenv("POLYMARKET_PRIVATE_KEY", "").strip()
    if not private_key:
        return None

    try:
        from eth_account import Account
        acct = Account.from_key(private_key)
        return acct.address.lower()
    except ImportError:
        # eth_account not available, try py_clob_client
        try:
            from py_clob_client.client import ClobClient
            client = ClobClient(
                host="https://clob.polymarket.com",
                key=private_key,
                chain_id=137,
            )
            return client.get_address().lower()
        except Exception as e:
            print(f"[MY_POSITIONS] Failed to derive address: {e}")
            return None
    except Exception as e:
        print(f"[MY_POSITIONS] Failed to derive address: {e}")
        return None


def fetch_positions(address: str) -> List[Dict]:
    """Fetch current positions from Polymarket data API."""
    try:
        resp = requests.get(
            "https://data-api.polymarket.com/positions",
            params={"user": address},
            timeout=15,
        )
        resp.raise_for_status()
        data = resp.json()
        if isinstance(data, list):
            return data
        if isinstance(data, dict) and "data" in data:
            return data["data"]
        return []
    except Exception as e:
        print(f"[MY_POSITIONS] API error: {e}")
        return []


def fetch_market_question(condition_id: str, cache: Dict) -> str:
    """Look up market question from gamma API (cached)."""
    if condition_id in cache:
        return cache[condition_id]
    try:
        resp = requests.get(
            "https://gamma-api.polymarket.com/markets",
            params={"conditionId": condition_id, "limit": 1},
            timeout=10,
        )
        if resp and resp.status_code == 200:
            data = resp.json()
            if isinstance(data, list) and data:
                q = data[0].get("question", f"Market {condition_id[:16]}...")
                cache[condition_id] = q
                return q
    except Exception:
        pass
    fallback = f"Market {condition_id[:16]}..."
    cache[condition_id] = fallback
    return fallback


def diff_positions(previous: Dict[str, Dict], current_list: List[Dict],
                   market_cache: Dict) -> List[Dict]:
    """
    Compare previous snapshot to current API response.
    Returns list of trade events to log.
    """
    trades = []

    # Build current map: asset_id -> position data
    current = {}
    for pos in current_list:
        asset_id = pos.get("asset", "")
        if not asset_id:
            continue
        size = float(pos.get("size", 0) or 0)
        if size <= 0:
            continue
        condition_id = pos.get("conditionId", "") or pos.get("condition_id", "")
        avg_price = float(pos.get("avgPrice", 0) or 0)
        current_value = pos.get("currentValue")
        pnl = pos.get("cashPnl")
        pnl_pct = pos.get("percentPnl")

        # Prefer title from data API; fall back to gamma API lookup
        question = pos.get("title", "") or fetch_market_question(condition_id, market_cache)

        current[asset_id] = {
            "asset_id": asset_id,
            "condition_id": condition_id,
            "market_question": question,
            "size": size,
            "avg_price": avg_price,
            "current_value": float(current_value) if current_value else None,
            "pnl": float(pnl) if pnl else None,
            "pnl_percent": float(pnl_pct) if pnl_pct else None,
        }

    prev_ids = set(previous.keys())
    curr_ids = set(current.keys())

    # New positions (OPEN)
    for asset_id in curr_ids - prev_ids:
        pos = current[asset_id]
        trades.append({
            "trade_type": "OPEN",
            "condition_id": pos["condition_id"],
            "asset_id": asset_id,
            "market_question": pos["market_question"],
            "size": pos["size"],
            "size_delta": pos["size"],
            "price": pos["avg_price"],
            "value": pos["current_value"],
            "pnl": None,
            "pnl_percent": None,
        })

    # Closed positions (CLOSE)
    for asset_id in prev_ids - curr_ids:
        prev = previous[asset_id]
        trades.append({
            "trade_type": "CLOSE",
            "condition_id": prev.get("condition_id", ""),
            "asset_id": asset_id,
            "market_question": prev.get("market_question", ""),
            "size": 0,
            "size_delta": -(prev.get("size", 0)),
            "price": prev.get("avg_price", 0),
            "value": prev.get("current_value"),
            "pnl": prev.get("pnl"),
            "pnl_percent": prev.get("pnl_percent"),
        })

    # Size changes (INCREASE / DECREASE)
    for asset_id in curr_ids & prev_ids:
        cur = current[asset_id]
        prev = previous[asset_id]
        prev_size = prev.get("size", 0)
        cur_size = cur["size"]
        delta = cur_size - prev_size

        # Only log if size changed by >1% to avoid float noise
        if abs(delta) > max(0.01, prev_size * 0.01):
            trade_type = "INCREASE" if delta > 0 else "DECREASE"
            trades.append({
                "trade_type": trade_type,
                "condition_id": cur["condition_id"],
                "asset_id": asset_id,
                "market_question": cur["market_question"],
                "size": cur_size,
                "size_delta": delta,
                "price": cur["avg_price"],
                "value": cur["current_value"],
                "pnl": cur["pnl"],
                "pnl_percent": cur["pnl_percent"],
            })

    return trades, list(current.values())


class MyPositionSync:
    """
    Syncs user's own Polymarket positions to DB every SYNC_INTERVAL seconds.
    Detects entries, exits, and size changes.
    """

    def __init__(self, shutdown_event):
        self._shutdown = shutdown_event
        self._address: Optional[str] = None
        self._market_cache: Dict[str, str] = {}
        self._first_sync = True

    def run(self):
        """Main sync loop."""
        self._address = derive_address()
        if not self._address:
            print("[MY_POSITIONS] No wallet address available. "
                  "Set POLYMARKET_ADDRESS or POLYMARKET_PRIVATE_KEY in .env")
            return

        print(f"[MY_POSITIONS] Tracking wallet: {self._address[:8]}...{self._address[-4:]}")
        print(f"[MY_POSITIONS] Sync interval: {SYNC_INTERVAL}s")

        while not self._shutdown.is_set():
            try:
                self._sync_cycle()
            except Exception as e:
                print(f"[MY_POSITIONS] Sync error: {e}")
                import traceback
                traceback.print_exc()

            self._shutdown.wait(timeout=SYNC_INTERVAL)

        print("[MY_POSITIONS] Sync thread exited.")

    def _sync_cycle(self):
        """Run one sync cycle."""
        raw_positions = fetch_positions(self._address)

        # Load previous snapshot from DB
        previous = get_my_positions()

        # Diff
        trades, current_normalized = diff_positions(
            previous, raw_positions, self._market_cache
        )

        # On first sync, just baseline - don't log everything as OPEN
        if self._first_sync:
            self._first_sync = False
            sync_my_positions(current_normalized)
            count = len(current_normalized)
            print(f"[MY_POSITIONS] Baseline: {count} position(s) loaded")
            return

        # Log detected trades
        for trade in trades:
            log_my_trade(
                condition_id=trade["condition_id"],
                asset_id=trade["asset_id"],
                market_question=trade["market_question"],
                trade_type=trade["trade_type"],
                size=trade["size"],
                size_delta=trade["size_delta"],
                price=trade["price"],
                value=trade.get("value"),
                pnl=trade.get("pnl"),
                pnl_percent=trade.get("pnl_percent"),
            )

            emoji = {"OPEN": "+", "CLOSE": "x", "INCREASE": "^", "DECREASE": "v"
                      }.get(trade["trade_type"], "?")
            pnl_str = ""
            if trade["trade_type"] == "CLOSE" and trade.get("pnl") is not None:
                pnl_str = f" | PnL: ${trade['pnl']:.2f}"
            print(
                f"[MY_POSITIONS] [{emoji}] {trade['trade_type']:8} | "
                f"{trade['market_question'][:50]}... | "
                f"size: {trade['size']:.1f} (delta: {trade['size_delta']:+.1f})"
                f"{pnl_str}"
            )

        # Update snapshot
        sync_my_positions(current_normalized)


def main():
    """Standalone test run."""
    import threading
    from database import init_db
    init_db()

    shutdown = threading.Event()
    sync = MyPositionSync(shutdown)

    try:
        sync.run()
    except KeyboardInterrupt:
        shutdown.set()
        print("\n[MY_POSITIONS] Stopped.")


if __name__ == "__main__":
    main()
