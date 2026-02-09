# leaderboard_sync.py
"""
Polymarket Leaderboard Sync
Fetches top traders from the Polymarket leaderboard API and adds them to the wallet tracker.
Designed to run on startup and daily to discover new top performers.
"""

import requests
import time
from datetime import datetime
from typing import List, Dict, Optional

from database import (
    init_db, upsert_leaderboard_wallet, get_leaderboard_wallets,
    get_wallet_count_by_source, get_active_wallets
)
from notifications import send_info

# API endpoint
LEADERBOARD_API = "https://data-api.polymarket.com/v1/leaderboard"

# Categories to track
CATEGORIES_TO_SYNC = ["OVERALL", "POLITICS", "SPORTS", "FINANCE", "CULTURE", "WEATHER", "TECH", "ECONOMICS" ]

# How many to fetch per category
TOP_N = 10


def fetch_leaderboard(category: str = "OVERALL", limit: int = 20,
                      time_period: str = "ALL", order_by: str = "PNL") -> List[Dict]:
    """
    Fetch leaderboard data from Polymarket API.

    Args:
        category: OVERALL, POLITICS, SPORTS, CRYPTO, etc.
        limit: Number of results (1-50)
        time_period: DAY, WEEK, MONTH, ALL
        order_by: PNL or VOL

    Returns:
        List of trader entries with rank, proxyWallet, userName, vol, pnl, etc.
    """
    params = {
        "category": category,
        "limit": limit,
        "timePeriod": time_period,
        "orderBy": order_by,
        "offset": 0,
    }

    try:
        resp = requests.get(LEADERBOARD_API, params=params, timeout=15)
        resp.raise_for_status()
        data = resp.json()

        # API returns array directly
        if isinstance(data, list):
            return data
        # Or might be wrapped in an object
        if isinstance(data, dict) and "data" in data:
            return data["data"]
        return []

    except requests.exceptions.RequestException as e:
        print(f"  [API ERROR] Failed to fetch {category} leaderboard: {e}")
        return []
    except Exception as e:
        print(f"  [ERROR] {category} leaderboard: {e}")
        return []


def sync_category(category: str, limit: int = TOP_N) -> Dict[str, int]:
    """
    Sync a single leaderboard category.
    Returns dict with 'new' and 'updated' counts.
    """
    print(f"  Fetching {category} top {limit}...")
    traders = fetch_leaderboard(category=category, limit=limit)

    if not traders:
        print(f"  [WARNING] No traders returned for {category}")
        return {"new": 0, "updated": 0}

    new_count = 0
    updated_count = 0

    for trader in traders:
        # Extract fields from API response
        wallet = trader.get("proxyWallet", "").lower()
        if not wallet:
            continue

        username = trader.get("userName") or f"trader_{wallet[:8]}"
        rank = trader.get("rank", 0)
        pnl = trader.get("pnl", 0)
        volume = trader.get("vol", 0)

        # Map category to our category system
        cat_map = {
            "OVERALL": "general",
            "POLITICS": "politics",
            "SPORTS": "sports",
            "CRYPTO": "crypto",
            "CULTURE": "entertainment",
            "ECONOMICS": "economics",
            "TECH": "tech",
        }
        mapped_category = cat_map.get(category, category.lower())

        is_new = upsert_leaderboard_wallet(
            address=wallet,
            nickname=username,
            category=mapped_category,
            rank=rank,
            pnl=pnl,
            volume=volume,
            leaderboard_category=category,
        )

        if is_new:
            new_count += 1
            print(f"    + NEW: #{rank} {username} (${pnl:,.0f} PnL)")
        else:
            updated_count += 1

    return {"new": new_count, "updated": updated_count}


def sync_all_leaderboards(categories: List[str] = None, notify: bool = True) -> Dict:
    """
    Sync all configured leaderboard categories.

    Args:
        categories: List of categories to sync, or None for all default
        notify: Whether to send Discord notification on completion

    Returns:
        Summary dict with counts per category
    """
    if categories is None:
        categories = CATEGORIES_TO_SYNC

    print("=" * 60)
    print("LEADERBOARD SYNC")
    print("=" * 60)
    print(f"  Categories: {', '.join(categories)}")
    print(f"  Top N per category: {TOP_N}")
    print()

    results = {}
    total_new = 0
    total_updated = 0

    for category in categories:
        result = sync_category(category)
        results[category] = result
        total_new += result["new"]
        total_updated += result["updated"]
        time.sleep(0.5)  # Rate limiting between API calls

    print()
    print("-" * 40)
    print(f"  TOTAL: {total_new} new wallets, {total_updated} updated")

    # Get current counts
    counts = get_wallet_count_by_source()
    all_wallets = get_active_wallets()
    print(f"  Active wallets now: {len(all_wallets)}")
    for source, count in sorted(counts.items()):
        print(f"    - {source}: {count}")
    print("=" * 60)

    # Send Discord notification if there are new wallets
    if notify and total_new > 0:
        send_info(
            "Leaderboard Sync Complete",
            f"Added **{total_new}** new top traders to watch.\n"
            f"Updated **{total_updated}** existing.\n"
            f"Now tracking **{len(all_wallets)}** wallets total."
        )

    return {
        "categories": results,
        "total_new": total_new,
        "total_updated": total_updated,
        "timestamp": datetime.now().isoformat(),
    }


def get_sync_summary() -> str:
    """Get a summary of currently tracked leaderboard wallets."""
    wallets = get_leaderboard_wallets()
    if not wallets:
        return "No leaderboard wallets tracked yet."

    by_cat = {}
    for w in wallets:
        cat = w.get("leaderboard_category", "UNKNOWN")
        if cat not in by_cat:
            by_cat[cat] = []
        by_cat[cat].append(w)

    lines = ["Leaderboard Wallets:"]
    for cat, ws in sorted(by_cat.items()):
        lines.append(f"\n  {cat}:")
        for w in sorted(ws, key=lambda x: x.get("leaderboard_rank", 999)):
            rank = w.get("leaderboard_rank", "?")
            name = w.get("nickname", w["address"][:8])
            score = w.get("insider_score", "?")
            lines.append(f"    #{rank} {name} (score: {score})")

    return "\n".join(lines)


if __name__ == "__main__":
    # Run sync when called directly
    init_db()
    results = sync_all_leaderboards(notify=False)
    print()
    print(get_sync_summary())
