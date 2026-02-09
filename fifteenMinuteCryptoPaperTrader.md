# RALPH PROMPT: 15-Minute Paper Trading Dashboard

Read POLYMARKET_PROJECT_CONTEXT.md for full context.

## 🎯 Objective

Build a paper trading dashboard that automatically simulates the 15-minute premium capture strategy. The dashboard will:
1. Monitor all 15-min crypto markets in real-time
2. Auto-enter positions (paper) when entry conditions met
3. Auto-exit positions (paper) when exit conditions met
4. Track performance and prove strategy viability
5. Display everything in a clean web interface

## 📊 The Strategy (Automated Paper Trading)

**Entry Logic:**
```python
# Auto-enter when ALL conditions met:
balanced = abs(yes_price - no_price) <= 0.10  # Within 10¢
fair_priced = (yes_price + no_price) <= 1.03  # Not overpriced
good_timing = 5 <= time_remaining_minutes <= 12  # Sweet spot
good_liquidity = order_book_depth > 50  # Can get filled

if all conditions met:
    PAPER_BUY_YES = $10 / yes_price  # shares
    PAPER_BUY_NO = $10 / no_price   # shares
    LOG_POSITION(entry_time, prices, shares)
```

**Exit Logic:**
```python
# While position open, check every 5 seconds:

# Exit 1: Premium Capture (PRIMARY)
combined = current_yes_price + current_no_price
if combined >= 1.10:  # 10% mispricing
    if current_yes_price >= entry_yes_price * 1.20:  # YES up 20%+
        PAPER_SELL_YES
        KEEP_NO  # Lottery ticket
    
    elif current_no_price >= entry_no_price * 1.20:  # NO up 20%+
        PAPER_SELL_NO
        KEEP_YES  # Lottery ticket

# Exit 2: Emergency (time running out)
if time_remaining < 120:  # 2 minutes left
    PAPER_SELL_BOTH  # Exit everything

# Exit 3: Resolution (market closes)
if market_resolved:
    winning_side = get_winner()
    CLOSE_POSITION(winner=winning_side)
    # Winning side = $1.00
    # Losing side = $0.00
```

**P&L Calculation:**
```python
# If sold YES early (premium capture)
yes_profit = (sell_price - entry_price) * yes_shares

# If held NO to resolution
if NO_won:
    no_profit = (1.00 - entry_price) * no_shares
else:
    no_profit = (0.00 - entry_price) * no_shares  # Loss

total_pnl = yes_profit + no_profit
```

## 🖥️ Dashboard Design

### Tech Stack:
```
Backend: Python Flask
Frontend: HTML + JavaScript + Tailwind CSS
Real-time: Server-Sent Events (SSE) or WebSocket
Database: SQLite (reuse existing polymarket_data.db)
Port: localhost:5000
```

### Dashboard Layout:
```
╔══════════════════════════════════════════════════════╗
║  📊 POLYMARKET 15-MIN PAPER TRADER         [●LIVE]  ║
╠══════════════════════════════════════════════════════╣
║  Session Stats                          [RESET]      ║
║  ┌──────────────────────────────────────────────────┐║
║  │ Trades: 24    Wins: 17   Losses: 7              │║
║  │ Win Rate: 70.8%   Avg Profit: $3.42             │║
║  │ Total P&L: +$58.14   ROI: 121%                  │║
║  │ Best Trade: +$12.30   Worst: -$2.10             │║
║  └──────────────────────────────────────────────────┘║
║                                                       ║
║  🎯 Active Positions (Live P&L)                      ║
║  ┌──────────────────────────────────────────────────┐║
║  │ BTC 6:15-6:30PM              🟢 +$4.80 (+24%)   │║
║  │ Entry: YES 52¢ (19.23 sh) | NO 48¢ (20.83 sh)  │║
║  │ Current: YES 77¢ | NO 45¢ = 122¢ ⚠️             │║
║  │ Status: YES SOLD @ 77¢ → +$4.81 locked          │║
║  │         NO held as lottery (8:23 to close)       │║
║  │ Time: 8m 23s remaining                           │║
║  └──────────────────────────────────────────────────┘║
║                                                       ║
║  │ ETH 6:30-6:45PM              🟡 +$1.20 (+6%)    │║
║  │ Entry: YES 49¢ (20.41 sh) | NO 51¢ (19.61 sh)  │║
║  │ Current: YES 53¢ | NO 50¢ = 103¢ ✅             │║
║  │ Status: Holding both sides                       │║
║  │ Time: 12m 08s remaining                          │║
║  └──────────────────────────────────────────────────┘║
║                                                       ║
║  📋 Recent Closed Positions                           ║
║  ┌──────────────────────────────────────────────────┐║
║  │ ✅ SOL 5:45-6:00PM   +$6.20 (31%)   [3m ago]    │║
║  │    Sold YES @ 72¢, NO won at close              │║
║  │                                                   │║
║  │ ✅ XRP 5:30-5:45PM   +$2.80 (14%)   [18m ago]   │║
║  │    Sold NO @ 65¢, held YES (lost at close)      │║
║  │                                                   │║
║  │ ❌ BTC 5:15-5:30PM   -$1.50 (-8%)   [33m ago]   │║
║  │    No premium, both held, wrong side won         │║
║  └──────────────────────────────────────────────────┘║
║                                                       ║
║  🔍 Monitoring Markets (Waiting for Entry)           ║
║  ┌──────────────────────────────────────────────────┐║
║  │ BTC 6:45-7:00PM   YES 58¢ | NO 43¢ = 101¢      │║
║  │ Status: Unbalanced (15¢ spread) - waiting...    │║
║  │                                                   │║
║  │ ETH 7:00-7:15PM   YES 51¢ | NO 49¢ = 100¢      │║
║  │ Status: Balanced ✅ Time: 14m (too early)       │║
║  └──────────────────────────────────────────────────┘║
╚══════════════════════════════════════════════════════╝
```

## 📊 Database Schema

Add to existing database.py:
```sql
-- Paper trading positions
CREATE TABLE paper_positions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    market_id TEXT NOT NULL,
    market_question TEXT,
    crypto TEXT,
    
    -- Entry
    entry_time DATETIME DEFAULT CURRENT_TIMESTAMP,
    yes_entry_price REAL,
    yes_shares REAL,
    no_entry_price REAL,
    no_shares REAL,
    total_cost REAL,
    entry_combined REAL,
    
    -- Current state
    yes_current_price REAL,
    no_current_price REAL,
    current_combined REAL,
    current_pnl REAL,
    current_pnl_percent REAL,
    
    -- Exit tracking
    yes_sold BOOLEAN DEFAULT 0,
    yes_sell_price REAL,
    yes_sell_time DATETIME,
    yes_pnl REAL,
    
    no_sold BOOLEAN DEFAULT 0,
    no_sell_price REAL,
    no_sell_time DATETIME,
    no_pnl REAL,
    
    -- Resolution
    is_closed BOOLEAN DEFAULT 0,
    resolution_time DATETIME,
    winner TEXT,  -- 'YES', 'NO'
    final_pnl REAL,
    final_pnl_percent REAL,
    
    -- Strategy tracking
    exit_reason TEXT,  -- 'PREMIUM_YES', 'PREMIUM_NO', 'EMERGENCY', 'RESOLUTION'
    premium_captured BOOLEAN DEFAULT 0,
    max_combined_seen REAL,
    
    last_updated DATETIME DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_paper_positions_open ON paper_positions(is_closed);
CREATE INDEX idx_paper_positions_entry ON paper_positions(entry_time);
```

## 🔧 Backend API Endpoints
```python
# Flask routes

@app.route('/api/stats')
def get_stats():
    """Session statistics"""
    return {
        'total_trades': 24,
        'wins': 17,
        'losses': 7,
        'win_rate': 0.708,
        'total_pnl': 58.14,
        'avg_profit': 3.42,
        'best_trade': 12.30,
        'worst_trade': -2.10,
        'roi': 1.21
    }

@app.route('/api/positions/active')
def get_active_positions():
    """Currently open positions"""
    return [{
        'id': 1,
        'market': 'BTC 6:15-6:30PM',
        'entry_time': '2026-02-05T18:15:00Z',
        'yes_entry': 0.52,
        'yes_shares': 19.23,
        'no_entry': 0.48,
        'no_shares': 20.83,
        'yes_current': 0.77,
        'no_current': 0.45,
        'combined': 1.22,
        'pnl': 4.80,
        'pnl_percent': 0.24,
        'yes_sold': True,
        'time_remaining': 503  # seconds
    }, ...]

@app.route('/api/positions/closed')
def get_closed_positions():
    """Recently closed positions"""
    return [...]

@app.route('/api/markets/monitoring')
def get_monitored_markets():
    """Markets being watched for entry"""
    return [{
        'market': 'BTC 6:45-7:00PM',
        'yes_price': 0.58,
        'no_price': 0.43,
        'combined': 1.01,
        'balanced': False,
        'reason': 'Spread too wide (15¢)',
        'time_remaining': 840
    }, ...]

@app.route('/api/reset', methods=['POST'])
def reset_session():
    """Clear all paper positions, reset stats"""
    # Archive current session
    # Clear active positions
    return {'status': 'reset'}
```

## 🤖 Background Worker

Separate Python script running continuously:
```python
# paper_trader_worker.py

class PaperTrader:
    def __init__(self):
        self.db = Database()
        self.scan_interval = 5  # seconds
        
    def run(self):
        """Main loop"""
        while True:
            # 1. Check for new entry opportunities
            self.scan_for_entries()
            
            # 2. Update active positions
            self.update_active_positions()
            
            # 3. Check for exits
            self.check_exit_conditions()
            
            # 4. Check for resolutions
            self.check_market_resolutions()
            
            time.sleep(self.scan_interval)
    
    def scan_for_entries(self):
        """Find and enter new positions"""
        markets = self.get_15min_markets()
        
        for market in markets:
            if self.should_enter(market):
                self.enter_position(market)
    
    def should_enter(self, market):
        """Check entry conditions"""
        yes, no = market['yes_price'], market['no_price']
        time_rem = market['time_remaining']
        
        balanced = abs(yes - no) <= 0.10
        fair = (yes + no) <= 1.03
        timing = 300 <= time_rem <= 720  # 5-12 min
        
        # Don't re-enter same market
        already_in = self.has_position(market['id'])
        
        return all([balanced, fair, timing, not already_in])
    
    def enter_position(self, market):
        """Paper trade entry"""
        yes_price = market['yes_price']
        no_price = market['no_price']
        
        yes_shares = 10.0 / yes_price
        no_shares = 10.0 / no_price
        
        position = {
            'market_id': market['id'],
            'market_question': market['question'],
            'yes_entry_price': yes_price,
            'yes_shares': yes_shares,
            'no_entry_price': no_price,
            'no_shares': no_shares,
            'total_cost': 20.0,
            'entry_combined': yes_price + no_price
        }
        
        self.db.insert_paper_position(position)
        print(f"📊 Entered: {market['question']} @ {yes_price}/{no_price}")
    
    def update_active_positions(self):
        """Fetch current prices for all open positions"""
        positions = self.db.get_active_positions()
        
        for pos in positions:
            current = self.get_current_prices(pos['market_id'])
            
            pnl = self.calculate_pnl(pos, current)
            
            self.db.update_position_prices(
                pos['id'],
                yes_current=current['yes'],
                no_current=current['no'],
                combined=current['yes'] + current['no'],
                pnl=pnl
            )
    
    def check_exit_conditions(self):
        """Check if any position should exit"""
        positions = self.db.get_active_positions()
        
        for pos in positions:
            # Premium capture exit
            if pos['current_combined'] >= 1.10:
                self.exit_premium_side(pos)
            
            # Emergency exit
            if pos['time_remaining'] < 120:
                self.exit_both_sides(pos)
    
    def exit_premium_side(self, pos):
        """Sell the expensive side"""
        yes_gain = pos['yes_current'] / pos['yes_entry']
        no_gain = pos['no_current'] / pos['no_entry']
        
        if yes_gain >= 1.20 and not pos['yes_sold']:
            # Sell YES
            yes_pnl = (pos['yes_current'] - pos['yes_entry']) * pos['yes_shares']
            
            self.db.mark_side_sold(
                pos['id'],
                side='YES',
                sell_price=pos['yes_current'],
                pnl=yes_pnl
            )
            
            print(f"💰 Sold YES: {pos['market_question']} @ {pos['yes_current']} (+${yes_pnl:.2f})")
        
        elif no_gain >= 1.20 and not pos['no_sold']:
            # Sell NO
            no_pnl = (pos['no_current'] - pos['no_entry']) * pos['no_shares']
            
            self.db.mark_side_sold(
                pos['id'],
                side='NO',
                sell_price=pos['no_current'],
                pnl=no_pnl
            )
            
            print(f"💰 Sold NO: {pos['market_question']} @ {pos['no_current']} (+${no_pnl:.2f})")
    
    def check_market_resolutions(self):
        """Check if markets closed and calculate final P&L"""
        positions = self.db.get_unresolved_positions()
        
        for pos in positions:
            resolution = self.check_if_resolved(pos['market_id'])
            
            if resolution:
                self.close_position(pos, winner=resolution['winner'])
    
    def close_position(self, pos, winner):
        """Market resolved - calculate final P&L"""
        
        # YES side
        if pos['yes_sold']:
            yes_pnl = pos['yes_pnl']  # Already calculated
        else:
            if winner == 'YES':
                yes_pnl = (1.00 - pos['yes_entry']) * pos['yes_shares']
            else:
                yes_pnl = (0.00 - pos['yes_entry']) * pos['yes_shares']
        
        # NO side
        if pos['no_sold']:
            no_pnl = pos['no_pnl']  # Already calculated
        else:
            if winner == 'NO':
                no_pnl = (1.00 - pos['no_entry']) * pos['no_shares']
            else:
                no_pnl = (0.00 - pos['no_entry']) * pos['no_shares']
        
        final_pnl = yes_pnl + no_pnl
        
        self.db.close_position(
            pos['id'],
            winner=winner,
            final_pnl=final_pnl,
            final_pnl_percent=final_pnl / 20.0
        )
        
        emoji = "✅" if final_pnl > 0 else "❌"
        print(f"{emoji} Closed: {pos['market_question']} → ${final_pnl:.2f}")
```

## 🎯 Acceptance Criteria

### Phase 1: Core Functionality (Critical)
- ✅ Worker scans 15-min markets every 5 seconds
- ✅ Auto-enters positions when conditions met
- ✅ Updates prices for active positions
- ✅ Auto-exits when premium captured (110%+ combined)
- ✅ Closes positions at market resolution with winner
- ✅ Calculates P&L correctly (including lottery tickets)

### Phase 2: Dashboard Display (Critical)
- ✅ Shows session stats (trades, win rate, P&L)
- ✅ Shows active positions with live P&L
- ✅ Shows closed positions history
- ✅ Shows markets being monitored
- ✅ Auto-refreshes every 5 seconds (or SSE)
- ✅ Clean, readable interface

### Phase 3: Data Integrity (High Priority)
- ✅ All positions logged to database
- ✅ Can replay session from database
- ✅ Stats calculated from actual position data
- ✅ No duplicate entries on same market

### Phase 4: User Controls (Medium Priority)
- ✅ Reset button (clear session, start fresh)
- ✅ Pause/resume button (stop auto-trading)
- ✅ Export data (CSV of all trades)

## 🚨 Important Constraints

**DO:**
- Use REAL Polymarket prices (live API calls)
- Simulate REALISTIC fills (use actual bid/ask)
- Track EXACT same logic that would run live
- Log EVERYTHING for analysis

**DON'T:**
- Execute real trades (paper only)
- Assume instant fills (check liquidity)
- Cherry-pick opportunities (enter ALL that qualify)
- Ignore failures (log if API fails, market illiquid, etc)

## 📊 Success Metrics

**After 100 paper trades, dashboard should show:**
- Total P&L (positive or negative - we need truth)
- Win rate (% of profitable closes)
- Premium capture rate (% that exited early)
- Average profit per winning trade
- Average loss per losing trade
- Best/worst trades

**Decision criteria:**
- If win rate >60% AND avg profit >$2 → Strategy validated
- If win rate <50% OR losing money → Strategy needs adjustment
- If too few entries (<10/day) → Entry conditions too strict

## 🧪 Testing Requirements

**Manual verification:**
1. Worker enters position when conditions met
2. Dashboard shows position correctly
3. Worker exits when premium captured
4. Dashboard updates P&L correctly
5. Worker closes at resolution with correct winner
6. Final P&L matches calculation

**Edge cases:**
1. Market resolves before premium captured
2. Both sides lose (emergency exit)
3. One side sold, other wins (double profit)
4. One side sold, other loses (small profit)
5. No premium captured, wrong side won (loss)

## 📁 File Structure
```
polymarket/
├── paper_trader_worker.py      # Background worker
├── paper_trader_api.py         # Flask API
├── templates/
│   └── dashboard.html          # Dashboard UI
├── static/
│   ├── css/
│   │   └── dashboard.css       # Styling
│   └── js/
│       └── dashboard.js        # Frontend logic
├── database.py                 # Update with new tables
└── config.py                   # Config (scan interval, etc)
```

## 🚀 Integration

**Add to orchestrator.py:**
```python
# Option 1: Run as separate process
import subprocess
paper_trader = subprocess.Popen(['python', 'paper_trader_worker.py'])

# Option 2: Run as thread (if preferred)
paper_thread = Thread(target=paper_trader.run, daemon=True)
paper_thread.start()
```

**Start dashboard:**
```bash
# Terminal 1: Start worker + orchestrator
python orchestrator.py

# Terminal 2: Start dashboard
python paper_trader_api.py
# Opens at http://localhost:5000
```

## 🎯 Ralph Completion Promise

Output <promise>PAPER_TRADER_COMPLETE</promise> when:
- Worker auto-enters positions on balanced markets
- Worker auto-exits when premium captured
- Worker closes positions at resolution
- Dashboard displays all data correctly
- Session stats calculated accurately
- Reset button works
- Tested with at least 5 real markets

--max-iterations 40
```