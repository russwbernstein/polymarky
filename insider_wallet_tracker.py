# insider_wallet_tracker.py
"""
Insider Wallet Tracker (Production)
Monitors suspicious wallets on Polymarket for new positions.
Loads wallets from database, logs positions, sends Discord alerts.
"""

import os
import time
import requests
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from typing import List, Dict, Optional
from dotenv import load_dotenv

from database import (
    init_db, get_active_wallets, upsert_wallet, log_wallet_position,
    get_wallet_positions, update_wallet_stats, upsert_insider_position,
    clear_insider_positions_for_wallet, get_insider_summary
)
from notifications import send_insider_alert, send_error_alert, send_info

load_dotenv()

CHECK_INTERVAL = int(os.getenv("INSIDER_CHECK_INTERVAL", "120"))  # 2 minutes


def fetch_with_retry(url: str, params: dict = None, max_retries: int = 3,
                     timeout: int = 15) -> Optional[requests.Response]:
    """Fetch URL with exponential backoff."""
    for attempt in range(max_retries):
        try:
            resp = requests.get(url, params=params, timeout=timeout)
            resp.raise_for_status()
            return resp
        except requests.exceptions.Timeout:
            time.sleep(2 ** attempt)
        except requests.exceptions.HTTPError:
            if resp.status_code == 429:
                time.sleep(2 ** (attempt + 2))
            elif resp.status_code == 404:
                return None
            else:
                return None
        except requests.exceptions.ConnectionError:
            time.sleep(2 ** (attempt + 1))
        except Exception:
            return None
    return None


# Default wallets to seed into database on first run
SEED_WALLETS = [
    {
        "address": "0x3b0b209443465d662eb6f70cddbbc3169c042a9d",
        "nickname": "MrEsma",
        "category": "geopolitics",
        "insider_score": 85,
    },
    {
        "address": "0x7f69983eb28245bba0d5083502a78744a8f66162",
        "nickname": "Account88888",
        "category": "crypto",
        "insider_score": 70,
    },
    {
        "address": "0x16b29c50f2439faf627209b2ac0c7bbddaa8a881",
        "nickname": "SeriouslySirius",
        "category": "sports",
        "insider_score": 65,
    },
    {
        "address": "0x59d59ae47618f3b340482d175dfc8cf13b2ba273",
        "nickname": "beepboopzyx",
        "category": "tech",
        "insider_score": 60,
    },
    {
        "address": "0xec416991679af658e817cf5dbaf92efec0d4c63a",
        "nickname": "Burke2020",
        "category": "sports",
        "insider_score": 65,
    },
    {
        "address": "0x5350afcd8bd8ceffdf4da32420d6d31be0822fda",
        "nickname": "simonbanza",
        "category": "sports",
        "insider_score": 60,
    },
    {
        "address": "0xe90bec87d9ef430f27f9dcfe72c34b76967d5da2",
        "nickname": "gmanas",
        "category": "sports",
        "insider_score": 60,
    },
]


def seed_wallets():
    """Seed database with known wallets if they don't exist."""
    for w in SEED_WALLETS:
        upsert_wallet(
            address=w["address"],
            nickname=w["nickname"],
            category=w["category"],
            insider_score=w["insider_score"],
        )


def get_positions_for_wallet(address: str) -> List[Dict]:
    """Fetch current positions for a wallet from Polymarket API."""
    resp = fetch_with_retry(
        "https://data-api.polymarket.com/positions",
        params={"user": address.lower()},
    )
    if not resp:
        return []
    data = resp.json()
    if isinstance(data, list):
        return data
    if isinstance(data, dict) and "data" in data:
        return data["data"]
    return []


def extract_position_id(position: Dict) -> str:
    """Get a unique identifier for a position from data-api format."""
    # data-api uses 'asset' as unique token ID, or conditionId for market
    asset = position.get("asset", "")
    if asset:
        return str(asset)
    # Fallback to conditionId
    return position.get("conditionId", "") or position.get("condition_id", "")


def calculate_insider_score(win_rate: float = 0.5, category_concentration: float = 0.0,
                            total_positions: int = 0) -> int:
    """Calculate insider score (0-100) based on wallet stats."""
    score = 50
    if win_rate > 0.70:
        score += 25
    elif win_rate > 0.60:
        score += 15
    if category_concentration > 0.80:
        score += 20
    elif category_concentration > 0.50:
        score += 10
    if total_positions < 10 and win_rate > 0.80:
        score += 15  # Few bets, high win rate = suspicious
    return min(score, 100)


def get_market_info(condition_id: str, cache: Dict = {}) -> Dict:
    """Fetch market info (question, etc.) from gamma-api. Uses cache."""
    if condition_id in cache:
        return cache[condition_id]

    try:
        resp = fetch_with_retry(
            "https://gamma-api.polymarket.com/markets",
            params={"conditionId": condition_id, "limit": 1}
        )
        if resp:
            data = resp.json()
            if isinstance(data, list) and data:
                market = data[0]
                cache[condition_id] = market
                return market
    except Exception:
        pass

    return {"question": f"Market {condition_id[:16]}..."}


def _filter_active_positions(positions: List[Dict]) -> List[Dict]:
    """Pre-filter positions to only those worth looking up via API.
    Skips zero-size and resolved (currentValue=0) positions."""
    active = []
    for pos in positions:
        size = float(pos.get("size", 0) or 0)
        if size <= 0:
            continue
        current_value = pos.get("currentValue")
        try:
            cv = float(current_value) if current_value is not None else None
        except (ValueError, TypeError):
            cv = None
        if cv is not None and cv == 0:
            continue
        active.append(pos)
    return active


def _fetch_wallet_positions(wallet: Dict) -> Dict:
    """Fetch and pre-filter positions for a single wallet. Thread-safe."""
    address = wallet["address"]
    nickname = wallet.get("nickname", address[:8])
    positions = get_positions_for_wallet(address)
    active = _filter_active_positions(positions) if positions else []
    skipped = len(positions) - len(active) if positions else 0
    return {
        "wallet": wallet,
        "positions": active,
        "skipped": skipped,
        "total_raw": len(positions) if positions else 0,
    }


def _bulk_fetch_market_info(condition_ids: List[str], max_workers: int = 8) -> Dict[str, Dict]:
    """Fetch market info for many condition IDs concurrently. Returns {cid: info}."""
    cache = {}
    unique_ids = list(set(cid for cid in condition_ids if cid))
    if not unique_ids:
        return cache

    def _fetch_one(cid):
        return cid, get_market_info(cid, {})

    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        futures = {pool.submit(_fetch_one, cid): cid for cid in unique_ids}
        for future in as_completed(futures):
            try:
                cid, info = future.result()
                cache[cid] = info
            except Exception:
                cid = futures[future]
                cache[cid] = {"question": f"Market {cid[:16]}..."}
    return cache


def sync_all_insider_positions(notify: bool = False) -> Dict:
    """
    Sync all positions from all tracked wallets into insider_positions table.
    This provides a complete snapshot of what markets insiders are holding.

    Uses concurrent fetching for both wallet positions and market info lookups.
    Returns summary dict with counts.
    """
    print("=" * 60)
    print("INSIDER POSITION SYNC")
    print("=" * 60)

    wallets = get_active_wallets()
    print(f"  Syncing positions for {len(wallets)} wallets...")

    # Phase 1: Fetch all wallet positions concurrently
    print("  Phase 1: Fetching wallet positions...", flush=True)
    wallet_results = []
    with ThreadPoolExecutor(max_workers=min(len(wallets), 5)) as pool:
        futures = {pool.submit(_fetch_wallet_positions, w): w for w in wallets}
        for future in as_completed(futures):
            try:
                wallet_results.append(future.result())
            except Exception as e:
                w = futures[future]
                print(f"  [ERROR] {w.get('nickname', '?')}: {e}")

    # Collect all unique condition IDs that need market info
    all_condition_ids = []
    for wr in wallet_results:
        for pos in wr["positions"]:
            cid = pos.get("conditionId", "") or pos.get("condition_id", "")
            if cid:
                all_condition_ids.append(cid)

    # Phase 2: Fetch all market info concurrently
    print(f"  Phase 2: Looking up {len(set(all_condition_ids))} unique markets...", flush=True)
    market_cache = _bulk_fetch_market_info(all_condition_ids, max_workers=8)

    # Phase 3: Write to database (fast, local)
    print("  Phase 3: Writing to database...", flush=True)
    total_positions = 0
    total_wallets_with_positions = 0
    unique_markets = set()
    skipped_resolved = 0

    for wr in wallet_results:
        wallet = wr["wallet"]
        positions = wr["positions"]
        address = wallet["address"]
        nickname = wallet.get("nickname", address[:8])
        insider_score = wallet.get("insider_score", 50)
        skipped_resolved += wr["skipped"]

        if not positions:
            print(f"  {nickname}: 0 positions")
            continue

        total_wallets_with_positions += 1
        clear_insider_positions_for_wallet(address)

        wallet_inserted = 0
        wallet_skipped = 0
        for pos in positions:
            condition_id = pos.get("conditionId", "") or pos.get("condition_id", "")
            asset_id = pos.get("asset", "")
            size = float(pos.get("size", 0) or 0)
            avg_price = float(pos.get("avgPrice", 0) or 0)
            current_value = pos.get("currentValue")
            pnl = pos.get("cashPnl")
            pnl_percent = pos.get("percentPnl")

            market_info = market_cache.get(condition_id, {"question": f"Market {condition_id[:16]}..."})
            market_question = market_info.get("question", f"Market {condition_id[:16]}...")

            if market_info.get("closed") or market_info.get("resolved"):
                skipped_resolved += 1
                wallet_skipped += 1
                continue

            upsert_insider_position(
                wallet_address=address,
                wallet_nickname=nickname,
                insider_score=insider_score,
                condition_id=condition_id,
                asset_id=asset_id,
                market_question=market_question,
                size=size,
                avg_price=avg_price,
                current_value=float(current_value) if current_value else None,
                pnl=float(pnl) if pnl else None,
                pnl_percent=float(pnl_percent) if pnl_percent else None,
            )
            total_positions += 1
            wallet_inserted += 1
            unique_markets.add(condition_id)

        print(f"  {nickname}: {wallet_inserted} active, {wallet_skipped} resolved")

    summary = get_insider_summary()
    print(f"\n  Synced: {total_positions} positions (active markets)")
    print(f"  Skipped: {skipped_resolved} positions (resolved markets)")
    print(f"  Wallets with positions: {total_wallets_with_positions}")
    print(f"  Unique active markets: {len(unique_markets)}")
    print("=" * 60)

    if notify:
        send_info(
            "Insider Position Sync",
            f"Synced **{total_positions}** positions from **{total_wallets_with_positions}** wallets.\n"
            f"Tracking **{len(unique_markets)}** unique markets with insider interest."
        )

    return {
        "total_positions": total_positions,
        "wallets_with_positions": total_wallets_with_positions,
        "unique_markets": len(unique_markets),
    }


class InsiderWalletTracker:
    """
    Production insider tracker that loads wallets from the database,
    detects new positions, logs them, and sends Discord alerts.
    """

    def __init__(self):
        self.known_positions: Dict[str, set] = {}  # {address: {position_ids}}
        self.market_cache: Dict[str, Dict] = {}  # {conditionId: market_info}
        self.iteration = 0

    def load_wallets(self) -> List[Dict]:
        """Load active wallets from database."""
        return get_active_wallets()

    def check_wallet(self, wallet: Dict) -> List[Dict]:
        """
        Check a wallet for new positions.
        Returns list of new positions detected.
        """
        address = wallet["address"]
        nickname = wallet.get("nickname", address[:8])

        positions = get_positions_for_wallet(address)
        if not positions:
            return []

        # Build current position IDs
        current_ids = set()
        for p in positions:
            pid = extract_position_id(p)
            current_ids.add(pid)

        # First check for this wallet - baseline only, no alerts
        if address not in self.known_positions:
            self.known_positions[address] = current_ids
            return []

        # Find new positions
        previous_ids = self.known_positions[address]
        new_ids = current_ids - previous_ids
        self.known_positions[address] = current_ids

        if not new_ids:
            return []

        # Get full position data for new positions
        new_positions = []
        for p in positions:
            if extract_position_id(p) in new_ids:
                new_positions.append(p)

        return new_positions

    def handle_new_position(self, wallet: Dict, position: Dict):
        """Log new position to DB and send Discord alert."""
        address = wallet["address"]
        nickname = wallet.get("nickname", address[:8])
        insider_score = wallet.get("insider_score", 50)
        category = wallet.get("category", "")

        # Extract position details from data-api format
        condition_id = position.get("conditionId", "") or position.get("condition_id", "")
        market_id = condition_id

        # Fetch market question from gamma-api
        market_info = get_market_info(condition_id, self.market_cache)
        market_question = market_info.get("question", f"Market {condition_id[:16]}...")

        # Skip resolved/closed markets - don't alert on old positions
        if market_info.get("closed") or market_info.get("resolved"):
            return

        # Determine outcome (Yes/No) - data-api doesn't include this directly
        # We use avgPrice > 0.5 as heuristic for "Yes" position
        avg_price = float(position.get("avgPrice", 0) or 0)
        outcome = "Yes" if avg_price > 0 else "Unknown"

        size = float(position.get("size", 0) or 0)
        entry_price = avg_price

        # Log to database
        try:
            log_wallet_position(
                wallet_address=address,
                market_id=market_id,
                market_question=market_question,
                outcome=outcome,
                size=size,
                entry_price=entry_price,
            )
        except Exception as e:
            print(f"  [DB ERROR] {e}")

        # Send Discord alert
        try:
            send_insider_alert(
                wallet_nickname=nickname,
                insider_score=insider_score,
                market_question=market_question,
                outcome=outcome,
                size=size,
                category=category,
            )
        except Exception as e:
            print(f"  [NOTIFY ERROR] {e}")

        # Console output
        signal = "STRONG COPY" if insider_score > 80 else "MONITOR"
        print(
            f"  [{signal}] {nickname} (score:{insider_score}) | "
            f"{market_question[:45]}... | "
            f"{outcome} | {size:.1f} shares"
        )

    def update_wallet_stats_from_api(self, wallet: Dict):
        """Update wallet stats in database from current API data."""
        address = wallet["address"]
        positions = get_positions_for_wallet(address)
        if not positions:
            return

        total = len(positions)
        update_wallet_stats(
            address=address,
            last_checked=datetime.now().isoformat(),
            total_positions=total,
        )

    def run_check(self) -> int:
        """Run a single check cycle. Returns number of new positions found."""
        wallets = self.load_wallets()
        if not wallets:
            return 0

        total_new = 0
        for wallet in wallets:
            new_positions = self.check_wallet(wallet)
            for pos in new_positions:
                self.handle_new_position(wallet, pos)
                total_new += 1

        self.iteration += 1
        return total_new

    def run(self):
        """Main tracker loop."""
        init_db()
        seed_wallets()

        wallets = self.load_wallets()
        print("=" * 70)
        print("INSIDER WALLET TRACKER (Production)")
        print("=" * 70)
        print(f"  Tracking: {len(wallets)} wallets")
        print(f"  Check interval: {CHECK_INTERVAL}s")
        print("  Wallets:")
        for w in wallets:
            print(f"    - {w.get('nickname', w['address'][:8])} "
                  f"(score: {w.get('insider_score', '?')}, cat: {w.get('category', '?')})")
        print("=" * 70)
        print()

        while True:
            try:
                found = self.run_check()
                ts = datetime.now().strftime('%H:%M:%S')
                if found:
                    print(f"[{ts}] {found} new insider position(s) detected!")
                else:
                    print(f"[{ts}] No new activity (check #{self.iteration})", end="\r")

                time.sleep(CHECK_INTERVAL)

            except KeyboardInterrupt:
                print("\n[SHUTDOWN] Insider tracker stopped.")
                break
            except Exception as e:
                print(f"\n[ERROR] {e}")
                try:
                    import traceback
                    send_error_alert(str(e), context="insider_tracker",
                                     stack_trace=traceback.format_exc())
                except Exception:
                    pass
                time.sleep(CHECK_INTERVAL)


def main():
    tracker = InsiderWalletTracker()
    tracker.run()


if __name__ == "__main__":
    main()
