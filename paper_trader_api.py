# paper_trader_api.py
"""
Flask Dashboard API for 15-Minute Crypto Paper Trader

Serves the dashboard UI and API endpoints for stats, positions, and controls.
Also runs the paper trader worker in a background thread.

Run: python paper_trader_api.py
Dashboard: http://localhost:5050
"""

import csv
import io
import os
import sys
import threading
from datetime import datetime
from flask import Flask, jsonify, request, render_template, Response

from database import (
    init_db, get_open_paper_positions, get_closed_paper_positions,
    get_paper_trade_stats, reset_paper_positions,
    get_current_session, start_new_session, get_all_sessions
)
from paper_trader_worker import PaperTrader

app = Flask(__name__)

# Global paper trader instance (started in background thread)
_trader: PaperTrader = None
_trader_thread: threading.Thread = None
_shutdown = threading.Event()


def start_worker():
    """Start the paper trader worker in a background thread."""
    global _trader, _trader_thread
    init_db()
    live_flag = "--live" in sys.argv or os.getenv("LIVE_TRADING", "").lower() in ("1", "true", "yes")
    _trader = PaperTrader(shutdown_event=_shutdown, live_mode=live_flag)
    _trader_thread = threading.Thread(target=_trader.run, name="paper_trader", daemon=True)
    _trader_thread.start()
    print("[API] Paper trader worker started in background thread")


# --- Dashboard ---

@app.route("/")
def dashboard():
    resp = app.make_response(render_template("paper_dashboard.html"))
    resp.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
    return resp


# --- API Endpoints ---

@app.route("/api/stats")
def api_stats():
    """Session statistics (filtered to current session)."""
    sid = _trader._session_id if _trader else get_current_session()["id"]
    stats = get_paper_trade_stats(session_id=sid)
    return jsonify(stats)


@app.route("/api/positions/active")
def api_active_positions():
    """Currently open positions with live P&L (filtered to current session)."""
    sid = _trader._session_id if _trader else get_current_session()["id"]
    positions = get_open_paper_positions(session_id=sid)
    return jsonify(positions)


@app.route("/api/positions/closed")
def api_closed_positions():
    """Recently closed positions (filtered to current session)."""
    limit = request.args.get("limit", 50, type=int)
    sid = _trader._session_id if _trader else get_current_session()["id"]
    positions = get_closed_paper_positions(limit=limit, session_id=sid)
    return jsonify(positions)


@app.route("/api/markets/monitoring")
def api_monitoring():
    """Markets being watched for entry (from last scan)."""
    if _trader is None:
        return jsonify([])

    # Return the cached market data from the worker
    monitoring = []
    for cid, market in list(_trader._market_cache.items()):
        from paper_trader_worker import (
            get_market_prices, get_live_clob_prices, get_clob_token_ids,
            estimate_time_remaining,
            MAX_SPREAD, MAX_COMBINED, MIN_TIME_REMAINING, MAX_TIME_REMAINING,
            CONVICTION_MIN_PRICE, CONVICTION_MAX_PRICE, CONVICTION_MIN_TIME, CONVICTION_MAX_TIME,
            has_paper_position, extract_crypto_symbol
        )
        from database import get_open_conviction_position

        # Prefer CLOB live prices
        prices = None
        token_ids = _trader._token_cache.get(cid)
        if not token_ids:
            token_ids = get_clob_token_ids(market)
        if token_ids:
            prices = get_live_clob_prices(token_ids)
        if not prices:
            prices = get_market_prices(market)
        if not prices:
            continue

        time_remaining = estimate_time_remaining(market)
        if time_remaining is None or time_remaining <= 0:
            continue

        yes_price = prices["yes_price"]
        no_price = prices["no_price"]
        combined = prices["combined"]
        spread = abs(yes_price - no_price)
        already_in = has_paper_position(cid)

        # Determine why we haven't entered (or if we have)
        reasons = []
        if already_in:
            reasons.append("Already have position")
        if spread > MAX_SPREAD:
            reasons.append(f"Spread too wide ({spread:.2f})")
        if combined > MAX_COMBINED:
            reasons.append(f"Overpriced ({combined:.2f})")
        if time_remaining < MIN_TIME_REMAINING:
            reasons.append(f"Too late ({time_remaining/60:.0f}m left)")
        if time_remaining > MAX_TIME_REMAINING:
            reasons.append(f"Too early ({time_remaining/60:.0f}m left)")
        if not (0.10 <= yes_price <= 0.90 and 0.10 <= no_price <= 0.90):
            reasons.append("Low liquidity")

        ready = len(reasons) == 0

        # Check conviction eligibility (fresh or hedge)
        conviction_eligible = False
        conviction_side = None
        hedge_eligible = False
        if CONVICTION_MIN_TIME <= time_remaining <= CONVICTION_MAX_TIME:
            qualifying_side = None
            if CONVICTION_MIN_PRICE <= yes_price <= CONVICTION_MAX_PRICE and yes_price > no_price:
                qualifying_side = "YES"
            elif CONVICTION_MIN_PRICE <= no_price <= CONVICTION_MAX_PRICE and no_price > yes_price:
                qualifying_side = "NO"

            if qualifying_side:
                if not already_in:
                    conviction_eligible = True
                    conviction_side = qualifying_side
                else:
                    # Check hedge eligibility
                    existing = get_open_conviction_position(cid)
                    if existing and qualifying_side != existing.get("last_conviction_side"):
                        conviction_eligible = True
                        conviction_side = qualifying_side
                        hedge_eligible = True

        monitoring.append({
            "market_id": cid,
            "question": market.get("question", ""),
            "crypto": extract_crypto_symbol(market.get("question", "")),
            "yes_price": yes_price,
            "no_price": no_price,
            "combined": combined,
            "spread": spread,
            "time_remaining": time_remaining,
            "ready": ready,
            "conviction_eligible": conviction_eligible,
            "conviction_side": conviction_side,
            "hedge_eligible": hedge_eligible,
            "reasons": reasons,
        })

    # Sort: ready first, then by time remaining
    monitoring.sort(key=lambda m: (not m["ready"], m["time_remaining"]))
    return jsonify(monitoring)


@app.route("/api/reset", methods=["POST"])
def api_reset():
    """Start a new session. Previous session stats are preserved."""
    new_id = start_new_session(notes="Reset from dashboard")
    if _trader:
        _trader.set_session_id(new_id)
    return jsonify({"status": "new_session", "session_id": new_id})


@app.route("/api/pause", methods=["POST"])
def api_pause():
    """Pause/resume the paper trader."""
    if _trader is None:
        return jsonify({"error": "Trader not running"}), 500

    if _trader.is_paused:
        _trader.resume()
        return jsonify({"status": "resumed"})
    else:
        _trader.pause()
        return jsonify({"status": "paused"})


@app.route("/api/live", methods=["POST"])
def api_toggle_live():
    """Toggle live trading mode."""
    if _trader is None:
        return jsonify({"error": "Trader not running"}), 500
    _trader.set_live_mode(not _trader.live_mode)
    return jsonify({"live_mode": _trader.live_mode})


@app.route("/api/status")
def api_status():
    """Worker status."""
    if _trader is None:
        session = get_current_session()
        return jsonify({"running": False, "paused": False, "scan_count": 0, "live_mode": False,
                        "session_id": session["id"], "session_started": session["started_at"]})
    session = get_current_session()
    return jsonify({
        "running": True,
        "paused": _trader.is_paused,
        "scan_count": _trader.scan_count,
        "markets_found": _trader.markets_found,
        "live_mode": _trader.live_mode,
        "session_id": _trader._session_id,
        "session_started": session["started_at"],
    })


@app.route("/api/sessions")
def api_sessions():
    """List all sessions with summary stats."""
    sessions = get_all_sessions()
    return jsonify(sessions)


@app.route("/api/sessions/<int:session_id>/select", methods=["POST"])
def api_select_session(session_id):
    """Switch the dashboard view to a specific session."""
    if _trader:
        _trader.set_session_id(session_id)
    return jsonify({"status": "switched", "session_id": session_id})


@app.route("/api/export")
def api_export():
    """Export all positions as CSV."""
    from database import get_connection
    conn = get_connection()
    rows = conn.execute("SELECT * FROM paper_positions ORDER BY entry_time DESC").fetchall()
    conn.close()

    if not rows:
        return Response("No data", mimetype="text/plain")

    output = io.StringIO()
    writer = csv.writer(output)

    # Header
    writer.writerow(rows[0].keys())
    for row in rows:
        writer.writerow(list(row))

    csv_data = output.getvalue()
    return Response(
        csv_data,
        mimetype="text/csv",
        headers={"Content-Disposition": f"attachment;filename=paper_trades_{datetime.now():%Y%m%d_%H%M}.csv"}
    )


if __name__ == "__main__":
    start_worker()
    print("\n  Dashboard: http://localhost:5050\n")
    app.run(host="0.0.0.0", port=5050, debug=False)
