# polymarket_wave_scanner.py
"""
Polymarket Wave Trading Scanner (Production)
Detects price spikes, dips, and trading opportunities.
Integrates with database logging, Discord notifications, and graceful shutdown.
"""

import os
import signal
import sys
import time
import threading
import requests
from datetime import datetime, timedelta
from typing import List, Dict, Optional
from dotenv import load_dotenv

from database import (
    init_db, log_opportunity, get_opportunity_counts,
    get_market_state, upsert_market_state, should_notify, mark_notified,
    get_insider_positions_for_market
)
from notifications import (
    send_opportunity_alert, send_error_alert, send_daily_summary, send_info
)

load_dotenv()


# --- Pattern Analysis Helpers ---

def get_price_tier(price: float) -> str:
    """Categorize price into tiers based on profitability analysis."""
    if price < 0.02:
        return "very_cheap"  # <2c - highest potential (avg 3.6x)
    elif price < 0.05:
        return "cheap"       # 2-5c - good potential (avg 2.8x)
    elif price < 0.10:
        return "low"         # 5-10c
    elif price < 0.25:
        return "medium"      # 10-25c
    else:
        return "high"        # 25c+


def get_market_category(question: str) -> str:
    """Categorize market by type based on question text."""
    q = question.lower()
    if any(x in q for x in ['nfl', 'nba', 'mlb', 'nhl', 'super bowl', 'mvp',
                             'rookie', 'coach of the year', 'comeback player',
                             'playoff', 'championship', 'win the']):
        return "Sports"
    if any(x in q for x in ['trump', 'deport', 'elon', 'biden', 'election',
                             'president', 'congress', 'senate', 'governor',
                             'republican', 'democrat', 'vote', 'impeach']):
        return "Politics"
    if any(x in q for x in ['bitcoin', 'crypto', 'eth', 'btc', 'solana',
                             'ethereum', 'token', 'coin']):
        return "Crypto"
    if any(x in q for x in ['fed', 'rate', 'inflation', 'gdp', 'recession',
                             'unemployment', 'jobs report', 'cpi']):
        return "Economics"
    if any(x in q for x in ['sentenced', 'trial', 'verdict', 'convicted',
                             'lawsuit', 'court', 'judge', 'prison', 'guilty']):
        return "Legal"
    if any(x in q for x in ['perform', 'halftime', 'oscar', 'grammy', 'emmy',
                             'celebrity', 'album', 'movie', 'award show']):
        return "Entertainment"
    return "Other"


def get_time_window(hour: int) -> str:
    """Categorize current hour into trading windows."""
    # Based on analysis: overnight buys (21-07) tend to exit profitably
    # Peak sell window is around 15:00
    if 21 <= hour or hour < 7:
        return "overnight"    # Best buy window
    elif 7 <= hour < 12:
        return "morning"
    elif 12 <= hour < 17:
        return "afternoon"    # Peak sell window (esp 15:00)
    else:
        return "evening"


def is_high_potential(signal_type: str, price: float, category: str,
                      hour: int) -> bool:
    """
    Flag high-potential opportunities based on pattern analysis:
    - DIP signals at very cheap/cheap prices
    - Legal/Politics categories (highest avg profits)
    - Overnight buy window
    """
    # Only flag DIP (buy) signals for high potential
    if signal_type != "DIP":
        return False

    score = 0

    # Price tier scoring
    if price < 0.02:
        score += 3  # Very cheap - highest multiple
    elif price < 0.05:
        score += 2  # Cheap - good multiple

    # Category scoring (based on avg profit analysis)
    if category == "Legal":
        score += 3  # 745% avg profit
    elif category == "Politics":
        score += 2  # 129% avg profit, most volume

    # Time window scoring
    if 21 <= hour or hour < 7:
        score += 2  # Overnight buys have best outcomes
    elif 3 <= hour <= 7:
        score += 1  # Early morning particularly good

    # High potential if score >= 4
    return score >= 4


# --- Configuration from env vars ---
SCAN_INTERVAL = int(os.getenv("SCAN_INTERVAL", "60"))
SPIKE_THRESHOLD = float(os.getenv("SPIKE_THRESHOLD", "0.15"))
MIN_VOLUME = float(os.getenv("MIN_VOLUME", "5500"))
STATUS_INTERVAL = 600  # Log status every 10 minutes
DAILY_SUMMARY_HOUR = 9  # Send daily summary at 9 AM


class ScannerStats:
    """Tracks scanner runtime statistics."""

    def __init__(self):
        self.start_time = datetime.now()
        self.total_scans = 0
        self.total_opportunities = 0
        self.opportunities_by_type: Dict[str, int] = {}
        self.markets_scanned = 0
        self.errors = 0
        self.last_scan_time: Optional[datetime] = None
        self.price_cache_size = 0
        self._last_daily_summary: Optional[datetime] = None

    @property
    def uptime_hours(self) -> float:
        return (datetime.now() - self.start_time).total_seconds() / 3600

    def record_opportunity(self, signal_type: str):
        self.total_opportunities += 1
        self.opportunities_by_type[signal_type] = (
            self.opportunities_by_type.get(signal_type, 0) + 1
        )

    def format_status(self) -> str:
        return (
            f"[STATUS] Uptime: {self.uptime_hours:.1f}h | "
            f"Scans: {self.total_scans} | "
            f"Opportunities: {self.total_opportunities} | "
            f"Markets: {self.markets_scanned} | "
            f"Errors: {self.errors} | "
            f"Cache: {self.price_cache_size} prices"
        )


def fetch_with_retry(url: str, params: dict = None, max_retries: int = 3,
                     timeout: int = 15) -> Optional[requests.Response]:
    """Fetch URL with exponential backoff retry logic."""
    for attempt in range(max_retries):
        try:
            resp = requests.get(url, params=params, timeout=timeout)
            resp.raise_for_status()
            return resp
        except requests.exceptions.Timeout:
            wait = 2 ** attempt
            print(f"  [RETRY] Timeout on attempt {attempt + 1}/{max_retries}, waiting {wait}s...")
            time.sleep(wait)
        except requests.exceptions.HTTPError as e:
            if resp.status_code == 429:  # Rate limited
                wait = 2 ** (attempt + 2)
                print(f"  [RETRY] Rate limited, waiting {wait}s...")
                time.sleep(wait)
            else:
                print(f"  [ERROR] HTTP {resp.status_code}: {e}")
                return None
        except requests.exceptions.ConnectionError:
            wait = 2 ** (attempt + 1)
            print(f"  [RETRY] Connection error, attempt {attempt + 1}/{max_retries}, waiting {wait}s...")
            time.sleep(wait)
        except Exception as e:
            print(f"  [ERROR] Unexpected: {e}")
            return None
    print(f"  [FAILED] All {max_retries} retry attempts exhausted for {url}")
    return None


class PolymarketWaveScanner:
    """
    Production wave scanner with database logging, notifications,
    retry logic, and graceful shutdown.
    """

    def __init__(self):
        self.base_url = "https://gamma-api.polymarket.com"
        self.price_history: Dict[str, List[tuple]] = {}
        self.tracked_markets: Dict[str, Dict] = {}  # {market_id: market_info}
        self.last_market_refresh: Optional[datetime] = None
        self.stats = ScannerStats()
        self._shutdown = threading.Event()
        self.intelligence_queue = None  # Set externally by orchestrator
        self._register_signals()

    def _register_signals(self):
        """Register signal handlers for graceful shutdown (main thread only)."""
        if threading.current_thread() is threading.main_thread():
            signal.signal(signal.SIGINT, self._handle_shutdown)
            signal.signal(signal.SIGTERM, self._handle_shutdown)

    def _handle_shutdown(self, signum, frame):
        """Handle shutdown signal."""
        sig_name = "SIGINT" if signum == signal.SIGINT else "SIGTERM"
        print(f"\n[SHUTDOWN] Received {sig_name}. Shutting down gracefully...")
        self._shutdown.set()

    @property
    def should_stop(self) -> bool:
        return self._shutdown.is_set()

    def fetch_markets(self, limit: int = 1500) -> List[Dict]:
        """Fetch active markets sorted by volume (highest first)."""
        resp = fetch_with_retry(
            f"{self.base_url}/markets",
            params={
                "closed": False,
                "limit": limit,
                "order": "volumeNum",
                "ascending": False,
            }
        )
        if resp:
            data = resp.json()
            if isinstance(data, list):
                return data
            return data.get("data", [])
        return []

    def refresh_market_list(self) -> int:
        """
        Refresh the list of tracked markets (top 1500 by volume).
        Clears price history for markets no longer in the top 1500.
        Returns number of markets now being tracked.
        """
        markets = self.fetch_markets(limit=1500)
        if not markets:
            return len(self.tracked_markets)

        # Build new tracked markets dict
        new_tracked = {}
        for market in markets:
            market_id = market.get("conditionId") or market.get("condition_id") or market.get("id")
            if market_id:
                new_tracked[str(market_id)] = {
                    "question": market.get("question", ""),
                    "volume": market.get("volume", 0),
                }

        # Find markets that dropped out of top 1500
        old_ids = set(self.tracked_markets.keys())
        new_ids = set(new_tracked.keys())
        dropped = old_ids - new_ids
        added = new_ids - old_ids

        # Clear price history for dropped markets
        for market_id in dropped:
            if market_id in self.price_history:
                del self.price_history[market_id]

        self.tracked_markets = new_tracked
        self.last_market_refresh = datetime.now()

        if dropped or added:
            print(f"[MARKETS] Refreshed: {len(new_tracked)} tracked, "
                  f"+{len(added)} added, -{len(dropped)} dropped")

        return len(new_tracked)

    def should_refresh_markets(self) -> bool:
        """Check if we should refresh the market list (daily or on startup)."""
        if self.last_market_refresh is None:
            return True
        # Refresh if it's been more than 24 hours
        return (datetime.now() - self.last_market_refresh).total_seconds() > 86400

    def get_market_price(self, market: Dict) -> Optional[float]:
        """
        Extract current price from market data.
        Uses outcomePrices from Gamma API (no CLOB needed for scanning).
        """
        try:
            # Gamma API often includes prices directly
            prices_str = market.get("outcomePrices")
            if prices_str:
                import json
                prices = json.loads(prices_str) if isinstance(prices_str, str) else prices_str
                if prices and len(prices) > 0:
                    return float(prices[0])

            # Fallback: bestBid/bestAsk from outcomes
            outcomes = market.get("outcomes", [])
            if outcomes and isinstance(outcomes[0], dict):
                price = outcomes[0].get("price")
                if price:
                    return float(price)

            return None
        except (ValueError, TypeError, IndexError):
            return None

    def track_price(self, market_id: str, price: float):
        """Track price history for a market."""
        now = datetime.now()
        if market_id not in self.price_history:
            self.price_history[market_id] = []

        self.price_history[market_id].append((now, price))

        # Keep only last 2 hours of history
        cutoff = now - timedelta(hours=2)
        self.price_history[market_id] = [
            (ts, p) for ts, p in self.price_history[market_id] if ts > cutoff
        ]
        self.stats.price_cache_size = sum(
            len(v) for v in self.price_history.values()
        )

    def detect_spike(self, market_id: str, current_price: float) -> Optional[Dict]:
        """Detect price spike (>threshold increase in 1 hour)."""
        history = self.price_history.get(market_id, [])
        if len(history) < 3:
            return None

        one_hour_ago = datetime.now() - timedelta(hours=1)
        recent_prices = [p for ts, p in history if ts > one_hour_ago]
        if not recent_prices or len(recent_prices) < 2:
            return None

        min_recent = min(recent_prices)
        if min_recent <= 0:
            return None

        change = (current_price - min_recent) / min_recent
        if change >= SPIKE_THRESHOLD:
            return {
                "signal_type": "SPIKE",
                "action": "SELL",
                "current_price": current_price,
                "previous_price": min_recent,
                "price_change_pct": change * 100,
                "confidence": "HIGH" if change > 0.25 else "MEDIUM",
            }
        return None

    def detect_dip(self, market_id: str, current_price: float) -> Optional[Dict]:
        """Detect price dip (>threshold decrease in 1 hour)."""
        history = self.price_history.get(market_id, [])
        if len(history) < 3:
            return None

        one_hour_ago = datetime.now() - timedelta(hours=1)
        recent_prices = [p for ts, p in history if ts > one_hour_ago]
        if not recent_prices or len(recent_prices) < 2:
            return None

        max_recent = max(recent_prices)
        if max_recent <= 0:
            return None

        change = (max_recent - current_price) / max_recent
        if change >= SPIKE_THRESHOLD:
            return {
                "signal_type": "DIP",
                "action": "BUY",
                "current_price": current_price,
                "previous_price": max_recent,
                "price_change_pct": -change * 100,
                "confidence": "HIGH" if change > 0.25 else "MEDIUM",
            }
        return None

    def process_market(self, market: Dict) -> Optional[Dict]:
        """Process a single market for opportunities."""
        market_id = market.get("condition_id") or market.get("id")
        if not market_id:
            return None

        # Filter by volume
        try:
            volume = float(market.get("volume", 0) or 0)
        except (ValueError, TypeError):
            volume = 0
        if volume < MIN_VOLUME:
            return None

        # Get price
        price = self.get_market_price(market)
        if not price or price <= 0.01 or price >= 0.99:
            return None  # Skip extreme prices (likely resolved or illiquid)

        # Track
        self.track_price(market_id, price)

        # Detect signals
        signal = self.detect_spike(market_id, price)
        if not signal:
            signal = self.detect_dip(market_id, price)
        if not signal:
            return None

        # Attach market info
        signal["market_id"] = market_id
        signal["market_question"] = market.get("question", "Unknown")
        signal["volume"] = volume
        # Store conditionId for insider position lookup (gamma API uses camelCase)
        signal["condition_id"] = market.get("conditionId") or market.get("condition_id") or ""

        # Compute pattern indicator flags
        current_hour = datetime.now().hour
        signal["price_tier"] = get_price_tier(price)
        signal["market_category"] = get_market_category(signal["market_question"])
        signal["time_window"] = get_time_window(current_hour)
        signal["high_potential"] = is_high_potential(
            signal["signal_type"], price, signal["market_category"], current_hour
        )

        return signal

    def handle_opportunity(self, opp: Dict):
        """Log opportunity to DB and send Discord notification (if state changed)."""
        market_id = opp["market_id"]

        # Check for insider interest in this market
        # The market_id from gamma-api is numeric, but insider_positions uses conditionId
        # We need to look up by conditionId which is in the market data
        condition_id = opp.get("condition_id", "")
        insider_positions = []
        if condition_id:
            try:
                insider_positions = get_insider_positions_for_market(condition_id)
            except Exception:
                pass  # Don't fail if insider check fails

        # Add insider info to opportunity
        if insider_positions:
            opp["insider_count"] = len(insider_positions)
            opp["insider_names"] = [p.get("wallet_nickname", "?") for p in insider_positions[:3]]
            opp["insider_max_score"] = max(p.get("insider_score", 0) for p in insider_positions)
        else:
            opp["insider_count"] = 0

        # Determine new status based on signal type
        if opp["signal_type"] == "DIP":
            new_status = "BUY_INDICATED"
        else:  # SPIKE
            # Check if we're HOLDING - if so, this is a sell signal
            current_state = get_market_state(market_id)
            if current_state and current_state.get("status") == "HOLDING":
                new_status = "SELL_INDICATED"
            else:
                new_status = "SELL_INDICATED"  # Still track it even if not holding

        # Check if we should notify (state changed since last notification)
        notify = should_notify(market_id, new_status)

        # Update market state
        try:
            upsert_market_state(
                market_id=market_id,
                market_question=opp["market_question"],
                status=new_status,
                status_price=opp["current_price"]
            )
        except Exception as e:
            print(f"  [STATE ERROR] Failed to update market state: {e}")

        # Always log to opportunities table (for historical analysis)
        try:
            log_opportunity(
                market_id=opp["market_id"],
                market_question=opp["market_question"],
                signal_type=opp["signal_type"],
                strategy="wave",
                action=opp["action"],
                current_price=opp["current_price"],
                previous_price=opp["previous_price"],
                price_change_pct=opp["price_change_pct"],
                volume=opp["volume"],
                confidence=opp["confidence"],
                price_tier=opp.get("price_tier"),
                market_category=opp.get("market_category"),
                time_window=opp.get("time_window"),
                high_potential=opp.get("high_potential", False),
            )
        except Exception as e:
            print(f"  [DB ERROR] Failed to log opportunity: {e}")

        # Only send Discord notification if state changed
        if notify:
            try:
                send_opportunity_alert(
                    market_question=opp["market_question"],
                    signal_type=opp["signal_type"],
                    action=opp["action"],
                    current_price=opp["current_price"] * 100,  # Convert to cents
                    price_change_pct=opp["price_change_pct"],
                    confidence=opp["confidence"],
                    volume=opp["volume"],
                    strategy="wave",
                    price_tier=opp.get("price_tier"),
                    market_category=opp.get("market_category"),
                    time_window=opp.get("time_window"),
                    high_potential=opp.get("high_potential", False),
                    insider_count=opp.get("insider_count", 0),
                    insider_names=opp.get("insider_names", []),
                )
                # Mark that we notified for this status
                mark_notified(market_id, new_status)
            except Exception as e:
                print(f"  [NOTIFY ERROR] Failed to send alert: {e}")

        # Queue high-potential opportunities for Claude intelligence analysis
        if opp.get("high_potential") and self.intelligence_queue is not None:
            try:
                self.intelligence_queue.put_nowait(opp)
            except Exception:
                pass  # Queue full or error - don't block scanner

        # Console output
        notify_status = "NOTIFIED" if notify else "suppressed"
        hp_flag = " *HP*" if opp.get("high_potential") else ""
        insider_flag = f" [INS:{opp['insider_count']}]" if opp.get("insider_count", 0) > 0 else ""
        print(
            f"  {opp['signal_type']:5} | "
            f"{opp['market_question'][:45]}... | "
            f"{opp['price_change_pct']:+.1f}% | "
            f"{opp['action']} @ {opp['current_price']*100:.1f}c | "
            f"[{notify_status}]{hp_flag}{insider_flag}"
        )
        self.stats.record_opportunity(opp["signal_type"])

    def run_scan(self) -> int:
        """Run a single scan cycle. Returns number of opportunities found."""
        markets = self.fetch_markets()
        if not markets:
            return 0

        self.stats.markets_scanned = len(markets)
        opportunities_found = 0

        for market in markets:
            if self.should_stop:
                break
            opp = self.process_market(market)
            if opp:
                self.handle_opportunity(opp)
                opportunities_found += 1

        self.stats.total_scans += 1
        self.stats.last_scan_time = datetime.now()
        return opportunities_found

    def maybe_send_daily_summary(self):
        """Send daily summary at configured hour."""
        now = datetime.now()
        if now.hour != DAILY_SUMMARY_HOUR:
            return
        if (self.stats._last_daily_summary and
                self.stats._last_daily_summary.date() == now.date()):
            return

        self.stats._last_daily_summary = now
        try:
            db_counts = get_opportunity_counts(hours=24)
            send_daily_summary(
                uptime_hours=self.stats.uptime_hours,
                total_scans=self.stats.total_scans,
                opportunities=db_counts or self.stats.opportunities_by_type,
                errors=self.stats.errors,
                markets_scanned=self.stats.markets_scanned,
            )
            print("[DAILY] Summary sent to Discord")
        except Exception as e:
            print(f"[DAILY] Failed to send summary: {e}")

    def maybe_log_status(self, last_status_time: datetime) -> datetime:
        """Log status to console every STATUS_INTERVAL seconds."""
        now = datetime.now()
        if (now - last_status_time).total_seconds() >= STATUS_INTERVAL:
            print(self.stats.format_status())
            return now
        return last_status_time

    def run(self):
        """Main scanner loop with graceful shutdown."""
        # Initialize database
        init_db()

        print("=" * 70)
        print("POLYMARKET WAVE SCANNER (Production)")
        print("=" * 70)
        print(f"  Scan interval: {SCAN_INTERVAL}s")
        print(f"  Spike threshold: {SPIKE_THRESHOLD*100:.0f}%")
        print(f"  Min volume: ${MIN_VOLUME:,.0f}")
        print(f"  Status every: {STATUS_INTERVAL}s")
        print(f"  Daily summary at: {DAILY_SUMMARY_HOUR}:00")
        print(f"  Market refresh: daily")
        print("=" * 70)
        print()

        # Initial market list refresh
        num_markets = self.refresh_market_list()
        print(f"[STARTUP] Loaded {num_markets} markets to track")
        print()

        # Notify startup
        send_info("Scanner Started", f"Wave scanner online. Tracking {num_markets} markets.")

        last_status = datetime.now()

        while not self.should_stop:
            try:
                # Check if we need to refresh market list (daily)
                if self.should_refresh_markets():
                    self.refresh_market_list()

                scan_start = time.time()
                found = self.run_scan()

                if found:
                    print(f"[{datetime.now().strftime('%H:%M:%S')}] {found} opportunity(ies) detected")
                else:
                    ts = datetime.now().strftime('%H:%M:%S')
                    print(f"[{ts}] Scan #{self.stats.total_scans} complete. No signals.", end="\r")

                # Periodic status
                last_status = self.maybe_log_status(last_status)

                # Daily summary
                self.maybe_send_daily_summary()

                # Wait for next scan (interruptible)
                elapsed = time.time() - scan_start
                wait = max(0, SCAN_INTERVAL - elapsed)
                if wait > 0 and not self.should_stop:
                    self._shutdown.wait(timeout=wait)

            except Exception as e:
                self.stats.errors += 1
                error_msg = str(e)
                print(f"\n[ERROR] Scan failed: {error_msg}")
                try:
                    import traceback
                    send_error_alert(error_msg, context="wave_scanner",
                                     stack_trace=traceback.format_exc())
                except Exception:
                    pass
                # Wait before retry
                if not self.should_stop:
                    self._shutdown.wait(timeout=SCAN_INTERVAL)

        # Clean shutdown
        print("\n" + "=" * 70)
        print("[SHUTDOWN] Final stats:")
        print(self.stats.format_status())
        print("=" * 70)
        send_info("Scanner Stopped", self.stats.format_status())


def main():
    scanner = PolymarketWaveScanner()
    scanner.run()


if __name__ == "__main__":
    main()
