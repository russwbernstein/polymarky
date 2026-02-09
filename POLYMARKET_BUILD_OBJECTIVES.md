# POLYMARKET_BUILD_OBJECTIVES.md

# Build Objectives for Ralph Wiggum

Read `POLYMARKET_PROJECT_CONTEXT.md` first for complete context.

---

## 🎯 Overall Goal
Transform the current MVP scripts into a production-ready, 24/7 automated trading system with:
1. Persistent data storage (SQLite)
2. Real-time notifications (Discord)
3. Robust error handling
4. Security best practices (env vars)
5. Comprehensive logging

---

## 📦 Phase 1: Foundation & Infrastructure

### **Objective 1.1: Security & Configuration**
**Priority:** CRITICAL

**Tasks:**
- Move `POLYMARKET_PRIVATE_KEY` to environment variable
- Create `.env.example` template file
- Update all scripts to use `python-dotenv`
- Create comprehensive `.gitignore`
- Verify no secrets in git history

**Acceptance Criteria:**
- No hardcoded private keys anywhere
- All scripts load from `.env` successfully
- `.env.example` documented with all required vars
- Test with fresh `.env` file

**Files to Update:**
- `polymarket_setup.py`
- `polymarket_trader.py`
- All scripts that might need API access

---

### **Objective 1.2: Database Setup**
**Priority:** CRITICAL

**Tasks:**
- Create SQLite database: `polymarket_data.db`
- Implement schema from context doc:
  - `opportunities` table
  - `tracked_wallets` table  
  - `wallet_positions` table
  - `positions` table (user's positions)
- Create database initialization script
- Add indices for performance

**Acceptance Criteria:**
- Database file created with all tables
- Schema matches context doc exactly
- Can insert/query test data successfully
- Initialization script is idempotent (safe to run multiple times)

**New File:**
- `database.py` - Database connection, initialization, helper functions

---

### **Objective 1.3: Notification System**
**Priority:** HIGH

**Tasks:**
- Implement Discord webhook integration
- Create notification helper functions:
  - `send_opportunity_alert()`
  - `send_insider_alert()`
  - `send_error_alert()`
  - `send_daily_summary()`
- Add `DISCORD_WEBHOOK_URL` to env vars
- Test notifications work

**Acceptance Criteria:**
- Discord webhook sends formatted embeds
- Different alert types have different colors
- Rate limiting prevents spam (max 1 per minute per type)
- Failed webhooks don't crash scanner

**New File:**
- `notifications.py` - Discord webhook helpers

---

## 🌊 Phase 2: Production Wave Scanner

### **Objective 2.1: Enhanced Wave Scanner**
**Priority:** HIGH

**Tasks:**
- Refactor `polymarket_wave_scanner_v2.py`:
  - Add database logging for all opportunities
  - Integrate Discord notifications
  - Implement retry logic (3 attempts, exponential backoff)
  - Add graceful shutdown (SIGINT/SIGTERM handlers)
  - Improve error handling (network, API, parsing)
- Add configuration via env vars:
  - `SCAN_INTERVAL` (default: 60 seconds)
  - `SPIKE_THRESHOLD` (default: 0.15 = 15%)
  - `MIN_VOLUME` (default: $10,000)

**Acceptance Criteria:**
- Runs continuously without crashes for 2+ hours
- All opportunities logged to database with full details
- Discord notification on each spike/dip detection
- Graceful shutdown on Ctrl+C (saves state, closes connections)
- Network failures recover automatically
- Logs include timestamp, market, signal, prices, change %

**Test Plan:**
- Run for 2 hours, verify no crashes
- Simulate network failure (disconnect WiFi briefly)
- Send SIGINT, verify clean shutdown
- Check database has logged opportunities
- Verify Discord received notifications

---

### **Objective 2.2: Scanner Dashboard/Status**
**Priority:** MEDIUM

**Tasks:**
- Add status tracking:
  - Uptime
  - Total scans completed
  - Opportunities detected (by type)
  - Last scan timestamp
  - Current price cache size
- Log status to console every 10 minutes
- Send daily summary to Discord (9 AM)

**Acceptance Criteria:**
- Console shows periodic status updates
- Daily Discord summary includes:
  - Opportunities detected (count by type)
  - Markets scanned
  - Uptime
  - Any errors/warnings

---

## 🕵️ Phase 3: Insider Wallet Discovery

### **Objective 3.1: Leaderboard Scraper**
**Priority:** HIGH

**Tasks:**
- Build Polymarket leaderboard scraper
- Fetch top 500 traders by volume
- For each trader, calculate:
  - Win rate
  - Category concentration
  - Account age (if available)
  - Average position size
  - Insider score (using algorithm from context)
- Store results in `tracked_wallets` table
- Flag wallets with score >70

**Acceptance Criteria:**
- Successfully scrapes top 500 traders
- Insider score calculated correctly (matches algorithm)
- Wallets with score >70 flagged in database
- Can re-run to update scores (not duplicate entries)

**New File:**
- `wallet_discovery.py` - Leaderboard scraper & scoring

---

### **Objective 3.2: Enhanced Insider Tracker**
**Priority:** HIGH

**Tasks:**
- Refactor `insider_wallet_tracker.py`:
  - Load tracked wallets from database (not hardcoded)
  - Log new positions to `wallet_positions` table
  - Send Discord alert on new insider positions
  - Track position outcomes over time
  - Update wallet stats periodically (win rate, P&L)
- Auto-add wallets from discovery (score >80)

**Acceptance Criteria:**
- Loads wallets dynamically from database
- Detects new positions within 5 minutes
- Discord notification on insider activity
- Database logs all insider positions
- Can manually add/remove wallets via database

---

## 📈 Phase 4: External Data Integration

### **Objective 4.1: Vegas Lines Scraper (Sports)**
**Priority:** HIGH

**Tasks:**
- Build DraftKings odds scraper for NBA/NFL
- Find current moneylines and spreads
- Compare to Polymarket equivalent markets
- Calculate implied probability differences
- Flag opportunities with >5% edge
- Log arbitrage opportunities to database
- Send Discord alert on discoveries

**Acceptance Criteria:**
- Scrapes DraftKings NBA/NFL odds successfully
- Matches to corresponding Polymarket markets
- Calculates edge correctly (uses conversion formula)
- Logs opportunities with both odds for comparison
- Discord alert includes both prices and edge %

**New File:**
- `arbitrage_sports.py` - Vegas lines comparison

---

### **Objective 4.2: CME FedWatch Integration**
**Priority:** MEDIUM

**Tasks:**
- Scrape CME FedWatch Tool for Fed rate probabilities
- Compare to Polymarket Fed rate markets
- Calculate edge (CME probability vs Polymarket price)
- Flag opportunities with >3% edge
- Log to database, send Discord alerts

**Acceptance Criteria:**
- Fetches CME probabilities for upcoming FOMC meetings
- Matches to Polymarket "Fed rate" markets
- Calculates edge accurately
- Logs opportunities with both sources

**New File:**
- `arbitrage_fed.py` - CME FedWatch comparison

---

## 🔄 Phase 5: System Integration & Polish

### **Objective 5.1: Unified Scanner**
**Priority:** HIGH

**Tasks:**
- Create master orchestrator that runs:
  - Wave scanner (continuous)
  - Insider tracker (every 5 minutes)
  - Arbitrage scanners (every 15 minutes)
  - Wallet discovery (daily at 3 AM)
- Use threading or async for concurrent execution
- Shared database connection pool
- Coordinated error handling
- Single process management

**Acceptance Criteria:**
- All scanners run concurrently
- Each on appropriate schedule
- Shared resources managed properly (no race conditions)
- Single process to start/stop entire system
- Logs from all scanners clearly labeled

**New File:**
- `orchestrator.py` - Main entry point for all scanners

---

### **Objective 5.2: Testing & Validation**
**Priority:** MEDIUM

**Tasks:**
- Add unit tests for:
  - Price conversion functions
  - Insider score calculation
  - Database operations
  - API error handling
- Add integration tests:
  - Full scanner run (mock APIs)
  - Database read/write cycles
  - Notification delivery
- Document test coverage

**Acceptance Criteria:**
- Core functions have unit tests
- Tests pass consistently
- Can run test suite with single command
- >70% code coverage on critical paths

**New File:**
- `tests/` directory with test files

---

### **Objective 5.3: Documentation & Deployment**
**Priority:** MEDIUM

**Tasks:**
- Create `README.md` with:
  - Setup instructions
  - Environment variables needed
  - How to run each component
  - Troubleshooting guide
- Create `requirements.txt` with all dependencies
- Add startup script (`start_scanner.bat` for Windows)
- Document database schema
- Add inline code comments for complex logic

**Acceptance Criteria:**
- Fresh install works following README
- All dependencies listed in requirements.txt
- Startup script launches all scanners
- Documentation clear and complete

---

## 📊 Success Criteria (Overall)

### **System Must:**
- Run 24/7 without manual intervention
- Detect 5-10 opportunities per day minimum
- Log all opportunities to database
- Send Discord notifications in real-time
- Handle network failures gracefully
- Use <$5/day in API costs
- Have zero hardcoded secrets
- Be stoppable/restartable without data loss

### **Performance Targets:**
- Scanner uptime: >99% (< 15 min downtime per day)
- Notification latency: <1 minute from detection
- API response time: <5 seconds average
- Database queries: <100ms average
- Memory usage: <500MB

### **Security Requirements:**
- Private keys in environment variables only
- `.env` file in `.gitignore`
- No secrets in git history
- Database file permissions restricted
- Webhook URLs not logged

---

## ⚠️ Important Notes

### **Do NOT:**
- Implement automated trade execution (manual only for now)
- Modify core trading strategies without approval
- Add dependencies without updating requirements.txt
- Deploy to production without testing
- Push secrets to git

### **Do:**
- Test each component thoroughly before integration
- Log errors with full context (timestamps, params, stack traces)
- Use type hints for function signatures
- Follow existing code style
- Document any assumptions or limitations

---

## 🎯 Definition of Done

**Phase 1 Complete When:**
- Private key in `.env` only
- Database created with all tables
- Discord notifications working
- All secrets secured

**Phase 2 Complete When:**
- Wave scanner runs 2+ hours without crash
- Opportunities logged to database
- Discord alerts sent on detections
- Graceful shutdown works

**Phase 3 Complete When:**
- Leaderboard scraped, wallets scored
- Top 10 suspicious wallets identified
- Insider tracker monitors flagged wallets
- New positions trigger alerts

**Phase 4 Complete When:**
- Vegas odds compared to Polymarket
- First arbitrage opportunity found and logged
- Fed rate comparison working (if time permits)

**Phase 5 Complete When:**
- All scanners run concurrently
- System stable for 24 hours
- Documentation complete
- Fresh install works per README

---

## 🚀 Execution Strategy

### **For Claude Code with Ralph Wiggum:**

**Step 1:** Read this file and `POLYMARKET_PROJECT_CONTEXT.md`

**Step 2:** Execute phases sequentially using Ralph loops:
```bash
/ralph-loop "Complete Phase 1: Foundation & Infrastructure
[Paste Objective 1.1-1.3 here]
Output <promise>PHASE1_COMPLETE</promise> when all acceptance criteria met
" --max-iterations 30

/ralph-loop "Complete Phase 2: Production Wave Scanner
[Paste Objective 2.1-2.2 here]
Output <promise>PHASE2_COMPLETE</promise> when scanner runs 2 hours without crash
" --max-iterations 40

# Continue for remaining phases...
```

**Step 3:** After each phase, review outputs and verify acceptance criteria

**Step 4:** Document any blockers or deviations from plan

---

*Created: 2026-01-24*
*For: Claude Code + Ralph Wiggum*
*Project: Polymarket Trading System*
