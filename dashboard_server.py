"""
Polymarket Wave Scanner - Live Dashboard Server
Serves an interactive HTML dashboard with real-time data from the scanner database.
Auto-refreshes every 60 seconds to match scanner interval.
"""

import sqlite3
import json
from datetime import datetime, timedelta
from flask import Flask, jsonify, render_template
import os

app = Flask(__name__, template_folder='templates')
DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'polymarket_data.db')


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


@app.route('/')
def dashboard():
    return render_template('dashboard.html')


@app.route('/api/summary')
def api_summary():
    conn = get_db()
    cur = conn.cursor()

    cur.execute("SELECT COUNT(*) FROM opportunities")
    total = cur.fetchone()[0]

    cur.execute("SELECT COUNT(*) FROM opportunities WHERE signal_type='SPIKE'")
    spikes = cur.fetchone()[0]

    cur.execute("SELECT COUNT(*) FROM opportunities WHERE signal_type='DIP'")
    dips = cur.fetchone()[0]

    cur.execute("SELECT COUNT(DISTINCT market_question) FROM opportunities")
    unique_markets = cur.fetchone()[0]

    cur.execute("SELECT MIN(timestamp), MAX(timestamp) FROM opportunities")
    row = cur.fetchone()
    start_time, end_time = row[0], row[1]

    cur.execute("SELECT COUNT(*) FROM opportunities WHERE confidence='HIGH'")
    high_conf = cur.fetchone()[0]

    cur.execute("SELECT COUNT(*) FROM opportunities WHERE confidence='MEDIUM'")
    med_conf = cur.fetchone()[0]

    # Last hour activity
    cur.execute("""
        SELECT COUNT(*) FROM opportunities
        WHERE timestamp > datetime('now', '-1 hour')
    """)
    last_hour = cur.fetchone()[0]

    conn.close()
    return jsonify({
        'total_signals': total,
        'spikes': spikes,
        'dips': dips,
        'unique_markets': unique_markets,
        'start_time': start_time,
        'end_time': end_time,
        'high_confidence': high_conf,
        'medium_confidence': med_conf,
        'last_hour_signals': last_hour
    })


@app.route('/api/hourly')
def api_hourly():
    conn = get_db()
    cur = conn.cursor()
    cur.execute("""
        SELECT strftime('%Y-%m-%d %H:00:00', timestamp) as hour,
               signal_type, COUNT(*) as cnt
        FROM opportunities
        GROUP BY hour, signal_type
        ORDER BY hour
    """)
    rows = cur.fetchall()
    conn.close()

    data = {}
    for row in rows:
        hour = row['hour']
        if hour not in data:
            data[hour] = {'SPIKE': 0, 'DIP': 0}
        data[hour][row['signal_type']] = row['cnt']

    hours = sorted(data.keys())
    return jsonify({
        'hours': hours,
        'spikes': [data[h].get('SPIKE', 0) for h in hours],
        'dips': [data[h].get('DIP', 0) for h in hours]
    })


@app.route('/api/top_markets')
def api_top_markets():
    conn = get_db()
    cur = conn.cursor()
    cur.execute("""
        SELECT market_question,
               COUNT(*) as total,
               SUM(CASE WHEN signal_type='SPIKE' THEN 1 ELSE 0 END) as spike_count,
               SUM(CASE WHEN signal_type='DIP' THEN 1 ELSE 0 END) as dip_count,
               AVG(CAST(price_change_pct AS REAL)) as avg_change,
               MIN(CAST(current_price AS REAL)) as min_price,
               MAX(CAST(current_price AS REAL)) as max_price,
               AVG(CAST(volume AS REAL)) as avg_volume
        FROM opportunities
        GROUP BY market_question
        ORDER BY total DESC
        LIMIT 15
    """)
    rows = cur.fetchall()
    conn.close()

    markets = []
    for row in rows:
        markets.append({
            'market': row['market_question'],
            'total': row['total'],
            'spikes': row['spike_count'],
            'dips': row['dip_count'],
            'spike_ratio': row['spike_count'] / row['total'] if row['total'] > 0 else 0.5,
            'avg_change': round(row['avg_change'], 2) if row['avg_change'] else 0,
            'min_price': round(row['min_price'], 4) if row['min_price'] else 0,
            'max_price': round(row['max_price'], 4) if row['max_price'] else 0,
            'avg_volume': round(row['avg_volume'], 0) if row['avg_volume'] else 0
        })

    return jsonify(markets)


@app.route('/api/market_waves')
def api_market_waves():
    """Per-market time series for wave pattern visualization."""
    conn = get_db()
    cur = conn.cursor()

    # Get top 8 markets
    cur.execute("""
        SELECT market_question FROM opportunities
        GROUP BY market_question
        ORDER BY COUNT(*) DESC
        LIMIT 8
    """)
    top_markets = [row['market_question'] for row in cur.fetchall()]

    result = []
    for market in top_markets:
        cur.execute("""
            SELECT timestamp, current_price, signal_type, price_change_pct, volume, confidence
            FROM opportunities
            WHERE market_question = ?
            ORDER BY timestamp
        """, (market,))
        rows = cur.fetchall()

        timestamps = []
        prices = []
        signals = []
        changes = []

        for row in rows:
            timestamps.append(row['timestamp'])
            prices.append(float(row['current_price']) if row['current_price'] else 0)
            signals.append(row['signal_type'])
            changes.append(float(row['price_change_pct']) if row['price_change_pct'] else 0)

        # Generate wave pattern description
        blurb = generate_blurb(market, prices, signals, changes)

        result.append({
            'market': market,
            'timestamps': timestamps,
            'prices': prices,
            'signals': signals,
            'changes': changes,
            'blurb': blurb
        })

    conn.close()
    return jsonify(result)


def generate_blurb(market, prices, signals, changes):
    """Generate a descriptive blurb about the market's wave pattern."""
    if not prices:
        return "No data available."

    spike_count = signals.count('SPIKE')
    dip_count = signals.count('DIP')
    total = len(signals)
    price_range = max(prices) - min(prices)
    avg_price = sum(prices) / len(prices)
    current_price = prices[-1]
    start_price = prices[0]
    net_move = current_price - start_price

    # Detect pattern type
    # Check for staircase (monotonic segments)
    increasing_segments = 0
    decreasing_segments = 0
    current_dir = None
    for i in range(1, len(prices)):
        if prices[i] > prices[i-1]:
            if current_dir != 'up':
                increasing_segments += 1
                current_dir = 'up'
        elif prices[i] < prices[i-1]:
            if current_dir != 'down':
                decreasing_segments += 1
                current_dir = 'down'

    # Determine dominant pattern
    spike_ratio = spike_count / total if total > 0 else 0.5
    avg_abs_change = sum(abs(c) for c in changes) / len(changes) if changes else 0

    pattern = ""
    if price_range < 0.005:
        pattern = "Low-amplitude oscillation"
        desc = f"ranging between {min(prices):.4f}-{max(prices):.4f}. Signals here may be noise rather than tradeable moves."
    elif net_move > 0 and spike_ratio > 0.6:
        if increasing_segments > decreasing_segments * 1.5:
            pattern = "Staircase uptrend"
            desc = f"price climbing in steps from {start_price:.4f} to {current_price:.4f} (+{net_move:.4f}). Spikes dominate ({spike_ratio:.0%}), suggesting sustained buying pressure with consolidation periods."
        else:
            pattern = "Volatile uptrend"
            desc = f"net positive movement with sharp swings. Price up {net_move:.4f} overall but with {decreasing_segments} pullback segments. High spike ratio ({spike_ratio:.0%}) indicates buyers in control."
    elif net_move < 0 and spike_ratio < 0.4:
        pattern = "Declining trend"
        desc = f"price falling from {start_price:.4f} to {current_price:.4f} ({net_move:.4f}). Dips dominate ({1-spike_ratio:.0%}), consistent with selling pressure or fading probability."
    elif avg_abs_change > 50:
        pattern = "High-volatility swings"
        desc = f"avg move magnitude {avg_abs_change:.0f}%. Range of {price_range:.4f} with {increasing_segments + decreasing_segments} direction changes. Likely news-driven with sharp reactions."
    elif increasing_segments > 5 and decreasing_segments > 5:
        pattern = "Oscillating/mean-reverting"
        desc = f"{increasing_segments} up-legs and {decreasing_segments} down-legs around mean of {avg_price:.4f}. Good candidate for wave-riding strategy if amplitude is sufficient."
    else:
        pattern = "Mixed signals"
        desc = f"no dominant pattern yet. {spike_count} spikes vs {dip_count} dips across price range {min(prices):.4f}-{max(prices):.4f}."

    return f"**{pattern}** — {desc}"


@app.route('/api/spike_ratio')
def api_spike_ratio():
    conn = get_db()
    cur = conn.cursor()
    cur.execute("""
        SELECT strftime('%Y-%m-%d %H:00:00', timestamp) as hour,
               SUM(CASE WHEN signal_type='SPIKE' THEN 1 ELSE 0 END) as spikes,
               SUM(CASE WHEN signal_type='DIP' THEN 1 ELSE 0 END) as dips
        FROM opportunities
        GROUP BY hour
        ORDER BY hour
    """)
    rows = cur.fetchall()
    conn.close()

    hours = []
    ratios = []
    for row in rows:
        total = row['spikes'] + row['dips']
        hours.append(row['hour'])
        ratios.append(round(row['spikes'] / total, 3) if total > 0 else 0.5)

    return jsonify({'hours': hours, 'ratios': ratios})


@app.route('/api/price_distribution')
def api_price_distribution():
    conn = get_db()
    cur = conn.cursor()
    cur.execute("""
        SELECT signal_type, CAST(current_price AS REAL) as price,
               CAST(price_change_pct AS REAL) as change_pct
        FROM opportunities
        WHERE current_price IS NOT NULL
    """)
    rows = cur.fetchall()
    conn.close()

    spike_prices = []
    dip_prices = []
    spike_changes = []
    dip_changes = []

    for row in rows:
        if row['signal_type'] == 'SPIKE':
            spike_prices.append(row['price'])
            spike_changes.append(min(max(row['change_pct'], -100), 300))
        else:
            dip_prices.append(row['price'])
            dip_changes.append(min(max(row['change_pct'], -100), 0))

    return jsonify({
        'spike_prices': spike_prices,
        'dip_prices': dip_prices,
        'spike_changes': spike_changes,
        'dip_changes': dip_changes
    })


@app.route('/api/volume_scatter')
def api_volume_scatter():
    """Sample of volume vs price change for scatter plot."""
    conn = get_db()
    cur = conn.cursor()
    cur.execute("""
        SELECT signal_type, CAST(volume AS REAL) as vol,
               CAST(price_change_pct AS REAL) as change_pct
        FROM opportunities
        WHERE volume IS NOT NULL AND price_change_pct IS NOT NULL
        ORDER BY RANDOM()
        LIMIT 2000
    """)
    rows = cur.fetchall()
    conn.close()

    data = []
    for row in rows:
        data.append({
            'signal': row['signal_type'],
            'volume': round(row['vol'] / 1000, 2),
            'change': round(min(max(row['change_pct'], -100), 300), 2)
        })

    return jsonify(data)


@app.route('/api/recent_signals')
def api_recent_signals():
    """Most recent 25 signals for the live feed."""
    conn = get_db()
    cur = conn.cursor()
    cur.execute("""
        SELECT timestamp, market_question, signal_type, action,
               current_price, price_change_pct, volume, confidence
        FROM opportunities
        ORDER BY timestamp DESC
        LIMIT 25
    """)
    rows = cur.fetchall()
    conn.close()

    signals = []
    for row in rows:
        signals.append({
            'timestamp': row['timestamp'],
            'market': row['market_question'],
            'signal': row['signal_type'],
            'action': row['action'],
            'price': row['current_price'],
            'change': row['price_change_pct'],
            'volume': row['volume'],
            'confidence': row['confidence']
        })

    return jsonify(signals)


@app.route('/api/confidence')
def api_confidence():
    conn = get_db()
    cur = conn.cursor()
    cur.execute("""
        SELECT signal_type, confidence, COUNT(*) as cnt
        FROM opportunities
        GROUP BY signal_type, confidence
    """)
    rows = cur.fetchall()
    conn.close()

    result = {}
    for row in rows:
        key = f"{row['signal_type']}_{row['confidence']}"
        result[key] = row['cnt']

    return jsonify(result)


if __name__ == '__main__':
    print("=" * 60)
    print("  Polymarket Wave Scanner Dashboard")
    print("  Open in browser: http://localhost:5050")
    print("=" * 60)
    app.run(host='0.0.0.0', port=5050, debug=False)
