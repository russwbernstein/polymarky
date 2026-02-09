# POLYMARKET_PROJECT_CONTEXT.md

# Polymarket Trading System - Complete Project Context

## 🎯 Project Mission
Build an automated prediction market trading system for Polymarket that exploits market inefficiencies through:
1. **Wave Trading** - Price spike/dip detection and trading
2. **Insider Tracking** - Copying suspicious high-win-rate wallets
3. **Mean Reversion** - Arbitrage vs external data (Vegas, Fed, NOAA)
4. **News-Driven** - Front-running or fading news catalysts

Philosophy: Mechanical, systematic approaches. No subjective predictions. "A job for a bot."

---

## 💰 Current Status

### **Account Setup**
- ✅ Polymarket account funded: $195 USDC
- ✅ Wallet: `0x8124C689F089349bf9b8F7B8c2f70dfE006BBbE0`
- ✅ Private key secured (use env vars: `POLYMARKET_PRIVATE_KEY`)
- ✅ API connection tested and working
- ✅ First trade executed and WON (Lakers vs Spurs)

### **Code Location**
`D:\fantasy_bot\scripts\polymarket\`

### **Working Scripts**
1. `polymarket_wave_scanner_v2.py` - Basic price monitoring
2. `insider_wallet_tracker.py` - Wallet monitoring (ricosuave666 account now closed)
3. `position_manager.py` - Position exit logic
4. `polymarket_trader.py` - Integration script
5. `polymarket_setup.py` - API testing

### **Known Issues**
- Wave scanner needs 5+ iterations to build price history
- No database logging yet (everything ephemeral)
- No notifications (console only)
- No automated execution (manual signals only)
- Private key hardcoded (needs env var fix)

---

## 📊 Trading Strategies Explained

### **1. Wave Trading (Primary)**
**Thesis:** Prices fluctuate based on news/momentum. Trade the waves, not the outcomes.

**Patterns:**
- **Spike Fade:** News breaks → Price jumps 15%+ → Sell into spike → Buy back lower
- **Dip Buy:** Panic selling → Price drops 15%+ → Buy undervalued → Sell on recovery
- **Time Decay:** Pre-event premium → Sell inflated probabilities → Exit before resolution

**Example from First Trade:**
- Spurs at 79¢ → Dropped to 77¢ → Rose to 80¢ → Won at $1.00
- Wave trading would've bought at 77¢, sold at 85¢+ for quick profit
- User held to resolution and won (validates the approach)

### **2. Insider Wallet Tracking**
**Thesis:** Some wallets have insider information. Copy their positions early.

**The ricosuave666 Case Study:**
- 100% win rate on closed positions (4/4)
- $152K profit, 400,000% ROI in 6 months
- Only traded Israel/Iran strike markets
- Betting on EXACT DATES with high confidence
- **Account now deleted** (EXTREMELY suspicious - validates theory)

**Scoring Algorithm (0-100):**
```
Base: 50
+ New account (<6 months): +20
+ Category concentration (>80%): +30  
+ High win rate (>70%): +25
+ Timing precision (<7 days before event): +15
+ Large positions (>$10K): +10
Score 80+ = Strong insider signal
```

**Current Tracked Wallets:**
- ricosuave666: `0x274F76e488B9ABABd26e4Ebac6b11E96a4e3Aec7` (closed)
- User added additional whales (check insider_wallet_tracker.py)

### **3. Mean Reversion Arbitrage**
**Thesis:** Compare Polymarket to authoritative external sources. Exploit mispricings.

**Data Sources:**
- **Sports:** Vegas lines (DraftKings, FanDuel, Caesars)
- **Fed:** CME FedWatch Tool probabilities  
- **Weather:** NOAA ensemble forecasts
- **Commodities:** Futures market prices

**Conversion Math:**
```python
# Polymarket price → American odds
def polymarket_to_odds(price_cents):
    prob = price_cents / 100
    if prob >= 0.50:  # Favorite
        return -(prob / (1 - prob)) * 100
    else:  # Underdog
        return ((1 - prob) / prob) * 100

# Example: 79¢ = -376 odds
# Compare to DraftKings: Spurs -250 
# Edge = 71.4% vs 79% = 7.6% value on DK
```

**Polymarket Advantage:**
- Minimal vig: 101¢ total (1% vig) vs 105-110¢ on books
- No limiting (peer-to-peer, not house)
- Ultra-low fees: 0.01% vs 1.2% Kalshi, 4-5% sportsbooks

### **4. News-Driven Trading**
**Thesis:** Monitor news feeds, detect price movements before/after catalysts.

**Two Approaches:**
1. **Front-run:** See news first → Trade before price moves
2. **Fade spike:** News causes overreaction → Sell into hype

**Key Twitter Accounts to Monitor:**
- General: @AP, @Reuters, @BBCBreaking
- Sports: @AdamSchefter (NFL), @ShamsCharania (NBA)
- Politics: @WhiteHouse, @StateDept
- Fed: @NickTimiraos, @federalreserve
- Geopolitics: @Jerusalem_Post, @KyivIndependent
- Crypto: @SECGov, @GaryGensler

**Pattern:**
```
News breaks (0:00) → 
Detect via Twitter (0:00:15) → 
Check Polymarket price (0:00:30) →
  If unchanged: BUY (front-run)
  If spiked 15%+: SELL (fade)
Generate signal (0:01:00)
```

---

## 🛠️ Technical Architecture

### **API Access**

**Gamma API (Public - No Auth):**
```python
# Market data - works from US without VPN
requests.get("https://gamma-api.polymarket.com/markets")
requests.get("https://gamma-api.polymarket.com/positions?user={address}")
```

**CLOB API (Trading - Needs Auth):**
```python
from py_clob_client.client import ClobClient

client = ClobClient(
    host="https://clob.polymarket.com",
    key=os.getenv("POLYMARKET_PRIVATE_KEY"),
    chain_id=137  # Polygon
)

# Generate credentials (one-time)
creds = client.create_or_derive_api_creds()
```

### **Data Pipeline**
```
News Feeds → Price Monitor → Detection → Signals → Execution
     ↓            ↓              ↓          ↓          ↓
  Twitter    Gamma API    Spike/Dip   Position   CLOB API
  RSS        Market Data  Insider     Manager    Orders
  Google     History      Arbitrage   Exit Logic Trades
```

### **Required Libraries**
```python
# Installed
requests          # API calls
py-clob-client    # Polymarket trading
pandas            # Data analysis
datetime          # Time handling

# Need to Add
tweepy            # Twitter monitoring (optional for MVP)
sqlite3           # Database logging (built-in)
python-dotenv     # Env vars
schedule          # Task scheduling (optional)
```

---

## 💾 Database Schema (SQLite)

### **opportunities Table**
```sql
CREATE TABLE opportunities (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp DATETIME DEFAULT CURRENT_TIMESTAMP,
    market_id TEXT NOT NULL,
    market_question TEXT,
    signal_type TEXT, -- 'SPIKE', 'DIP', 'INSIDER', 'ARBITRAGE'
    strategy TEXT, -- 'wave', 'insider', 'arbitrage', 'news'
    action TEXT, -- 'BUY', 'SELL'
    current_price REAL,
    previous_price REAL,
    price_change_pct REAL,
    volume REAL,
    confidence TEXT, -- 'HIGH', 'MEDIUM', 'LOW'
    executed BOOLEAN DEFAULT 0,
    notes TEXT
);

CREATE INDEX idx_timestamp ON opportunities(timestamp);
CREATE INDEX idx_signal_type ON opportunities(signal_type);
```

### **tracked_wallets Table**
```sql
CREATE TABLE tracked_wallets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    address TEXT UNIQUE NOT NULL,
    nickname TEXT,
    category TEXT,
    insider_score INTEGER,
    added_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    last_checked DATETIME,
    total_positions INTEGER,
    win_rate REAL,
    total_pnl REAL,
    active BOOLEAN DEFAULT 1
);
```

### **wallet_positions Table**
```sql
CREATE TABLE wallet_positions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    wallet_address TEXT NOT NULL,
    market_id TEXT NOT NULL,
    market_question TEXT,
    outcome TEXT,
    size REAL,
    entry_price REAL,
    detected_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    alerted BOOLEAN DEFAULT 0,
    FOREIGN KEY (wallet_address) REFERENCES tracked_wallets(address)
);
```

### **positions Table** (User's Positions)
```sql
CREATE TABLE positions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    market_id TEXT NOT NULL,
    market_question TEXT,
    side TEXT, -- 'YES', 'NO'
    strategy TEXT,
    entry_price REAL,
    entry_time DATETIME DEFAULT CURRENT_TIMESTAMP,
    size REAL,
    profit_target REAL,
    stop_loss REAL,
    current_price REAL,
    current_pnl REAL,
    exit_price REAL,
    exit_time DATETIME,
    exit_reason TEXT,
    is_open BOOLEAN DEFAULT 1
);
```

---

## 📢 Notification System

### **Discord Webhook (Recommended)**
```python
import requests

DISCORD_WEBHOOK_URL = os.getenv("DISCORD_WEBHOOK_URL")

def send_discord_alert(title, message, color=0x00ff00):
    """Send notification to Discord channel"""
    payload = {
        "embeds": [{
            "title": title,
            "description": message,
            "color": color,
            "timestamp": datetime.utcnow().isoformat()
        }]
    }
    requests.post(DISCORD_WEBHOOK_URL, json=payload)

# Usage
send_discord_alert(
    "🌊 Wave Trading Opportunity",
    f"**Market:** {market_question}\n**Signal:** {signal_type}\n**Change:** {price_change}%",
    color=0xff6600
)
```

**Setup:**
1. Create Discord server (or use existing)
2. Create webhook: Server Settings → Integrations → Webhooks
3. Copy webhook URL
4. Add to `.env`: `DISCORD_WEBHOOK_URL=https://discord.com/api/webhooks/...`

---

## 🔒 Security Best Practices

### **Environment Variables**
```bash
# .env file (ADD TO .gitignore)
POLYMARKET_PRIVATE_KEY=0xYOUR_PRIVATE_KEY_HERE
DISCORD_WEBHOOK_URL=https://discord.com/api/webhooks/...
```

```python
# Load in scripts
from dotenv import load_dotenv
import os

load_dotenv()
PRIVATE_KEY = os.getenv("POLYMARKET_PRIVATE_KEY")
```

### **.gitignore**
```
# Sensitive files
.env
*.key
*_config.json
polymarket_private_key.txt

# Database
*.db
*.sqlite
*.sqlite3

# Python
__pycache__/
*.pyc
*.pyo
.venv/
venv/
```

### **Separate Trading Wallet**
- User has dedicated wallet for Polymarket
- Only $195 in trading capital
- Main funds isolated in different wallet
- Good security posture

---

## 📊 Risk Management

### **Position Sizing**
- Max per position: $100 (configurable)
- Max open positions: 10 (configurable)
- Never risk more than 5% of capital on single trade

### **Exit Rules**
- Profit targets: 10-20% depending on strategy
- Stop losses: 5-10% max loss per position
- Exit when insider exits (if copying)
- Never hold to resolution if profit target hit

### **Current Capital**
- $195 USDC deposited
- First trade: WON (Spurs)
- Available for scaled deployment

---

## 🐛 Known Bugs & Limitations

### **Fixed Issues**
- ✅ Import errors (Dict vs dict)
- ✅ API endpoint confusion (data-api vs gamma-api)
- ✅ Address case sensitivity (must lowercase)
- ✅ Missing requests imports

### **Current Issues**
1. **Private key hardcoded** - needs env var migration
2. **No database** - all data ephemeral (lost on restart)
3. **No notifications** - console output only
4. **Wave scanner warm-up** - needs 5+ scans to detect patterns
5. **Position sync delay** - API sometimes 1-5 min behind
6. **No automated execution** - manual signals only (by design for now)

### **API Quirks**
- Some markets return empty outcomes array
- Category detection not always accurate
- Network timeouts need better handling
- Rate limiting exists (100 calls/hour for some endpoints)

---

## 🎓 Key Learnings

### **What Works**
- ✅ Wave trading validated (Spurs bet proved it)
- ✅ Insider patterns real (ricosuave666 was legit, now closed)
- ✅ APIs accessible (Gamma works great from US)
- ✅ Domain knowledge provides edge (user's basketball insight)
- ✅ Low fees enable small edges to be profitable

### **What Doesn't Work**
- ❌ Holding to resolution (wave trading more profitable)
- ❌ Trading without external anchors (need Vegas/Fed data)
- ❌ Blind insider copying (they can disappear or be wrong)
- ❌ Single-pass approaches (need iteration and refinement)

### **Open Questions**
- How long do insider wallets last before detection/closure?
- What's optimal holding period for wave trades?
- Can we quantify "news overreaction" systematically?
- Are there time-of-day liquidity patterns to exploit?
- What's the real cost of running 24/7? (API rate limits, token usage)

---

## 👤 User Context

### **Background**
- Strong NBA/NFL knowledge (proved with Spurs bet)
- Fantasy sports expertise (won championship this year)
- Python proficiency (has working fantasy football data pipeline)
- Comfortable with risk and iteration
- Values systematic approaches over discretion

### **Working Style**
- Prefers direct, honest communication
- Likes detailed explanations without verbosity
- Values working code over perfect code
- Enjoys collaborative debugging
- Cool with bugs as long as they get fixed

### **Environment**
- Windows machine
- Project: `D:\fantasy_bot\scripts\polymarket\`
- Has Polymarket account funded ($195 USDC)
- VPN available (Canada) but not needed for Gamma API
- Uses both Claude Chat and Claude Code

### **Current Situation**
- Just won first Polymarket bet (Spurs!)
- Built Miss Cleo fantasy football chatbot in 2 hours with Claude Code
- Ready to scale up trading system
- Going to Japan soon (where Polymarket fully legal)
- Planning bachelor party group betting

---

## 🎯 Success Metrics

### **Phase 1 (Current - MVP)**
- Scanner runs 24/7 without crashes
- Detects 5-10 opportunities per day
- All opportunities logged to database
- Notifications sent to Discord
- Private key secured in env vars

### **Phase 2 (1-2 weeks)**
- Find 3-5 new insider wallets to track
- Integrate Vegas lines for sports arbitrage
- 2-3 arbitrage opportunities found per week
- First profitable trades from system signals

### **Phase 3 (1 month)**
- CME FedWatch integration working
- News monitoring live (Twitter or RSS)
- 5-10% monthly returns validated
- Database shows clear profitable patterns

### **Phase 4 (2-3 months)**
- Automated execution (with human approval)
- Scale to $500-1000 capital
- Multiple coordinated strategies
- Share signals with friends/community

---

## 💬 Communication & Updates

### **Notification Priorities**
1. **HIGH (Immediate):** Insider wallet new position, Arbitrage >10% edge
2. **MEDIUM (Hourly digest):** Wave trading opportunities, System errors
3. **LOW (Daily summary):** Stats, performance, market observations

### **Discord Channel Structure** (Future)
```
#opportunities - Real-time signals
#positions - Open position updates
#performance - Daily/weekly stats
#alerts - System errors, warnings
#research - Market observations, notes
```

---

## 🚀 Next Phase Objectives

**See POLYMARKET_BUILD_OBJECTIVES.md for Ralph Wiggum execution plan**

---

*Last Updated: 2026-01-24*
*Status: Active Development*
*Owner: User + Claude Code*
