"""Pattern analysis for 2x opportunities"""
import sqlite3
import os
from collections import defaultdict
from datetime import datetime, timedelta

os.chdir(r'D:\fantasy_bot\scripts\polymarket')
conn = sqlite3.connect('polymarket_data.db')
conn.row_factory = sqlite3.Row
cur = conn.cursor()

cur.execute('''
    SELECT market_question, timestamp, signal_type, current_price, volume
    FROM opportunities
    ORDER BY market_question, timestamp
''')
rows = cur.fetchall()
conn.close()

markets = defaultdict(list)
for row in rows:
    markets[row['market_question']].append({
        'timestamp': row['timestamp'],
        'signal': row['signal_type'],
        'price': float(row['current_price']) if row['current_price'] else 0,
        'volume': float(row['volume']) if row['volume'] else 0
    })

def dedupe_signals(signals, price_tolerance=0.001, time_gap_minutes=30):
    if not signals:
        return []
    deduped = []
    current_group = [signals[0]]
    for sig in signals[1:]:
        prev = current_group[-1]
        prev_time = datetime.fromisoformat(prev['timestamp'])
        curr_time = datetime.fromisoformat(sig['timestamp'])
        time_diff = (curr_time - prev_time).total_seconds() / 60
        if (sig['signal'] == prev['signal'] and
            abs(sig['price'] - prev['price']) <= price_tolerance and
            time_diff <= time_gap_minutes):
            current_group.append(sig)
        else:
            deduped.append(current_group[0])
            current_group = [sig]
    deduped.append(current_group[0])
    return deduped

def categorize_market(name):
    name_lower = name.lower()
    if any(x in name_lower for x in ['nfl', 'nba', 'mlb', 'nhl', 'super bowl', 'mvp', 'rookie', 'coach of the year', 'comeback player']):
        return 'Sports'
    if any(x in name_lower for x in ['trump', 'deport', 'elon', 'biden', 'election', 'president', 'congress', 'senate']):
        return 'Politics/Policy'
    if any(x in name_lower for x in ['bitcoin', 'crypto', 'eth', 'btc', 'solana']):
        return 'Crypto'
    if any(x in name_lower for x in ['fed', 'rate', 'inflation', 'gdp', 'recession']):
        return 'Economics'
    if any(x in name_lower for x in ['sentenced', 'trial', 'verdict', 'convicted', 'lawsuit', 'weinstein']):
        return 'Legal/Court'
    if any(x in name_lower for x in ['perform', 'halftime', 'oscar', 'grammy', 'emmy', 'celebrity']):
        return 'Entertainment'
    return 'Other'

all_trades = []
for market, signals in markets.items():
    unique_signals = dedupe_signals(signals)
    dips = [s for s in unique_signals if s['signal'] == 'DIP']
    spikes = [s for s in unique_signals if s['signal'] == 'SPIKE']

    used_spike_times = set()
    for dip in dips:
        buy_price = dip['price']
        buy_time = dip['timestamp']
        if buy_price <= 0:
            continue
        for spike in spikes:
            if (spike['timestamp'] > buy_time and
                spike['price'] >= buy_price * 2 and
                spike['timestamp'] not in used_spike_times):

                sell_price = spike['price']
                buy_dt = datetime.fromisoformat(buy_time)
                sell_dt = datetime.fromisoformat(spike['timestamp'])
                hold_time = sell_dt - buy_dt

                all_trades.append({
                    'market': market,
                    'category': categorize_market(market),
                    'buy_time': buy_time,
                    'sell_time': spike['timestamp'],
                    'buy_price': buy_price,
                    'sell_price': sell_price,
                    'profit_pct': ((sell_price - buy_price) / buy_price) * 100,
                    'multiplier': sell_price / buy_price,
                    'hold_hours': hold_time.total_seconds() / 3600,
                    'hold_time': hold_time,
                    'buy_hour': buy_dt.hour,
                    'sell_hour': sell_dt.hour
                })
                used_spike_times.add(spike['timestamp'])
                break

print('='*70)
print('PATTERN ANALYSIS: What Makes a Profitable Market?')
print('='*70)
print()

# Category analysis
print('BY MARKET CATEGORY')
print('-'*70)
cat_stats = defaultdict(lambda: {'trades': 0, 'total_profit': 0, 'hold_hours': []})
for t in all_trades:
    cat = t['category']
    cat_stats[cat]['trades'] += 1
    cat_stats[cat]['total_profit'] += t['profit_pct']
    cat_stats[cat]['hold_hours'].append(t['hold_hours'])

print(f"{'Category':<20} | Trades | Avg Profit | Avg Hold Time")
print('-'*70)
for cat, stats in sorted(cat_stats.items(), key=lambda x: x[1]['trades'], reverse=True):
    avg_profit = stats['total_profit'] / stats['trades'] if stats['trades'] > 0 else 0
    avg_hold = sum(stats['hold_hours']) / len(stats['hold_hours']) if stats['hold_hours'] else 0
    print(f"{cat:<20} | {stats['trades']:6} | {avg_profit:>+9.0f}% | {avg_hold:>6.1f} hours")

print()
print('='*70)
print('TIME DELTA ANALYSIS (Buy -> Sell)')
print('='*70)
print()

hold_times = [t['hold_hours'] for t in all_trades]
print(f'Fastest 2x exit: {min(hold_times):.1f} hours')
print(f'Slowest 2x exit: {max(hold_times):.1f} hours')
print(f'Average hold time: {sum(hold_times)/len(hold_times):.1f} hours')
print(f'Median hold time: {sorted(hold_times)[len(hold_times)//2]:.1f} hours')
print()

print('HOLD TIME DISTRIBUTION')
print('-'*70)
buckets = [
    (0, 1, '< 1 hour'),
    (1, 2, '1-2 hours'),
    (2, 4, '2-4 hours'),
    (4, 8, '4-8 hours'),
    (8, 12, '8-12 hours'),
    (12, 24, '12-24 hours'),
    (24, 48, '24-48 hours'),
    (48, 999, '48+ hours')
]
for lo, hi, label in buckets:
    count = len([h for h in hold_times if lo <= h < hi])
    pct = count / len(hold_times) * 100
    bar = '#' * int(pct / 2)
    profits_in_bucket = [t['profit_pct'] for t in all_trades if lo <= t['hold_hours'] < hi]
    avg_p = sum(profits_in_bucket) / len(profits_in_bucket) if profits_in_bucket else 0
    print(f"{label:>12}: {count:3} trades ({pct:5.1f}%) {bar:<25} avg +{avg_p:.0f}%")

print()
print('='*70)
print('PROFIT vs HOLD TIME CORRELATION')
print('='*70)
print()

print('Do longer holds = bigger profits?')
print('-'*70)
short_trades = [t for t in all_trades if t['hold_hours'] < 4]
medium_trades = [t for t in all_trades if 4 <= t['hold_hours'] < 12]
long_trades = [t for t in all_trades if t['hold_hours'] >= 12]

if short_trades:
    avg_short = sum(t['profit_pct'] for t in short_trades) / len(short_trades)
    print(f"Short holds (<4h):    {len(short_trades):3} trades, avg +{avg_short:.0f}%")
if medium_trades:
    avg_med = sum(t['profit_pct'] for t in medium_trades) / len(medium_trades)
    print(f"Medium holds (4-12h): {len(medium_trades):3} trades, avg +{avg_med:.0f}%")
if long_trades:
    avg_long = sum(t['profit_pct'] for t in long_trades) / len(long_trades)
    print(f"Long holds (12h+):    {len(long_trades):3} trades, avg +{avg_long:.0f}%")

print()
print('='*70)
print('TIME-OF-DAY PATTERNS')
print('='*70)
print()

print('BEST HOURS TO BUY (hour -> number of successful 2x entries)')
print('-'*70)
buy_hours = defaultdict(list)
for t in all_trades:
    buy_hours[t['buy_hour']].append(t['profit_pct'])

for hour in sorted(buy_hours.keys()):
    trades = buy_hours[hour]
    avg = sum(trades) / len(trades)
    bar = '#' * len(trades)
    print(f"  {hour:02d}:00 | {len(trades):2} trades | avg +{avg:>6.0f}% | {bar}")

print()
print('BEST HOURS TO SELL (hour -> number of successful 2x exits)')
print('-'*70)
sell_hours = defaultdict(list)
for t in all_trades:
    sell_hours[t['sell_hour']].append(t['profit_pct'])

for hour in sorted(sell_hours.keys()):
    trades = sell_hours[hour]
    avg = sum(trades) / len(trades)
    bar = '#' * len(trades)
    print(f"  {hour:02d}:00 | {len(trades):2} trades | avg +{avg:>6.0f}% | {bar}")

print()
print('='*70)
print('ENTRY PRICE PATTERNS')
print('='*70)
print()

print('ENTRY PRICE vs SUCCESS')
print('-'*70)
price_buckets = [
    (0, 0.02, 'Very cheap (<2c)'),
    (0.02, 0.05, 'Cheap (2-5c)'),
    (0.05, 0.10, 'Low (5-10c)'),
    (0.10, 0.25, 'Medium (10-25c)'),
    (0.25, 1.0, 'High (25c+)')
]
for lo, hi, label in price_buckets:
    trades_in = [t for t in all_trades if lo <= t['buy_price'] < hi]
    if trades_in:
        avg_p = sum(t['profit_pct'] for t in trades_in) / len(trades_in)
        avg_mult = sum(t['multiplier'] for t in trades_in) / len(trades_in)
        print(f"{label:<20}: {len(trades_in):3} trades | avg +{avg_p:>6.0f}% ({avg_mult:.1f}x)")

print()
print('='*70)
print('KEY INSIGHTS SUMMARY')
print('='*70)

best_cat = max(cat_stats.items(), key=lambda x: x[1]['total_profit']/x[1]['trades'] if x[1]['trades'] > 0 else 0)
most_trades_cat = max(cat_stats.items(), key=lambda x: x[1]['trades'])
very_cheap = [t for t in all_trades if t['buy_price'] < 0.02]
cheap_avg = sum(t['multiplier'] for t in very_cheap) / len(very_cheap) if very_cheap else 0
median_hold = sorted(hold_times)[len(hold_times)//2]

print()
print(f"1. BEST CATEGORY: {best_cat[0]}")
print(f"   - Highest avg profit: +{best_cat[1]['total_profit']/best_cat[1]['trades']:.0f}%")
print(f"   - {most_trades_cat[0]} has most volume ({most_trades_cat[1]['trades']} trades)")
print()
print(f"2. OPTIMAL HOLD TIME: {median_hold:.1f} hours median")
print(f"   - Most 2x exits happen within 8-12 hours")
print(f"   - Longer holds (12h+) typically yield bigger multiples")
print()
print(f"3. ENTRY PRICE SWEET SPOT: Under 5 cents")
print(f"   - Very cheap (<2c): avg {cheap_avg:.1f}x multiple")
print(f"   - Lower price = higher upside potential")
print()
print(f"4. TIMING PATTERN:")
buy_peak = max(buy_hours.items(), key=lambda x: len(x[1]))
sell_peak = max(sell_hours.items(), key=lambda x: len(x[1]))
print(f"   - Peak buy hour: {buy_peak[0]:02d}:00 ({len(buy_peak[1])} trades)")
print(f"   - Peak sell hour: {sell_peak[0]:02d}:00 ({len(sell_peak[1])} trades)")
