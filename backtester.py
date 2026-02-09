"""
Backtester for Polymarket 15-minute crypto up/down markets.

Uses historical 1-minute Binance data to reconstruct every 15-minute window,
model Polymarket YES/NO prices, and simulate various strategies.

Usage:
    python backtester.py
"""

import sqlite3
import math
from datetime import datetime, timezone, timedelta
from collections import defaultdict
from scipy.stats import norm

DB_PATH = "D:/fantasy_bot/scripts/polymarket/polymarket_data.db"
CRYPTOS = ["BTC", "ETH", "SOL", "XRP"]
POSITION_SIZE = 1.0  # $1 per side


# ── helpers ──────────────────────────────────────────────────────────

def fee_rate(price):
    p = max(0.0, min(1.0, price))
    return 0.25 * (p * (1 - p)) ** 2


def ts_to_dt(ts_str):
    return datetime.strptime(ts_str, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)


def hour_bucket(utc_hour):
    """Convert UTC hour to ET label and session category."""
    et_hour = (utc_hour - 5) % 24  # EST = UTC-5
    if 9 <= et_hour < 16:
        session = "US_DAY"
    elif 16 <= et_hour < 21:
        session = "US_EVE"
    elif 21 <= et_hour or et_hour < 2:
        session = "LATE_NIGHT"
    else:
        session = "EARLY_AM"
    return et_hour, session


def day_label(dt):
    return dt.strftime("%A")  # Monday, Tuesday, etc.


# ── data loading ─────────────────────────────────────────────────────

def load_candles(con, crypto):
    """Load all 1-minute candles for a crypto, indexed by timestamp string."""
    rows = con.execute("""
        SELECT timestamp, open, high, low, close, volume
        FROM crypto_prices_1m
        WHERE crypto = ?
        ORDER BY timestamp
    """, (crypto,)).fetchall()
    candles = {}
    for r in rows:
        candles[r[0]] = {
            "open": r[1], "high": r[2], "low": r[3],
            "close": r[4], "volume": r[5],
        }
    return candles


def compute_volatility(candles, lookback_hours=24):
    """Compute rolling per-minute volatility (std of log returns) over lookback window."""
    timestamps = sorted(candles.keys())
    lookback_n = lookback_hours * 60

    # Compute all log returns
    log_returns = []
    for i in range(1, len(timestamps)):
        prev_close = candles[timestamps[i - 1]]["close"]
        cur_close = candles[timestamps[i]]["close"]
        if prev_close > 0 and cur_close > 0:
            log_returns.append(math.log(cur_close / prev_close))
        else:
            log_returns.append(0.0)

    # Rolling std
    vol_by_ts = {}
    for i in range(len(log_returns)):
        start = max(0, i - lookback_n)
        window = log_returns[start:i + 1]
        if len(window) >= 60:
            mean = sum(window) / len(window)
            var = sum((x - mean) ** 2 for x in window) / len(window)
            vol_by_ts[timestamps[i + 1]] = math.sqrt(var)  # i+1 because returns are offset
        else:
            vol_by_ts[timestamps[i + 1]] = 0.001  # fallback

    return vol_by_ts


# ── window generation ────────────────────────────────────────────────

def generate_windows(candles, crypto, vol_by_ts):
    """
    Generate all 15-minute windows from candle data.
    Each window starts on a :00/:15/:30/:45 boundary.
    Returns list of window dicts.
    """
    timestamps = sorted(candles.keys())
    if not timestamps:
        return []

    first_dt = ts_to_dt(timestamps[0])
    last_dt = ts_to_dt(timestamps[-1])

    # Align to first 15-min boundary
    start_minute = (first_dt.minute // 15 + 1) * 15
    if start_minute >= 60:
        start_dt = first_dt.replace(minute=0, second=0) + timedelta(hours=1)
    else:
        start_dt = first_dt.replace(minute=start_minute, second=0)

    windows = []
    current = start_dt

    while current + timedelta(minutes=15) <= last_dt:
        window_end = current + timedelta(minutes=15)

        # Get candles for this window (minute 0 through minute 14)
        minute_prices = []
        valid = True
        for m in range(15):
            ts = (current + timedelta(minutes=m)).strftime("%Y-%m-%d %H:%M:%S")
            if ts in candles:
                minute_prices.append(candles[ts])
            else:
                valid = False
                break

        # Also need the close at minute 15 (the resolution price)
        end_ts = window_end.strftime("%Y-%m-%d %H:%M:%S")
        if end_ts not in candles:
            valid = False

        if not valid or len(minute_prices) < 15:
            current = window_end
            continue

        line_price = minute_prices[0]["open"]  # line = price at window start
        resolution_price = candles[end_ts]["open"]  # resolution = price at window end

        if line_price <= 0:
            current = window_end
            continue

        outcome = "UP" if resolution_price > line_price else "DOWN"
        move_pct = (resolution_price - line_price) / line_price * 100

        # Per-minute price trajectory relative to line
        trajectory = []
        for m in range(15):
            mp = minute_prices[m]
            price_at_min = mp["close"]  # use close of each 1-min candle
            pct_from_line = (price_at_min - line_price) / line_price * 100
            trajectory.append({
                "minute": m + 1,  # 1-15 (minute 1 = first minute of market)
                "price": price_at_min,
                "pct_from_line": pct_from_line,
                "high": mp["high"],
                "low": mp["low"],
            })

        # Volatility at window start
        start_ts = current.strftime("%Y-%m-%d %H:%M:%S")
        vol = vol_by_ts.get(start_ts, 0.001)

        # Price range within window
        all_highs = [mp["high"] for mp in minute_prices]
        all_lows = [mp["low"] for mp in minute_prices]
        window_range_pct = (max(all_highs) - min(all_lows)) / line_price * 100

        # Count line crossings (oscillations)
        crossings = 0
        last_side = None
        for t in trajectory:
            side = "UP" if t["pct_from_line"] > 0 else "DOWN"
            if last_side and side != last_side:
                crossings += 1
            last_side = side

        # Model YES/NO prices at each minute using normal CDF
        modeled_prices = []
        for t in trajectory:
            mins_left = 15 - t["minute"]
            if mins_left <= 0:
                # At resolution
                yes_p = 0.95 if t["pct_from_line"] > 0 else 0.05
            else:
                move_frac = t["pct_from_line"] / 100.0  # fractional move
                if vol > 0:
                    z = move_frac / (vol * math.sqrt(mins_left))
                    yes_p = norm.cdf(z)
                else:
                    yes_p = 0.50
            yes_p = max(0.02, min(0.98, yes_p))
            no_p = 1.0 - yes_p
            modeled_prices.append({
                "minute": t["minute"],
                "yes_price": round(yes_p, 4),
                "no_price": round(no_p, 4),
                "pct_from_line": t["pct_from_line"],
            })

        utc_hour = current.hour
        et_hour, session = hour_bucket(utc_hour)
        dow = current.strftime("%A")
        is_weekend = current.weekday() >= 5

        windows.append({
            "crypto": crypto,
            "start": current,
            "start_ts": start_ts,
            "end_ts": end_ts,
            "line_price": line_price,
            "resolution_price": resolution_price,
            "outcome": outcome,
            "move_pct": move_pct,
            "trajectory": trajectory,
            "modeled_prices": modeled_prices,
            "vol": vol,
            "window_range_pct": window_range_pct,
            "crossings": crossings,
            "utc_hour": utc_hour,
            "et_hour": et_hour,
            "session": session,
            "dow": dow,
            "is_weekend": is_weekend,
        })

        current = window_end

    return windows


# ── strategy simulations ─────────────────────────────────────────────

def simulate_conviction(windows, entry_minute, min_price=0.80, max_price=0.95):
    """
    Simulate conviction strategy: at entry_minute, buy the favorite if
    its modeled price is in [min_price, max_price]. Hold to resolution.
    """
    results = []
    for w in windows:
        if entry_minute > len(w["modeled_prices"]):
            continue
        mp = w["modeled_prices"][entry_minute - 1]  # 1-indexed
        yes_p = mp["yes_price"]
        no_p = mp["no_price"]

        # Pick the favorite
        if yes_p >= min_price and yes_p <= max_price:
            side = "YES"
            entry_price = yes_p
        elif no_p >= min_price and no_p <= max_price:
            side = "NO"
            entry_price = no_p
        else:
            continue  # no qualifying entry

        won = (side == "UP" and w["outcome"] == "UP") or \
              (side == "DOWN" and w["outcome"] == "DOWN") or \
              (side == "YES" and w["outcome"] == "UP") or \
              (side == "NO" and w["outcome"] == "DOWN")
        # Simplify: YES = UP, NO = DOWN
        won = (side == "YES" and w["outcome"] == "UP") or \
              (side == "NO" and w["outcome"] == "DOWN")

        pnl = (1.0 - entry_price) if won else -entry_price
        fee = fee_rate(entry_price) * POSITION_SIZE  # entry fee (no exit fee at resolution)

        results.append({
            "won": won,
            "pnl": pnl - fee,
            "entry_price": entry_price,
            "side": side,
            "crypto": w["crypto"],
            "session": w["session"],
            "et_hour": w["et_hour"],
            "dow": w["dow"],
            "is_weekend": w["is_weekend"],
            "crossings": w["crossings"],
            "window_range_pct": w["window_range_pct"],
            "vol": w["vol"],
        })

    return results


def simulate_both_sides_exit(windows, entry_minute, sell_target=0.60):
    """
    Simulate both-sides strategy: at entry_minute, buy both YES and NO
    at modeled prices (near 50/50). Exit each side when it hits sell_target.
    If a side doesn't hit target, it goes to resolution.
    """
    results = []
    for w in windows:
        if entry_minute > len(w["modeled_prices"]):
            continue
        mp = w["modeled_prices"][entry_minute - 1]
        yes_entry = mp["yes_price"]
        no_entry = mp["no_price"]

        # Only enter when both sides are in reasonable range (40-60c)
        if not (0.35 <= yes_entry <= 0.65 and 0.35 <= no_entry <= 0.65):
            continue

        yes_shares = POSITION_SIZE / yes_entry
        no_shares = POSITION_SIZE / no_entry
        entry_fee = fee_rate(yes_entry) * POSITION_SIZE + fee_rate(no_entry) * POSITION_SIZE

        # Track through remaining minutes
        yes_sold = False
        no_sold = False
        yes_sell_price = None
        no_sell_price = None

        for future_mp in w["modeled_prices"][entry_minute:]:
            if not yes_sold and future_mp["yes_price"] >= sell_target:
                yes_sold = True
                yes_sell_price = future_mp["yes_price"]
            if not no_sold and future_mp["no_price"] >= sell_target:
                no_sold = True
                no_sell_price = future_mp["no_price"]
            if yes_sold and no_sold:
                break

        # Calculate P&L
        if yes_sold:
            yes_pnl = (yes_sell_price - yes_entry) * yes_shares
            sell_fee_yes = fee_rate(yes_sell_price) * yes_sell_price * yes_shares
        else:
            # Goes to resolution
            if w["outcome"] == "UP":
                yes_pnl = (1.0 - yes_entry) * yes_shares
            else:
                yes_pnl = (0.0 - yes_entry) * yes_shares
            sell_fee_yes = 0

        if no_sold:
            no_pnl = (no_sell_price - no_entry) * no_shares
            sell_fee_no = fee_rate(no_sell_price) * no_sell_price * no_shares
        else:
            if w["outcome"] == "DOWN":
                no_pnl = (1.0 - no_entry) * no_shares
            else:
                no_pnl = (0.0 - no_entry) * no_shares
            sell_fee_no = 0

        total_fee = entry_fee + sell_fee_yes + sell_fee_no
        net_pnl = yes_pnl + no_pnl - total_fee

        results.append({
            "net_pnl": net_pnl,
            "yes_sold": yes_sold,
            "no_sold": no_sold,
            "both_sold": yes_sold and no_sold,
            "crypto": w["crypto"],
            "session": w["session"],
            "et_hour": w["et_hour"],
            "dow": w["dow"],
            "is_weekend": w["is_weekend"],
            "crossings": w["crossings"],
            "window_range_pct": w["window_range_pct"],
        })

    return results


def simulate_underdog(windows, entry_minute, max_price=0.30):
    """
    Simulate underdog strategy: at entry_minute, buy the underdog
    (the side priced <= max_price). Hold to resolution.
    Rarely wins, but pays big when it does.
    """
    results = []
    for w in windows:
        if entry_minute > len(w["modeled_prices"]):
            continue
        mp = w["modeled_prices"][entry_minute - 1]
        yes_p = mp["yes_price"]
        no_p = mp["no_price"]

        # Buy the cheaper side (underdog)
        if yes_p <= max_price:
            side = "YES"
            entry_price = yes_p
        elif no_p <= max_price:
            side = "NO"
            entry_price = no_p
        else:
            continue

        won = (side == "YES" and w["outcome"] == "UP") or \
              (side == "NO" and w["outcome"] == "DOWN")

        pnl = (1.0 - entry_price) if won else -entry_price
        fee = fee_rate(entry_price) * POSITION_SIZE

        results.append({
            "won": won,
            "pnl": pnl - fee,
            "entry_price": entry_price,
            "crypto": w["crypto"],
            "session": w["session"],
            "et_hour": w["et_hour"],
            "dow": w["dow"],
            "is_weekend": w["is_weekend"],
            "crossings": w["crossings"],
            "window_range_pct": w["window_range_pct"],
        })

    return results


# ── reporting ────────────────────────────────────────────────────────

def summarize(results, label=""):
    """Print summary stats for a list of result dicts with 'won' and 'pnl'."""
    if not results:
        print(f"  {label}: No qualifying trades")
        return
    n = len(results)
    wins = sum(1 for r in results if r.get("won", r.get("net_pnl", 0) > 0))
    total_pnl = sum(r.get("pnl", r.get("net_pnl", 0)) for r in results)
    wr = wins / n * 100
    avg_pnl = total_pnl / n
    print(f"  {label}: {n:5d} trades, {wr:5.1f}% WR, P&L ${total_pnl:+9.2f} (${avg_pnl:+.4f}/trade)")


def summarize_by(results, key, label=""):
    """Summarize results grouped by a key."""
    groups = defaultdict(list)
    for r in results:
        groups[r[key]].append(r)
    print(f"\n  --- By {label} ---")
    for k in sorted(groups.keys()):
        g = groups[k]
        n = len(g)
        wins = sum(1 for r in g if r.get("won", r.get("net_pnl", 0) > 0))
        total_pnl = sum(r.get("pnl", r.get("net_pnl", 0)) for r in g)
        wr = wins / n * 100
        print(f"    {str(k):12s}: {n:5d} trades, {wr:5.1f}% WR, ${total_pnl:+9.2f}")


def summarize_bs(results, label=""):
    """Summarize both-sides results."""
    if not results:
        print(f"  {label}: No qualifying trades")
        return
    n = len(results)
    total_pnl = sum(r["net_pnl"] for r in results)
    both = sum(1 for r in results if r["both_sold"])
    avg_pnl = total_pnl / n
    print(f"  {label}: {n:5d} trades, both sold {both} ({both/n*100:.0f}%), P&L ${total_pnl:+9.2f} (${avg_pnl:+.4f}/trade)")


# ── main ─────────────────────────────────────────────────────────────

def main():
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row

    print("=" * 75)
    print("POLYMARKET 15-MINUTE MARKET BACKTESTER")
    print("=" * 75)

    # Load data and generate windows for all cryptos
    all_windows = []
    for crypto in CRYPTOS:
        print(f"\nLoading {crypto}...")
        candles = load_candles(con, crypto)
        print(f"  {len(candles):,} candles loaded")

        vol_by_ts = compute_volatility(candles)
        windows = generate_windows(candles, crypto, vol_by_ts)
        print(f"  {len(windows):,} 15-minute windows generated")

        up_count = sum(1 for w in windows if w["outcome"] == "UP")
        print(f"  Outcomes: {up_count} UP ({up_count/len(windows)*100:.1f}%), {len(windows)-up_count} DOWN")

        all_windows.extend(windows)

    print(f"\nTotal windows across all cryptos: {len(all_windows):,}")

    # Date range
    dates = sorted(set(w["start"].strftime("%Y-%m-%d") for w in all_windows))
    print(f"Date range: {dates[0]} to {dates[-1]} ({len(dates)} days)")

    # ================================================================
    # SECTION 1: VOLATILITY ANALYSIS
    # ================================================================
    print("\n" + "=" * 75)
    print("SECTION 1: VOLATILITY BY TIME OF DAY AND DAY OF WEEK")
    print("=" * 75)

    print("\n  --- Average 15-min price range (%) by ET hour ---")
    hour_vol = defaultdict(list)
    for w in all_windows:
        hour_vol[w["et_hour"]].append(w["window_range_pct"])

    print(f"  {'Hour ET':>8s} | {'Count':>6s} | {'Avg Range':>10s} | {'Med Range':>10s} | {'Crossings':>10s} | Bar")
    print("  " + "-" * 75)
    for h in range(24):
        if h not in hour_vol:
            continue
        vals = hour_vol[h]
        avg_r = sum(vals) / len(vals)
        sorted_v = sorted(vals)
        med_r = sorted_v[len(sorted_v) // 2]
        # Average crossings at this hour
        hour_windows = [w for w in all_windows if w["et_hour"] == h]
        avg_cross = sum(w["crossings"] for w in hour_windows) / len(hour_windows)
        bar = "#" * int(avg_r * 20)
        ampm = f"{h % 12 or 12}{'am' if h < 12 else 'pm'}"
        print(f"  {ampm:>8s} | {len(vals):6d} | {avg_r:9.3f}% | {med_r:9.3f}% | {avg_cross:9.1f}x  | {bar}")

    print("\n  --- Average 15-min price range (%) by day of week ---")
    dow_vol = defaultdict(list)
    for w in all_windows:
        dow_vol[w["dow"]].append(w["window_range_pct"])

    dow_order = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
    for d in dow_order:
        if d not in dow_vol:
            continue
        vals = dow_vol[d]
        avg_r = sum(vals) / len(vals)
        avg_cross = sum(w["crossings"] for w in all_windows if w["dow"] == d) / len(vals)
        bar = "#" * int(avg_r * 20)
        print(f"    {d:12s}: {len(vals):5d} windows, avg range {avg_r:.3f}%, avg crossings {avg_cross:.1f}  {bar}")

    print("\n  --- Volatility by session ---")
    for session in ["US_DAY", "US_EVE", "LATE_NIGHT", "EARLY_AM"]:
        sw = [w for w in all_windows if w["session"] == session]
        if not sw:
            continue
        avg_r = sum(w["window_range_pct"] for w in sw) / len(sw)
        avg_cross = sum(w["crossings"] for w in sw) / len(sw)
        up_rate = sum(1 for w in sw if w["outcome"] == "UP") / len(sw) * 100
        print(f"    {session:12s}: {len(sw):5d} windows, avg range {avg_r:.3f}%, avg cross {avg_cross:.1f}, UP rate {up_rate:.1f}%")

    print("\n  --- Weekend vs Weekday ---")
    for label, is_wknd in [("Weekday", False), ("Weekend", True)]:
        sw = [w for w in all_windows if w["is_weekend"] == is_wknd]
        if not sw:
            continue
        avg_r = sum(w["window_range_pct"] for w in sw) / len(sw)
        avg_cross = sum(w["crossings"] for w in sw) / len(sw)
        print(f"    {label:12s}: {len(sw):5d} windows, avg range {avg_r:.3f}%, avg cross {avg_cross:.1f}")

    # ================================================================
    # SECTION 2: CONVICTION STRATEGY
    # ================================================================
    print("\n" + "=" * 75)
    print("SECTION 2: CONVICTION STRATEGY")
    print("Buy the favorite at minute X, hold to resolution")
    print("=" * 75)

    # Test entry at different minutes
    print("\n  --- Entry timing (0.80-0.95 threshold) ---")
    print(f"  {'Min':>4s} | {'Trades':>6s} | {'WR':>6s} | {'Avg Entry':>10s} | {'P&L/trade':>10s} | {'Total P&L':>10s}")
    print("  " + "-" * 65)
    for minute in [3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14]:
        res = simulate_conviction(all_windows, minute, min_price=0.80, max_price=0.95)
        if res:
            n = len(res)
            wins = sum(1 for r in res if r["won"])
            wr = wins / n * 100
            total_pnl = sum(r["pnl"] for r in res)
            avg_ep = sum(r["entry_price"] for r in res) / n
            print(f"  {minute:4d} | {n:6d} | {wr:5.1f}% | {avg_ep:9.3f}  | ${total_pnl/n:+9.4f} | ${total_pnl:+10.2f}")

    # Test different price thresholds at minute 9 (6 min wait)
    print("\n  --- Price thresholds (entry at minute 7, ie. 6 min wait) ---")
    for min_p, max_p in [(0.55, 0.65), (0.60, 0.70), (0.65, 0.75), (0.70, 0.80),
                          (0.75, 0.85), (0.80, 0.90), (0.80, 0.95), (0.85, 0.95), (0.90, 0.98)]:
        res = simulate_conviction(all_windows, 7, min_price=min_p, max_price=max_p)
        if res:
            n = len(res)
            wins = sum(1 for r in res if r["won"])
            wr = wins / n * 100
            total_pnl = sum(r["pnl"] for r in res)
            avg_ep = sum(r["entry_price"] for r in res) / n
            print(f"    {min_p:.2f}-{max_p:.2f}: {n:5d} trades, {wr:5.1f}% WR, avg entry {avg_ep:.3f}, P&L ${total_pnl:+.2f}")

    # Best config: conviction at minute 7, 0.80-0.95, broken down by dimensions
    print("\n  --- Best conviction (minute 7, 0.80-0.95) by session ---")
    best_conv = simulate_conviction(all_windows, 7, min_price=0.80, max_price=0.95)
    if best_conv:
        summarize(best_conv, "OVERALL")
        summarize_by(best_conv, "session", "Session")
        summarize_by(best_conv, "dow", "Day of Week")
        summarize_by(best_conv, "crypto", "Crypto")
        summarize_by(best_conv, "is_weekend", "Weekend")

    # Conviction by session x entry minute heatmap
    print("\n  --- Conviction WR heatmap: session x entry minute (0.80-0.95) ---")
    sessions = ["US_DAY", "US_EVE", "LATE_NIGHT", "EARLY_AM"]
    print(f"  {'':12s}", end="")
    for m in [5, 6, 7, 8, 9, 10, 11, 12]:
        print(f" | min{m:2d}", end="")
    print()
    print("  " + "-" * 85)
    for sess in sessions:
        print(f"  {sess:12s}", end="")
        sess_windows = [w for w in all_windows if w["session"] == sess]
        for m in [5, 6, 7, 8, 9, 10, 11, 12]:
            res = simulate_conviction(sess_windows, m, min_price=0.80, max_price=0.95)
            if res and len(res) >= 10:
                wins = sum(1 for r in res if r["won"])
                wr = wins / len(res) * 100
                print(f" | {wr:4.0f}%", end="")
            else:
                n = len(res) if res else 0
                print(f" |  ({n:2d})", end="")
        print()

    # ================================================================
    # SECTION 3: BOTH-SIDES EXIT STRATEGY
    # ================================================================
    print("\n" + "=" * 75)
    print("SECTION 3: BOTH-SIDES EXIT STRATEGY")
    print("Buy both at ~50/50 early, sell each side at target price")
    print("=" * 75)

    # Test different sell targets
    print("\n  --- Sell target comparison (entry at minute 2) ---")
    for target in [0.55, 0.57, 0.60, 0.65, 0.70]:
        res = simulate_both_sides_exit(all_windows, 2, sell_target=target)
        summarize_bs(res, f"Target {target:.0%}")

    # Best both-sides by session
    print("\n  --- Both-sides @ 60c target by session (entry minute 2) ---")
    bs_res = simulate_both_sides_exit(all_windows, 2, sell_target=0.60)
    if bs_res:
        summarize_bs(bs_res, "OVERALL")
        for sess in sessions:
            sr = [r for r in bs_res if r["session"] == sess]
            summarize_bs(sr, sess)

    # Both-sides by day of week
    print("\n  --- Both-sides @ 60c by day of week ---")
    for d in dow_order:
        dr = [r for r in bs_res if r["dow"] == d]
        if dr:
            summarize_bs(dr, d)

    # Both-sides by crypto
    print("\n  --- Both-sides @ 60c by crypto ---")
    for c in CRYPTOS:
        cr = [r for r in bs_res if r["crypto"] == c]
        if cr:
            summarize_bs(cr, c)

    # Both-sides entry minute comparison
    print("\n  --- Both-sides @ 60c: entry minute comparison ---")
    for m in [1, 2, 3, 4, 5]:
        res = simulate_both_sides_exit(all_windows, m, sell_target=0.60)
        summarize_bs(res, f"Entry min {m}")

    # ================================================================
    # SECTION 4: UNDERDOG STRATEGY
    # ================================================================
    print("\n" + "=" * 75)
    print("SECTION 4: UNDERDOG STRATEGY")
    print("Buy the underdog (cheap side), hold to resolution")
    print("=" * 75)

    print("\n  --- Underdog at various price caps (entry minute 7) ---")
    for max_p in [0.15, 0.20, 0.25, 0.30, 0.35, 0.40]:
        res = simulate_underdog(all_windows, 7, max_price=max_p)
        summarize(res, f"Underdog <= {max_p:.0%}")

    # Underdog by session
    print("\n  --- Underdog <= 25c by session (entry minute 7) ---")
    ud_res = simulate_underdog(all_windows, 7, max_price=0.25)
    if ud_res:
        summarize(ud_res, "OVERALL")
        summarize_by(ud_res, "session", "Session")

    # ================================================================
    # SECTION 5: VOLATILITY-BASED STRATEGY SELECTION
    # ================================================================
    print("\n" + "=" * 75)
    print("SECTION 5: STRATEGY BY VOLATILITY REGIME")
    print("Compare conviction vs both-sides in high/low volatility conditions")
    print("=" * 75)

    # Split windows by crossing count (proxy for oscillation)
    print("\n  --- By crossing count (line crossings within 15-min window) ---")
    for cross_min, cross_max, label in [(0, 0, "0 crossings (trending)"),
                                         (1, 2, "1-2 crossings"),
                                         (3, 5, "3-5 crossings"),
                                         (6, 99, "6+ crossings (volatile)")]:
        subset = [w for w in all_windows if cross_min <= w["crossings"] <= cross_max]
        if not subset:
            continue
        print(f"\n    {label}: {len(subset)} windows")
        conv = simulate_conviction(subset, 7, min_price=0.80, max_price=0.95)
        bs = simulate_both_sides_exit(subset, 2, sell_target=0.60)
        ud = simulate_underdog(subset, 7, max_price=0.25)
        if conv:
            summarize(conv, "      Conviction")
        if bs:
            summarize_bs(bs, "      Both-sides")
        if ud:
            summarize(ud, "      Underdog")

    # Split by window range (actual price range)
    print("\n  --- By 15-min price range ---")
    for rng_min, rng_max, label in [(0, 0.05, "Tight (<0.05%)"),
                                     (0.05, 0.10, "Normal (0.05-0.10%)"),
                                     (0.10, 0.20, "Wide (0.10-0.20%)"),
                                     (0.20, 999, "Very wide (>0.20%)")]:
        subset = [w for w in all_windows if rng_min <= w["window_range_pct"] < rng_max]
        if not subset:
            continue
        print(f"\n    {label}: {len(subset)} windows")
        conv = simulate_conviction(subset, 7, min_price=0.80, max_price=0.95)
        bs = simulate_both_sides_exit(subset, 2, sell_target=0.60)
        if conv:
            summarize(conv, "      Conviction")
        if bs:
            summarize_bs(bs, "      Both-sides")

    # ================================================================
    # SECTION 6: OPTIMAL HYBRID
    # ================================================================
    print("\n" + "=" * 75)
    print("SECTION 6: HYBRID STRATEGY")
    print("Use volatility/session to pick conviction vs both-sides per window")
    print("=" * 75)

    # Simple hybrid: conviction during US day, both-sides at night
    conv_day = simulate_conviction(
        [w for w in all_windows if w["session"] in ("US_DAY", "US_EVE")],
        7, min_price=0.80, max_price=0.95)
    bs_night = simulate_both_sides_exit(
        [w for w in all_windows if w["session"] in ("LATE_NIGHT", "EARLY_AM")],
        2, sell_target=0.60)

    print("\n  Hybrid A: Conviction during US hours, Both-sides at night")
    conv_pnl = sum(r["pnl"] for r in conv_day) if conv_day else 0
    bs_pnl = sum(r["net_pnl"] for r in bs_night) if bs_night else 0
    conv_n = len(conv_day) if conv_day else 0
    bs_n = len(bs_night) if bs_night else 0
    print(f"    Conv (US hours):  {conv_n:5d} trades, ${conv_pnl:+.2f}")
    print(f"    BS (night):       {bs_n:5d} trades, ${bs_pnl:+.2f}")
    print(f"    Combined:         {conv_n + bs_n:5d} trades, ${conv_pnl + bs_pnl:+.2f}")

    # Compare to pure conviction everywhere
    pure_conv = simulate_conviction(all_windows, 7, min_price=0.80, max_price=0.95)
    pure_pnl = sum(r["pnl"] for r in pure_conv) if pure_conv else 0
    print(f"\n    Pure conviction:  {len(pure_conv):5d} trades, ${pure_pnl:+.2f}")
    print(f"    Hybrid advantage: ${conv_pnl + bs_pnl - pure_pnl:+.2f}")

    # Hybrid B: conviction when < 3 crossings, both-sides when >= 3
    # (We can't know crossings ahead of time, but can we predict from early minutes?)
    print("\n  Hybrid B: Conviction when low vol, both-sides when high vol")
    print("    (Using session as proxy since we can't predict crossings ahead of time)")

    # Hybrid C: Session + weekend awareness
    conv_weekday_day = simulate_conviction(
        [w for w in all_windows if not w["is_weekend"] and w["session"] in ("US_DAY",)],
        7, min_price=0.80, max_price=0.95)
    bs_weekend = simulate_both_sides_exit(
        [w for w in all_windows if w["is_weekend"]],
        2, sell_target=0.60)
    conv_weekday_eve = simulate_conviction(
        [w for w in all_windows if not w["is_weekend"] and w["session"] == "US_EVE"],
        7, min_price=0.80, max_price=0.95)
    bs_weekday_night = simulate_both_sides_exit(
        [w for w in all_windows if not w["is_weekend"] and w["session"] in ("LATE_NIGHT", "EARLY_AM")],
        2, sell_target=0.60)

    print("\n  Hybrid C: Session + weekend aware")
    parts = [
        ("Conv weekday day", conv_weekday_day, "pnl"),
        ("Conv weekday eve", conv_weekday_eve, "pnl"),
        ("BS weekday night", bs_weekday_night, "net_pnl"),
        ("BS weekend", bs_weekend, "net_pnl"),
    ]
    hybrid_total = 0
    hybrid_n = 0
    for label, res, pnl_key in parts:
        if res:
            p = sum(r[pnl_key] for r in res)
            hybrid_total += p
            hybrid_n += len(res)
            print(f"    {label:22s}: {len(res):5d} trades, ${p:+.2f}")
    print(f"    {'TOTAL':22s}: {hybrid_n:5d} trades, ${hybrid_total:+.2f}")
    print(f"    vs pure conviction:  ${hybrid_total - pure_pnl:+.2f}")

    con.close()
    print("\n" + "=" * 75)
    print("BACKTEST COMPLETE")
    print("=" * 75)


if __name__ == "__main__":
    main()
