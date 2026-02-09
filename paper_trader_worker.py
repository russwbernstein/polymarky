# paper_trader_worker.py
"""
15-Minute Crypto Premium Capture Paper Trader (Background Worker)

Monitors Polymarket 15-minute crypto markets, auto-enters paper positions
when entry conditions are met, tracks live P&L, and exits on premium
capture, emergency timeout, or market resolution.

Strategy: CONVICTION only
  - Buy the heavily-favored side (80-95 cents), hold to resolution
  - Close at < 2 min remaining using live prices as resolution proxy
  - Legacy BOTH_SIDES positions still managed if any remain open

Note: These "Up or Down" binary markets always have combined ~= 1.00,
so pricing uses live CLOB API midpoints, not cached Gamma API snapshots.
"""

import json
import os
import threading
import time
import requests
from datetime import datetime, timezone
from typing import Dict, List, Optional
from dotenv import load_dotenv

from database import (
    init_db, insert_paper_position, get_open_paper_positions,
    has_paper_position, update_paper_position_prices,
    mark_paper_side_sold, rebuy_paper_side, close_paper_position,
    emergency_close_paper_position, log_price_snapshot,
    polymarket_fee, add_position_fees, set_paper_position_order_id,
    get_current_session, get_open_conviction_position, add_conviction_shares,
    activate_recovery_ladder, has_completed_position,
    get_total_paper_exposure, get_market_exposure, count_open_paper_positions,
)
from notifications import send_info

load_dotenv()

SCAN_INTERVAL = int(os.getenv("PAPER_SCAN_INTERVAL", "1"))
POSITION_SIZE = float(os.getenv("PAPER_POSITION_SIZE", "1.0"))  # $ per side
GAMMA_API = "https://gamma-api.polymarket.com"
CLOB_API = "https://clob.polymarket.com"

# Legacy BOTH_SIDES constants (unused — kept for reference; still governs any leftover open positions)
MAX_SPREAD = 0.10       # |YES - NO| <= 10 cents
MAX_COMBINED = 1.03     # YES + NO <= $1.03
MIN_TIME_REMAINING = 300   # 5 minutes (seconds)
MAX_TIME_REMAINING = 1200  # 20 minutes — allows entry ~5 min before market starts
PREMIUM_SIDE_GAIN = 1.10           # Side must be up 10%+ from entry to sell

EMERGENCY_TIME = 120               # 2 minutes remaining = emergency exit

# Conviction entry — buy only the heavily-favored side, hold to resolution
CONVICTION_MIN_PRICE = 0.78        # Side must be >= 78 cents to qualify (0.70-0.79 was net negative)
CONVICTION_MAX_PRICE = 0.99        # Don't buy above 99 cents (0.90-0.95 band is ~breakeven)
CONVICTION_MIN_TIME = .1           # Don't enter in final .1s (always enter! never too late)
CONVICTION_MAX_TIME = 540          # Don't enter if > 540s remain (wait 6m for direction to establish)

# Recovery ladder — when conviction fails, switch to active laddering
RECOVERY_TRIGGER_PRICE = 0.45     # Held side drops below this → buy other side & start laddering

# 15-minute crypto markets use deterministic slug pattern on Polymarket:
#   {crypto}-updown-15m-{unix_timestamp}
# where timestamp is at 900-second (15-min) boundaries.
# Each event has 1 market with YES (up) / NO (down) outcomes.
CRYPTO_SLUGS = ["btc", "eth", "sol", "xrp"]
CRYPTO_NAMES = {"btc": "BTC", "eth": "ETH", "sol": "SOL", "xrp": "XRP"}
INTERVAL_SECONDS = 900  # 15 minutes

# --- Dynamic Position Sizing ---
# Exposure caps
MAX_PER_MARKET = float(os.getenv("PAPER_MAX_PER_MARKET", "50"))     # $50 max per market
MAX_TOTAL_EXPOSURE = float(os.getenv("PAPER_MAX_EXPOSURE", "200"))   # $200 total exposure
MAX_CONCURRENT = int(os.getenv("PAPER_MAX_CONCURRENT", "10"))        # 10 positions max


def calculate_confidence_score(side: str, prices: Dict, time_remaining: float) -> int:
    """
    Calculate 0-100 confidence score for a CONVICTION entry.
    Higher score = stronger signal = larger position.

    Signals:
      1. Entry price quality (0-50): sweet spot is 85-95c
      2. Time remaining (0-30): sweet spot is 3-6 min (direction established)
      3. Market health (0-20): combined near 1.00 = healthy book
    """
    score = 0
    buy_price = prices["yes_price"] if side == "YES" else prices["no_price"]

    # Signal 1: Entry price quality (0-50 pts)
    # 85-95c is the sweet spot: high probability + decent profit margin
    if 0.85 <= buy_price <= 0.95:
        score += 50   # Optimal conviction zone
    elif 0.80 <= buy_price < 0.85:
        score += 35   # Good conviction, slightly less certain
    elif 0.95 < buy_price <= 0.99:
        score += 30   # Very high probability but thin margin
    elif 0.78 <= buy_price < 0.80:
        score += 15   # Borderline conviction

    # Signal 2: Time remaining (0-30 pts)
    time_min = time_remaining / 60
    if 3 <= time_min <= 6:
        score += 20   # Direction well-established, good execution window
    elif 6 < time_min <= 8:
        score += 15   # Still establishing
    elif 1 <= time_min < 3:
        score += 30   # Late entry, clear direction but less time
    elif 8 < time_min <= 9:
        score += 10   # Earliest allowed, direction least certain

    # Signal 3: Market health (0-20 pts)
    # Combined near 1.00 = healthy order book, tight spread
    combined = prices["combined"]
    if combined <= 1.02:
        score += 20 # Tight, healthy market
    elif 1.02 < combined <= 1.05:
        score += 15 # Normal
    elif 1.05 < combined <= 1.10:
        score += 10 # Some overpricing
    # > 1.10: 0 pts — significant overpricing

    return min(score, 100)


def score_to_base_size(confidence_score: int) -> float:
    """
    Map confidence score to position size via continuous linear scale.
    score 0 → 0.5x, score 100 → 2.0x, every point = +0.015x.
    Never returns 0 — if should_enter_conviction approved it, we trade.
    """
    if confidence_score<=50: 
        multiplier = confidence_score/100
    else: 
        multiplier = confidence_score/(100-(confidence_score-50))
    return POSITION_SIZE * multiplier


def apply_exposure_limits(proposed_size: float, market_id: str,
                          session_id: int = None) -> float:
    """Ensure we don't exceed risk limits. Returns adjusted size (may be 0)."""
    # Check concurrent position limit
    if count_open_paper_positions(session_id) >= MAX_CONCURRENT:
        return 0

    # Check per-market exposure
    market_exposure = get_market_exposure(market_id)
    if market_exposure + proposed_size > MAX_PER_MARKET:
        proposed_size = MAX_PER_MARKET - market_exposure

    # Check total exposure
    total_exposure = get_total_paper_exposure(session_id)
    if total_exposure + proposed_size > MAX_TOTAL_EXPOSURE:
        proposed_size = MAX_TOTAL_EXPOSURE - total_exposure

    return max(proposed_size, 0)


def calculate_position_size(side: str, prices: Dict, time_remaining: float,
                            market_id: str, session_id: int = None) -> tuple:
    """
    Full sizing pipeline for CONVICTION entries.
    Returns (size_per_side, confidence_score).
    Size is in dollars for ONE side.
    """
    # Step 1: Confidence score
    confidence = calculate_confidence_score(side, prices, time_remaining)

    # Step 2: Map to base size
    base_size = score_to_base_size(confidence)
    if base_size == 0:
        return (0, confidence)

    # Step 3: Exposure limits
    final_size = apply_exposure_limits(base_size, market_id, session_id)

    # Step 4: Round to nearest cent
    final_size = round(final_size, 2)

    return (final_size, confidence)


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


def get_clob_token_ids(market: Dict) -> Optional[List[str]]:
    """
    Extract CLOB token IDs from a Gamma API market object.
    Returns [yes_token_id, no_token_id] or None.
    The clobTokenIds field is a JSON string like '["123...", "456..."]'.
    Index 0 = YES/Up token, Index 1 = NO/Down token.
    """
    raw = market.get("clobTokenIds")
    if not raw:
        return None
    try:
        ids = json.loads(raw) if isinstance(raw, str) else raw
        if isinstance(ids, list) and len(ids) >= 2:
            return ids
    except (ValueError, json.JSONDecodeError):
        pass
    return None


def get_live_clob_prices(token_ids: List[str]) -> Optional[Dict]:
    """
    Fetch real-time midpoint prices from the CLOB API.
    token_ids: [yes_token_id, no_token_id]
    Returns dict with yes_price, no_price, combined, or None.
    """
    try:
        yes_resp = requests.get(
            f"{CLOB_API}/midpoint",
            params={"token_id": token_ids[0]},
            timeout=8,
        )
        no_resp = requests.get(
            f"{CLOB_API}/midpoint",
            params={"token_id": token_ids[1]},
            timeout=8,
        )
        if yes_resp.ok and no_resp.ok:
            yes_price = float(yes_resp.json().get("mid", 0))
            no_price = float(no_resp.json().get("mid", 0))
            if yes_price > 0 and no_price > 0:
                return {
                    "yes_price": yes_price,
                    "no_price": no_price,
                    "combined": yes_price + no_price,
                }
    except (ValueError, TypeError, requests.RequestException):
        pass
    return None


def get_market_prices(market: Dict) -> Optional[Dict]:
    """
    Get current prices for a market. Prefers live CLOB midpoint prices
    (real-time) and falls back to Gamma API outcomePrices (cached/stale).
    Returns dict with yes_price, no_price, combined, or None.
    """
    # Try CLOB first for real-time prices
    token_ids = get_clob_token_ids(market)
    if token_ids:
        live = get_live_clob_prices(token_ids)
        if live:
            return live

    # Fallback: Gamma API snapshot (may be stale)
    try:
        prices_str = market.get("outcomePrices")
        if prices_str:
            prices = json.loads(prices_str) if isinstance(prices_str, str) else prices_str
            if prices and len(prices) >= 2:
                yes_price = float(prices[0])
                no_price = float(prices[1])
                return {
                    "yes_price": yes_price,
                    "no_price": no_price,
                    "combined": yes_price + no_price,
                }
    except (ValueError, TypeError, IndexError, json.JSONDecodeError):
        pass
    return None


def estimate_time_remaining(market: Dict) -> Optional[float]:
    """
    Estimate seconds remaining until market closes.
    Uses endDate or endDateIso from gamma API.
    """
    end_str = market.get("endDate") or market.get("endDateIso")
    if not end_str:
        return None
    try:
        if "T" in str(end_str):
            end_dt = datetime.fromisoformat(str(end_str).replace("Z", "+00:00"))
        else:
            end_dt = datetime.fromtimestamp(float(end_str), tz=timezone.utc)

        now = datetime.now(timezone.utc)
        remaining = (end_dt - now).total_seconds()
        return max(0, remaining)
    except (ValueError, TypeError, OSError):
        return None


def extract_crypto_symbol(question: str) -> str:
    """Extract the crypto symbol from a market question."""
    q = question.lower()
    if "bitcoin" in q or "btc" in q:
        return "BTC"
    if "ethereum" in q or "eth" in q:
        return "ETH"
    if "solana" in q or "sol" in q:
        return "SOL"
    if "xrp" in q or "ripple" in q:
        return "XRP"
    return "CRYPTO"


def discover_15min_markets(look_ahead_minutes: int = 120) -> List[Dict]:
    """
    Discover 15-minute crypto markets using Polymarket's deterministic slug pattern.

    Markets use slugs like: btc-updown-15m-{unix_timestamp}
    where timestamp falls on 900-second boundaries.
    Each event has 1 market with YES (up) / NO (down) outcomes.

    We probe timestamps from 30 min ago to look_ahead_minutes into the future,
    for each crypto prefix (btc, eth, sol).
    """
    now_ts = int(datetime.now(timezone.utc).timestamp())
    markets = []
    seen_cids = set()

    # Scan from 30 min ago to look_ahead_minutes in the future
    start_ts = ((now_ts - 1800) // INTERVAL_SECONDS) * INTERVAL_SECONDS
    end_ts = now_ts + look_ahead_minutes * 60

    for boundary_ts in range(start_ts, end_ts, INTERVAL_SECONDS):
        for prefix in CRYPTO_SLUGS:
            slug = f"{prefix}-updown-15m-{boundary_ts}"

            resp = fetch_with_retry(
                f"{GAMMA_API}/events",
                params={"slug": slug},
                timeout=10,
                max_retries=1,  # Don't retry hard; many slugs will 404
            )
            if not resp:
                continue

            try:
                data = resp.json()
                events = data if isinstance(data, list) else data.get("data", [])
            except (ValueError, json.JSONDecodeError):
                continue

            for event in events:
                event_markets = event.get("markets", [])
                for m in event_markets:
                    cid = m.get("conditionId") or m.get("condition_id")
                    if not cid or cid in seen_cids:
                        continue
                    if m.get("closed"):
                        continue  # Skip already resolved

                    seen_cids.add(cid)
                    # Attach crypto prefix for easy identification
                    m["_crypto_prefix"] = prefix
                    m["_slug"] = slug
                    markets.append(m)

    return markets


class PaperTrader:
    """
    Background worker that monitors 15-minute crypto markets
    and executes paper trades automatically.
    """

    def __init__(self, shutdown_event: threading.Event = None, live_mode: bool = False):
        self._shutdown = shutdown_event or threading.Event()
        self._paused = threading.Event()  # Not set = running
        self.scan_count = 0
        self.markets_found = 0
        self._market_cache: Dict[str, Dict] = {}  # conditionId -> market data
        self._token_cache: Dict[str, List[str]] = {}  # conditionId -> [yes_token, no_token]
        self._last_discovery: Optional[datetime] = None
        self._known_markets: List[Dict] = []  # Cached list from last discovery
        self._discovery_interval = 60  # Re-discover markets every 60 seconds
        self._live_mode = False
        self._clob_client = None
        # Session tracking
        session = get_current_session()
        self._session_id = session["id"]
        if live_mode:
            self._init_clob_client()

    @property
    def session_id(self) -> int:
        return self._session_id

    def set_session_id(self, new_id: int):
        self._session_id = new_id

    @property
    def is_paused(self) -> bool:
        return self._paused.is_set()

    def pause(self):
        self._paused.set()
        print("[PAPER TRADER] Paused")

    def resume(self):
        self._paused.clear()
        print("[PAPER TRADER] Resumed")

    def _init_clob_client(self):
        """Initialize the CLOB client for live trading."""
        try:
            from py_clob_client.client import ClobClient
            from py_clob_client.clob_types import ApiCreds

            # Ensure .env from polymarket dir is loaded (CWD may differ)
            _dir = os.path.dirname(os.path.abspath(__file__))
            load_dotenv(os.path.join(_dir, ".env"))

            private_key = os.getenv("POLYMARKET_PRIVATE_KEY")
            if not private_key:
                print("[LIVE] WARNING: POLYMARKET_PRIVATE_KEY not set — live trading disabled")
                return

            funder = os.getenv("POLYMARKET_FUNDER_ADDRESS")

            host = "https://clob.polymarket.com"
            chain_id = 137  # Polygon mainnet

            # signature_type: 0=EOA, 1=POLY_PROXY, 2=POLY_GNOSIS_SAFE
            sig_type = 1 if funder else None
            self._clob_client = ClobClient(
                host, key=private_key, chain_id=chain_id,
                funder=funder, signature_type=sig_type,
            )
            creds = self._clob_client.create_or_derive_api_creds()
            self._clob_client.set_api_creds(creds)
            self._live_mode = True
            print("[LIVE] CLOB client initialized — live trading ENABLED")
        except ImportError:
            print("[LIVE] WARNING: py-clob-client not installed — live trading disabled")
        except Exception as e:
            print(f"[LIVE] WARNING: CLOB client init failed: {e} — live trading disabled")

    @property
    def live_mode(self) -> bool:
        return self._live_mode

    def set_live_mode(self, enabled: bool):
        """Toggle live trading mode. Initializes CLOB client on first enable."""
        if enabled and not self._clob_client:
            self._init_clob_client()
            if not self._clob_client:
                print("[LIVE] Cannot enable — CLOB client failed to initialize")
                return
        self._live_mode = enabled and self._clob_client is not None
        status = "ENABLED" if self._live_mode else "DISABLED"
        print(f"[LIVE] Live trading {status}")

    def place_live_order(self, token_id: str, price: float, size: float,
                         position_id: int, crypto: str, side: str) -> Optional[str]:
        """
        Place a FOK market buy on the CLOB, retrying until filled or
        conviction no longer holds. Returns order_id or None.
        """
        from py_clob_client.clob_types import MarketOrderArgs, OrderType

        attempt = 0
        current_price = price

        while not self._shutdown.is_set():
            attempt += 1
            try:
                amount = round(size, 2)

                order_args = MarketOrderArgs(
                    token_id=token_id,
                    amount=amount,
                    side="BUY",
                )
                signed_order = self._clob_client.create_market_order(order_args)
                resp = self._clob_client.post_order(signed_order, orderType=OrderType.FOK)

                order_id = None
                if isinstance(resp, dict):
                    order_id = resp.get("orderID") or resp.get("order_id") or resp.get("id")
                elif hasattr(resp, "orderID"):
                    order_id = resp.orderID

                if order_id:
                    print(
                        f"[LIVE ORDER] #{position_id} {crypto} BUY {side} | "
                        f"token={token_id[:12]}... | ${amount:.2f} FOK | "
                        f"attempt #{attempt} | orderID={order_id}"
                    )
                    send_info(
                        "LIVE ORDER FILLED",
                        f"#{position_id} {crypto} BUY {side} "
                        f"${amount:.2f} FOK (attempt #{attempt}) | orderID: {order_id}"
                    )
                    return order_id
                else:
                    print(
                        f"[LIVE ORDER] #{position_id} {crypto} attempt #{attempt} — "
                        f"no order_id in response: {resp}"
                    )

            except Exception as e:
                print(f"[LIVE ORDER] #{position_id} {crypto} attempt #{attempt} failed: {e}")

            # --- Retry: fetch fresh price and check conviction still holds ---
            time.sleep(2)

            # Get fresh midpoint price
            try:
                mid_resp = requests.get(
                    f"{CLOB_API}/midpoint",
                    params={"token_id": token_id},
                    timeout=8,
                )
                if mid_resp.ok:
                    current_price = float(mid_resp.json().get("mid", 0))
                else:
                    print(f"[LIVE ORDER] #{position_id} {crypto} — price fetch failed, retrying...")
                    continue
            except Exception:
                continue

            if not (CONVICTION_MIN_PRICE <= current_price <= CONVICTION_MAX_PRICE):
                print(
                    f"[LIVE ORDER] #{position_id} {crypto} — price moved to "
                    f"{current_price:.2f}, outside conviction range "
                    f"[{CONVICTION_MIN_PRICE}-{CONVICTION_MAX_PRICE}]. Giving up."
                )
                send_info(
                    "LIVE ORDER ABANDONED",
                    f"#{position_id} {crypto} BUY {side} — price {current_price:.2f} "
                    f"left conviction range after {attempt} attempts"
                )
                return None

            print(
                f"[LIVE ORDER] #{position_id} {crypto} — retrying, "
                f"price {current_price:.2f} still in conviction range (attempt #{attempt + 1})"
            )

        return None

    def fetch_15min_crypto_markets(self) -> List[Dict]:
        """
        Fetch all active 15-minute crypto markets using the deterministic
        slug pattern: {crypto}-updown-15m-{unix_timestamp}

        Discovery is expensive (~36 API calls), so we cache results and
        only re-discover every _discovery_interval seconds. Between
        discoveries we refresh prices for known markets individually.
        """
        now = datetime.now(timezone.utc)
        need_discovery = (
            self._last_discovery is None
            or (now - self._last_discovery).total_seconds() > self._discovery_interval
        )

        if need_discovery:
            self._known_markets = discover_15min_markets(look_ahead_minutes=20)
            self._last_discovery = now

            # Rebuild market cache with only fresh/active markets
            active_cids = set()
            for m in self._known_markets:
                cid = m.get("conditionId") or m.get("condition_id") or m.get("id")
                if cid:
                    active_cids.add(cid)
                    self._market_cache[cid] = m
                    token_ids = get_clob_token_ids(m)
                    if token_ids:
                        self._token_cache[cid] = token_ids

            # Remove stale/closed markets from cache (but keep ones with open positions)
            open_position_cids = {
                p["market_id"] for p in get_open_paper_positions()
            }
            stale = [
                cid for cid in self._market_cache
                if cid not in active_cids and cid not in open_position_cids
            ]
            for cid in stale:
                del self._market_cache[cid]
                self._token_cache.pop(cid, None)

        return self._known_markets

    def should_enter(self, market: Dict, prices: Dict, time_remaining: float) -> bool:
        """Check if all entry conditions are met."""
        yes_price = prices["yes_price"]
        no_price = prices["no_price"]
        combined = prices["combined"]

        balanced = abs(yes_price - no_price) <= MAX_SPREAD
        fair_priced = combined <= MAX_COMBINED
        good_timing = MIN_TIME_REMAINING <= time_remaining <= MAX_TIME_REMAINING

        market_id = market.get("conditionId") or market.get("condition_id") or market.get("id")
        already_in = has_paper_position(market_id) if market_id else True

        # Basic liquidity check - prices should be reasonable
        has_liquidity = 0.10 <= yes_price <= 0.90 and 0.10 <= no_price <= 0.90

        return all([balanced, fair_priced, good_timing, not already_in, has_liquidity])

    def enter_position(self, market: Dict, prices: Dict, time_remaining: float):
        """Execute paper trade entry - buy both sides."""
        market_id = market.get("conditionId") or market.get("condition_id") or market.get("id")
        question = market.get("question", "Unknown market")
        crypto = CRYPTO_NAMES.get(market.get("_crypto_prefix", ""), "") or extract_crypto_symbol(question)

        yes_price = prices["yes_price"]
        no_price = prices["no_price"]
        yes_shares = POSITION_SIZE / yes_price
        no_shares = POSITION_SIZE / no_price
        total_cost = POSITION_SIZE * 2
        entry_combined = yes_price + no_price

        row_id = insert_paper_position(
            market_id=market_id,
            market_question=question,
            crypto=crypto,
            yes_entry_price=yes_price,
            yes_shares=yes_shares,
            no_entry_price=no_price,
            no_shares=no_shares,
            total_cost=total_cost,
            entry_combined=entry_combined,
            time_remaining=time_remaining,
            session_id=self._session_id,
        )

        # Track entry fees (buy YES + buy NO)
        entry_fees = polymarket_fee(POSITION_SIZE, yes_price) + polymarket_fee(POSITION_SIZE, no_price)
        add_position_fees(row_id, entry_fees)

        minutes_left = time_remaining / 60
        print(
            f"[PAPER ENTER] #{row_id} {crypto} | "
            f"YES {yes_price:.2f} ({yes_shares:.1f}sh) | "
            f"NO {no_price:.2f} ({no_shares:.1f}sh) | "
            f"Combined {entry_combined:.2f} | "
            f"{minutes_left:.1f}m left | fee ${entry_fees:.3f}"
        )

    def should_enter_conviction(self, market: Dict, prices: Dict, time_remaining: float) -> Optional[str]:
        """
        Check if a single-side conviction entry is warranted.
        Returns 'YES' or 'NO' (the side to buy), or None.

        Allows hedge entries: if we already have a position and the OTHER
        side now qualifies, we can buy it too. Prevents duplicate buys on
        the same side via last_conviction_side tracking.
        """
        market_id = market.get("conditionId") or market.get("condition_id") or market.get("id")
        if not market_id:
            return None

        if not (CONVICTION_MIN_TIME <= time_remaining <= CONVICTION_MAX_TIME):
            return None

        # Don't re-enter a market we already traded and closed
        if has_completed_position(market_id):
            return None

        yes_price = prices["yes_price"]
        no_price = prices["no_price"]

        # Determine which side qualifies
        qualifying_side = None
        if CONVICTION_MIN_PRICE <= yes_price <= CONVICTION_MAX_PRICE and yes_price > no_price:
            qualifying_side = "YES"
        elif CONVICTION_MIN_PRICE <= no_price <= CONVICTION_MAX_PRICE and no_price > yes_price:
            qualifying_side = "NO"

        if not qualifying_side:
            return None

        # Check existing position
        existing = get_open_conviction_position(market_id)
        if not existing:
            # Fresh entry
            return qualifying_side

        # Hedge: only allow if qualifying side differs from last bought side
        last_side = existing.get("last_conviction_side")
        if qualifying_side != last_side:
            return qualifying_side

        return None

    def enter_conviction_position(self, market: Dict, prices: Dict,
                                  time_remaining: float, side: str):
        """Execute paper trade entry - buy only the favored side, hold to resolution."""
        market_id = market.get("conditionId") or market.get("condition_id") or market.get("id")
        question = market.get("question", "Unknown market")
        crypto = CRYPTO_NAMES.get(market.get("_crypto_prefix", ""), "") or extract_crypto_symbol(question)

        # Dynamic position sizing
        size_per_side, confidence = calculate_position_size(
            side, prices, time_remaining, market_id, self._session_id
        )
        if size_per_side == 0:
            print(
                f"[PAPER SKIP] {crypto} | confidence={confidence} | "
                f"Size $0 — skipping entry"
            )
            return

        if side == "YES":
            buy_price = prices["yes_price"]
            yes_shares = size_per_side / buy_price
            no_shares = 0.0
            yes_entry = buy_price
            no_entry = 0.0
        else:
            buy_price = prices["no_price"]
            yes_shares = 0.0
            no_shares = size_per_side / buy_price
            yes_entry = 0.0
            no_entry = buy_price

        total_cost = size_per_side  # Only buying one side
        shares = yes_shares if side == "YES" else no_shares
        potential_profit = (1.00 - buy_price) * shares

        row_id = insert_paper_position(
            market_id=market_id,
            market_question=question,
            crypto=crypto,
            yes_entry_price=yes_entry,
            yes_shares=yes_shares,
            no_entry_price=no_entry,
            no_shares=no_shares,
            total_cost=total_cost,
            entry_combined=prices["yes_price"] + prices["no_price"],
            time_remaining=time_remaining,
            strategy="CONVICTION",
            session_id=self._session_id,
            last_conviction_side=side,
            confidence_score=confidence,
        )

        # Track entry fee (one side only)
        entry_fee = polymarket_fee(size_per_side, buy_price)
        add_position_fees(row_id, entry_fee)

        minutes_left = time_remaining / 60
        print(
            f"[PAPER CONVICTION] #{row_id} {crypto} | "
            f"BUY {side} @ {buy_price:.2f} ({shares:.1f}sh) ${size_per_side:.2f} | "
            f"Confidence {confidence}/100 | Potential +${potential_profit:.2f} | "
            f"{minutes_left:.1f}m left | fee ${entry_fee:.3f}"
        )

        # Place live CLOB order if live mode is enabled
        if self._live_mode and self._clob_client:
            token_ids = self._token_cache.get(market_id)
            if token_ids:
                buy_token = token_ids[0] if side == "YES" else token_ids[1]
                order_id = self.place_live_order(
                    buy_token, buy_price, shares, row_id, crypto, side
                )
                if order_id:
                    set_paper_position_order_id(row_id, order_id)

    def add_conviction_hedge(self, market: Dict, prices: Dict,
                              time_remaining: float, side: str, existing: Dict):
        """Add hedge shares to an existing CONVICTION position."""
        market_id = existing["market_id"]
        crypto = existing.get("crypto") or "?"

        # Dynamic sizing for hedge
        size_per_side, confidence = calculate_position_size(
            side, prices, time_remaining, market_id, self._session_id
        )
        if size_per_side == 0:
            return

        if side == "YES":
            buy_price = prices["yes_price"]
        else:
            buy_price = prices["no_price"]

        new_shares = size_per_side / buy_price
        cost = size_per_side

        # Update position with weighted-average entry
        add_conviction_shares(existing["id"], side, buy_price, new_shares, cost)

        # Track fee
        entry_fee = polymarket_fee(size_per_side, buy_price)
        add_position_fees(existing["id"], entry_fee)

        buys = (existing.get("conviction_buys") or 1) + 1
        minutes_left = time_remaining / 60
        print(
            f"[PAPER HEDGE] #{existing['id']} {crypto} | "
            f"BUY {side} @ {buy_price:.2f} ({new_shares:.1f}sh) ${size_per_side:.2f} | "
            f"Confidence {confidence}/100 | Hedge #{buys} | {minutes_left:.1f}m left | fee ${entry_fee:.3f}"
        )

        send_info(
            "CONVICTION HEDGE",
            f"#{existing['id']} {crypto} BUY {side} @ {buy_price:.2f} "
            f"({new_shares:.1f}sh) ${size_per_side:.2f} | Conf {confidence} | Hedge #{buys} | {minutes_left:.1f}m left"
        )

        # Place live CLOB order if live mode is enabled
        if self._live_mode and self._clob_client:
            mkt_id = existing["market_id"]
            token_ids = self._token_cache.get(mkt_id)
            if token_ids:
                buy_token = token_ids[0] if side == "YES" else token_ids[1]
                order_id = self.place_live_order(
                    buy_token, buy_price, new_shares, existing["id"], crypto, side
                )
                if order_id:
                    set_paper_position_order_id(existing["id"], order_id)

    def enter_recovery_ladder(self, pos: Dict, yes_current: float, no_current: float):
        """
        Conviction position has failed — held side dropped below RECOVERY_TRIGGER_PRICE.
        Buy the other side at current price and switch to ladder/premium capture mode.
        """
        crypto = pos.get("crypto") or "?"

        # Determine which side we're holding and which to buy
        if (pos["yes_shares"] or 0) > 0 and (pos["no_shares"] or 0) == 0:
            # Holding YES, buy NO
            buy_side = "NO"
            buy_price = no_current
        elif (pos["no_shares"] or 0) > 0 and (pos["yes_shares"] or 0) == 0:
            # Holding NO, buy YES
            buy_side = "YES"
            buy_price = yes_current
        else:
            return  # Already holding both sides (shouldn't happen)

        # Use same size as original entry (match the position), capped by exposure limits
        original_cost = pos.get("total_cost") or POSITION_SIZE
        recovery_size = apply_exposure_limits(original_cost, pos["market_id"], self._session_id)
        if recovery_size == 0:
            recovery_size = POSITION_SIZE  # Fallback: at least base size for recovery

        new_shares = recovery_size / buy_price
        cost = recovery_size

        activate_recovery_ladder(pos["id"], buy_side, buy_price, new_shares, cost)

        # Track fee
        entry_fee = polymarket_fee(recovery_size, buy_price)
        add_position_fees(pos["id"], entry_fee)

        held_side = "YES" if buy_side == "NO" else "NO"
        held_price = yes_current if held_side == "YES" else no_current
        print(
            f"[RECOVERY LADDER] #{pos['id']} {crypto} | "
            f"Held {held_side} dropped to {held_price:.2f} | "
            f"BUY {buy_side} @ {buy_price:.2f} ({new_shares:.1f}sh) ${recovery_size:.2f} | "
            f"Switching to ladder mode | fee ${entry_fee:.3f}"
        )

        send_info(
            "RECOVERY LADDER",
            f"#{pos['id']} {crypto} conviction failed! "
            f"{held_side} dropped to {held_price:.2f} | "
            f"Bought {buy_side} @ {buy_price:.2f} ${recovery_size:.2f} — now laddering"
        )

        # Place live CLOB order if live mode enabled
        if self._live_mode and self._clob_client:
            token_ids = self._token_cache.get(pos["market_id"])
            if token_ids:
                buy_token = token_ids[0] if buy_side == "YES" else token_ids[1]
                order_id = self.place_live_order(
                    buy_token, buy_price, new_shares, pos["id"], crypto, buy_side
                )
                if order_id:
                    set_paper_position_order_id(pos["id"], order_id)

    def calculate_live_pnl(self, pos: Dict, yes_current: float, no_current: float) -> Dict:
        """Calculate current P&L for a position (unrealized + realized from laddering)."""
        yes_pnl = 0.0
        no_pnl = 0.0

        if pos["yes_sold"]:
            yes_pnl = pos["yes_pnl"] or 0.0
        else:
            yes_pnl = (yes_current - pos["yes_entry_price"]) * pos["yes_shares"]

        if pos["no_sold"]:
            no_pnl = pos["no_pnl"] or 0.0
        else:
            no_pnl = (no_current - pos["no_entry_price"]) * pos["no_shares"]

        realized = pos.get("realized_pnl") or 0
        total_pnl = yes_pnl + no_pnl + realized
        total_cost = pos["total_cost"] or (POSITION_SIZE * 2)
        pnl_percent = total_pnl / total_cost if total_cost else 0

        return {
            "pnl": total_pnl,
            "pnl_percent": pnl_percent,
            "yes_pnl": yes_pnl,
            "no_pnl": no_pnl,
            "realized_pnl": realized,
        }

    def check_premium_exit(self, pos: Dict, yes_current: float, no_current: float) -> Optional[str]:
        """
        Check if premium capture exit conditions are met.
        Returns 'YES' or 'NO' (the side to sell), or None.

        NOTE: On "Up or Down" binary markets, combined is always ~1.00,
        so we trigger purely on individual side price gain vs entry.
        If one side is up 10%+, we sell it and immediately rebuy (ladder).
        """
        yes_gain = yes_current / pos["yes_entry_price"] if pos["yes_entry_price"] else 0
        no_gain = no_current / pos["no_entry_price"] if pos["no_entry_price"] else 0

        # Sell the side with the bigger gain first, if up 10%+
        if yes_gain >= PREMIUM_SIDE_GAIN and not pos["yes_sold"]:
            if no_gain >= PREMIUM_SIDE_GAIN and not pos["no_sold"]:
                # Both sides up 20%+; sell the higher one
                return "YES" if yes_gain >= no_gain else "NO"
            return "YES"

        if no_gain >= PREMIUM_SIDE_GAIN and not pos["no_sold"]:
            return "NO"

        return None

    def execute_premium_exit(self, pos: Dict, side: str, current_price: float):
        """Sell one side for premium capture, then immediately rebuy."""
        if side == "YES":
            pnl = (current_price - pos["yes_entry_price"]) * pos["yes_shares"]
            sell_amount = pos["yes_shares"] * current_price
        else:
            pnl = (current_price - pos["no_entry_price"]) * pos["no_shares"]
            sell_amount = pos["no_shares"] * current_price

        # Sell
        mark_paper_side_sold(pos["id"], side, current_price, pnl)

        # Immediately rebuy at the same price — use sell proceeds as rebuy amount
        rebuy_amount = sell_amount
        new_shares = rebuy_amount / current_price
        rebuy_paper_side(pos["id"], side, current_price, new_shares, pnl)

        # Track fees: sell + rebuy
        sell_fee = polymarket_fee(sell_amount, current_price)
        rebuy_fee = polymarket_fee(rebuy_amount, current_price)
        add_position_fees(pos["id"], sell_fee + rebuy_fee)

        realized = (pos.get("realized_pnl") or 0) + pnl
        print(
            f"[PAPER SELL+REBUY {side}] #{pos['id']} {pos.get('crypto', '?')} | "
            f"Sold @ {current_price:.2f} (+${pnl:.2f}) | "
            f"Rebought @ {current_price:.2f} ({new_shares:.1f}sh) | "
            f"Total locked: ${realized:+.2f}"
        )

    def check_resolution(self, market: Dict, token_ids: List[str] = None) -> Optional[str]:
        """
        Check if a market has resolved. Returns 'YES', 'NO', or None.

        Uses multiple signals: closed flag, outcome prices, winner field,
        and CLOB prices as final fallback. On these 15-min markets the Gamma
        API often returns closed=True with outcomePrices=["0","0"] and no
        winner, so we must use CLOB prices to determine the actual winner.
        """
        if not market:
            return None

        is_closed = market.get("closed") or market.get("resolved")
        if not is_closed:
            return None

        # Try 1: winner/resolution field
        winner = market.get("winner") or market.get("resolution")
        if winner:
            return str(winner).upper()

        # Try 2: outcome prices (if one side clearly won)
        prices_str = market.get("outcomePrices")
        if prices_str:
            try:
                prices = json.loads(prices_str) if isinstance(prices_str, str) else prices_str
                if prices and len(prices) >= 2:
                    yes_final = float(prices[0])
                    no_final = float(prices[1])
                    if yes_final > 0.90:
                        return "YES"
                    elif no_final > 0.90:
                        return "NO"
            except (ValueError, TypeError, json.JSONDecodeError):
                pass

        # Try 3: CLOB live prices — if market closed, the winning side
        # will be near 1.00 and losing side near 0.00
        if token_ids:
            live = get_live_clob_prices(token_ids)
            if live:
                if live["yes_price"] > 0.80:
                    return "YES"
                elif live["no_price"] > 0.80:
                    return "NO"

        # Market is closed but we can't determine winner — force close
        # with UNKNOWN so positions don't stay open forever
        return "UNKNOWN"

    def close_at_resolution(self, pos: Dict, winner: str):
        """Close a position because the market resolved."""
        yes_pnl = 0.0
        no_pnl = 0.0

        if winner == "UNKNOWN":
            # Try to infer winner from last known prices
            yes_cur = pos.get("yes_current_price") or 0.0
            no_cur = pos.get("no_current_price") or 0.0

            if yes_cur > 0.50 and yes_cur > no_cur:
                # Last snapshot shows YES winning — treat as resolved YES
                winner = "YES"
            elif no_cur > 0.50 and no_cur > yes_cur:
                winner = "NO"
            elif yes_cur == 0 and no_cur == 0:
                # Both prices went to 0 before we could snapshot.
                # Infer from entry prices — the heavily-favored side most likely won.
                yes_entry = pos.get("yes_entry_price") or 0
                no_entry = pos.get("no_entry_price") or 0
                if yes_entry > no_entry:
                    winner = "YES"
                elif no_entry > yes_entry:
                    winner = "NO"

        if winner == "UNKNOWN":
            # Still can't tell — use last known prices for P&L
            yes_cur = pos.get("yes_current_price") or 0.0
            no_cur = pos.get("no_current_price") or 0.0

            if not pos.get("yes_sold"):
                yes_pnl = (yes_cur - (pos["yes_entry_price"] or 0)) * (pos["yes_shares"] or 0)
            else:
                yes_pnl = pos["yes_pnl"] or 0.0

            if not pos.get("no_sold"):
                no_pnl = (no_cur - (pos["no_entry_price"] or 0)) * (pos["no_shares"] or 0)
            else:
                no_pnl = pos["no_pnl"] or 0.0
        else:
            # YES side
            if pos["yes_sold"]:
                yes_pnl = pos["yes_pnl"] or 0.0
            else:
                if winner == "YES":
                    yes_pnl = (1.00 - pos["yes_entry_price"]) * pos["yes_shares"]
                else:
                    yes_pnl = (0.00 - pos["yes_entry_price"]) * pos["yes_shares"]

            # NO side
            if pos["no_sold"]:
                no_pnl = pos["no_pnl"] or 0.0
            else:
                if winner == "NO":
                    no_pnl = (1.00 - pos["no_entry_price"]) * pos["no_shares"]
                else:
                    no_pnl = (0.00 - pos["no_entry_price"]) * pos["no_shares"]

        realized = pos.get("realized_pnl") or 0
        final_pnl = yes_pnl + no_pnl + realized
        total_cost = pos["total_cost"] or (POSITION_SIZE * 2)
        final_pnl_percent = final_pnl / total_cost if total_cost else 0

        # Determine exit reason
        exit_reason = "RESOLUTION"
        if winner == "UNKNOWN":
            exit_reason = "MARKET_CLOSED_UNKNOWN"
        elif pos.get("recovery_ladder"):
            exit_reason = "RECOVERY_LADDER"
            if realized > 0:
                exit_reason = "RECOVERY_LADDER_WITH_PROFITS"
        elif realized > 0:
            exit_reason = "LADDER_THEN_RESOLUTION"
        elif pos.get("yes_sold") or pos.get("no_sold"):
            sold_side = "YES" if pos.get("yes_sold") else "NO"
            exit_reason = f"PREMIUM_{sold_side}_THEN_RESOLUTION"

        close_paper_position(
            pos["id"], winner=winner, final_pnl=final_pnl,
            final_pnl_percent=final_pnl_percent, exit_reason=exit_reason
        )

        emoji = "W" if final_pnl > 0 else "L"
        print(
            f"[PAPER CLOSE {emoji}] #{pos['id']} {pos.get('crypto', '?')} | "
            f"Winner: {winner} | Final P&L: ${final_pnl:+.2f} ({final_pnl_percent:+.1%})"
        )

    def get_fresh_market_data(self, market_id: str) -> Optional[Dict]:
        """Fetch fresh market data for a specific market."""
        resp = fetch_with_retry(
            f"{GAMMA_API}/markets",
            params={"conditionId": market_id, "limit": 1}
        )
        if resp:
            data = resp.json()
            markets = data if isinstance(data, list) else data.get("data", [])
            if markets:
                return markets[0]
        return None

    def log_market_snapshots(self):
        """Log price snapshots for markets near the entry window (movement analysis)."""
        snapshot_window = CONVICTION_MAX_TIME + 120  # Slightly wider for analysis
        for cid, market in list(self._market_cache.items()):
            time_remaining = estimate_time_remaining(market)
            if time_remaining is None or time_remaining <= 0 or time_remaining > snapshot_window:
                continue
            token_ids = self._token_cache.get(cid)
            if not token_ids:
                continue
            prices = get_live_clob_prices(token_ids)
            if not prices:
                continue
            crypto = CRYPTO_NAMES.get(market.get("_crypto_prefix", ""), "") or extract_crypto_symbol(market.get("question", ""))
            log_price_snapshot(cid, crypto, prices["yes_price"], prices["no_price"], time_remaining)

    def scan_for_entries(self):
        """Find and enter new positions using live CLOB prices.

        Optimization: check time_remaining from cached market data BEFORE
        making expensive CLOB API calls. Only fetch live prices for markets
        within the conviction entry window (+ 60s buffer).
        """
        markets = self.fetch_15min_crypto_markets()
        self.markets_found = len(markets)

        scan_window = CONVICTION_MAX_TIME + 60  # 60s buffer before entry window opens

        for market in markets:
            if self._shutdown.is_set():
                return

            market_id = market.get("conditionId") or market.get("condition_id") or market.get("id")
            if not market_id:
                continue

            # Cache token IDs (cheap: just parses JSON from cached market data)
            token_ids = get_clob_token_ids(market)
            if token_ids:
                self._token_cache[market_id] = token_ids

            # Early time check BEFORE expensive CLOB calls
            time_remaining = estimate_time_remaining(market)
            if time_remaining is None:
                continue
            if time_remaining > scan_window:
                continue  # Too early — skip CLOB price fetch entirely

            # Now fetch live prices (only for markets near entry window)
            prices = None
            if token_ids:
                prices = get_live_clob_prices(token_ids)
            if not prices:
                prices = get_market_prices(market)
            if not prices:
                continue

            # Conviction-only: buy the favored side, hold to resolution
            conviction_side = self.should_enter_conviction(market, prices, time_remaining)
            if conviction_side:
                existing = get_open_conviction_position(market_id)
                if existing:
                    self.add_conviction_hedge(market, prices, time_remaining, conviction_side, existing)
                else:
                    self.enter_conviction_position(market, prices, time_remaining, conviction_side)

    def update_active_positions(self):
        """Fetch current prices for all open positions and check exits."""
        positions = get_open_paper_positions()
        if not positions:
            return

        for pos in positions:
            if self._shutdown.is_set():
                return

            market_id = pos["market_id"]

            # --- Get live prices via CLOB API first (real-time) ---
            prices = None
            token_ids = self._token_cache.get(market_id)

            # If we don't have cached token IDs, fetch market data to get them
            if not token_ids:
                market_data = self.get_fresh_market_data(market_id)
                if market_data:
                    token_ids = get_clob_token_ids(market_data)
                    if token_ids:
                        self._token_cache[market_id] = token_ids
                    self._market_cache[market_id] = market_data
            else:
                market_data = self._market_cache.get(market_id)

            # Try CLOB live prices
            if token_ids:
                prices = get_live_clob_prices(token_ids)

            # Fallback: fetch from Gamma and use snapshot prices
            if not prices:
                if not market_data:
                    market_data = self.get_fresh_market_data(market_id)
                if market_data:
                    prices = get_market_prices(market_data)

            # --- Check resolution (use Gamma data for closed/resolved flag) ---
            if not market_data:
                market_data = self.get_fresh_market_data(market_id)
            if market_data:
                winner = self.check_resolution(market_data, token_ids)
                if winner:
                    self.close_at_resolution(pos, winner)
                    continue

            if not prices:
                if not market_data:
                    close_paper_position(
                        pos["id"], winner="UNKNOWN", final_pnl=0,
                        final_pnl_percent=0, exit_reason="MARKET_DISAPPEARED"
                    )
                    print(f"[PAPER CLOSE] #{pos['id']} Market disappeared from API")
                continue

            yes_current = prices["yes_price"]
            no_current = prices["no_price"]

            # Calculate P&L
            pnl_data = self.calculate_live_pnl(pos, yes_current, no_current)

            # Update prices in DB
            update_paper_position_prices(
                pos["id"], yes_current, no_current,
                pnl_data["pnl"], pnl_data["pnl_percent"]
            )

            is_conviction = pos.get("strategy") == "CONVICTION"
            in_recovery = bool(pos.get("recovery_ladder"))
            time_remaining = estimate_time_remaining(market_data) if market_data else None

            if is_conviction and not in_recovery:
                # Conviction trades hold to resolution. Only close when
                # prices are extreme enough to be confident of the winner
                # (>= 95c on one side), OR time has fully expired (TR <= 0).
                if time_remaining is not None and time_remaining <= 0:
                    if yes_current > no_current:
                        winner = "YES"
                    else:
                        winner = "NO"
                    self.close_at_resolution(pos, winner)
                    continue
                if yes_current >= 0.99:
                    self.close_at_resolution(pos, "YES")
                    continue
                if no_current >= 0.99:
                    self.close_at_resolution(pos, "NO")
                    continue

                # Check recovery trigger: held side dropped below threshold.
                # Only hedge entries below 82c — above that, the conviction
                # win rate is high enough that hedging is net negative (the
                # dip is volatility, not a genuine reversal).
                HEDGE_MAX_ENTRY = 0.82
                held_yes = (pos["yes_shares"] or 0) > 0 and (pos["no_shares"] or 0) == 0
                held_no = (pos["no_shares"] or 0) > 0 and (pos["yes_shares"] or 0) == 0
                entry_price = pos["yes_entry_price"] if held_yes else pos["no_entry_price"]
                if entry_price < HEDGE_MAX_ENTRY:
                    if held_yes and yes_current < RECOVERY_TRIGGER_PRICE:
                        self.enter_recovery_ladder(pos, yes_current, no_current)
                    elif held_no and no_current < RECOVERY_TRIGGER_PRICE:
                        self.enter_recovery_ladder(pos, yes_current, no_current)

            elif in_recovery or not is_conviction:
                # Recovery ladder OR legacy BOTH_SIDES: actively ladder + close at resolution
                if time_remaining is not None and time_remaining <= 0:
                    if yes_current > no_current:
                        winner = "YES"
                    else:
                        winner = "NO"
                    self.close_at_resolution(pos, winner)
                    continue
                if yes_current >= 0.99:
                    self.close_at_resolution(pos, "YES")
                    continue
                if no_current >= 0.99:
                    self.close_at_resolution(pos, "NO")
                    continue

                # Check premium capture exit (ladder: sell + rebuy)
                sell_side = self.check_premium_exit(pos, yes_current, no_current)
                if sell_side:
                    sell_price = yes_current if sell_side == "YES" else no_current
                    self.execute_premium_exit(pos, sell_side, sell_price)

    def run(self):
        """Main loop - scan every SCAN_INTERVAL seconds."""
        live_status = "ENABLED" if self._live_mode else "DISABLED"
        print("=" * 60)
        print("15-MINUTE CRYPTO PAPER TRADER (CONVICTION ONLY)")
        print("=" * 60)
        print(f"  Scan interval: {SCAN_INTERVAL}s")
        print(f"  Base size: ${POSITION_SIZE} per side (dynamic: 0.5x-2x based on confidence)")
        print(f"  Exposure caps: ${MAX_PER_MARKET}/market, ${MAX_TOTAL_EXPOSURE} total, {MAX_CONCURRENT} concurrent")
        print(f"  Strategy: CONVICTION only (buy favored side, hold to resolution)")
        print(f"  Entry: {CONVICTION_MIN_PRICE} <= side <= {CONVICTION_MAX_PRICE}")
        print(f"  Entry window: {CONVICTION_MIN_TIME // 60}-{CONVICTION_MAX_TIME // 60} min remaining (wait {(900 - CONVICTION_MAX_TIME) // 60}m after line set)")
        print(f"  Resolution: hold until >= 95c or TR <= 0")
        print(f"  Recovery ladder: held side < {RECOVERY_TRIGGER_PRICE} -> buy other side + ladder")
        print(f"  LIVE TRADING: {live_status}")
        print(f"  Session: #{self._session_id}")
        print("=" * 60)
        print()

        while not self._shutdown.is_set():
            if self.is_paused:
                self._shutdown.wait(timeout=1)
                continue

            try:
                self.scan_count += 1

                # PRIORITY: Update active positions first (fastest possible cycle
                # for recovery-ladder positions that need sub-second reactions)
                self.update_active_positions()

                # Then scan for new entry opportunities
                self.scan_for_entries()

                # Log price snapshots every 6th scan for movement analysis
                if self.scan_count % 6 == 0:
                    self.log_market_snapshots()

                # Status output every 60 scans
                if self.scan_count % 12 == 0:
                    positions = get_open_paper_positions()
                    ts = datetime.now().strftime('%H:%M:%S')
                    print(
                        f"[PAPER {ts}] Scan #{self.scan_count} | "
                        f"{self.markets_found} markets found | "
                        f"{len(positions)} open positions"
                    )

            except Exception as e:
                print(f"[PAPER ERROR] {e}")
                import traceback
                traceback.print_exc()

            self._shutdown.wait(timeout=SCAN_INTERVAL)

        print("[PAPER TRADER] Shutdown complete.")


def main():
    init_db()
    trader = PaperTrader()
    trader.run()


if __name__ == "__main__":
    main()
