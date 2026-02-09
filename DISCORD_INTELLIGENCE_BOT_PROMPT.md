# RALPH PROMPT: Discord Intelligence Bot

Read POLYMARKET_PROJECT_CONTEXT.md for full context.

## 🎯 Objective

Build a Discord bot that monitors the #polymarket-alerts channel for "high_potential" opportunities and performs automated sanity checks using Claude API (Anthropic). The bot should reply in-thread with analysis to help filter out false signals before manual/automated execution.

## 📋 Requirements

### Core Functionality

**1. Discord Bot Setup**
- Monitor #polymarket-alerts channel for messages containing "high_potential"
- Use discord.py library (NOT webhook - need full bot for reading/replying)
- Reply in thread to original alert message (keeps channel clean)
- Rate limit: Max 1 API call per minute to avoid spam/cost

**2. Sanity Check Analysis (via Claude API)**

When "high_potential" alert detected, Claude should analyze:

**A. Time-Bound Market Check:**
- Extract market question and any deadline/date mentioned
- If market has deadline <7 days away: Flag as "⚠️ NEAR_DEADLINE - prices regress to 0/100"
- If deadline <24 hours: Flag as "🚫 TOO_CLOSE - avoid"
- If deadline >30 days: Flag as "✅ SAFE_WINDOW"

**B. News Verification (via web search):**
- Extract key entities/events from market question (e.g., "US strike Somalia", "Trump Greenland")
- Use Claude's web_search tool to check if event already happened
- Look for news from last 24 hours
- Flag if event already occurred: "🚫 EVENT_RESOLVED - market mispriced due to lag"

**C. Market Type Detection:**
- Binary event (yes/no): Check if reversible or one-way
- One-way events: "Will X happen by date?" → Once happens, can't unhappen
- Flag one-way events near deadline: "⚠️ ONE_WAY_EVENT - high risk if late"

**D. Price Action Logic:**
- If signal is "BUY" at <5%: "⚠️ EXTREME_LOW - verify not crash"
- If signal is "SELL" at >95%: "⚠️ EXTREME_HIGH - verify not certainty"
- If price changed >50% in single scan: "⚠️ VOLATILE - likely news-driven"

**E. Sanity Check Summary:**

Generate response in this format:
```
🤖 SANITY CHECK RESULTS

Market: [market question]
Signal: [BUY/SELL] at [price]
Change: [X]%

⏰ Timeline: [SAFE_WINDOW / NEAR_DEADLINE / TOO_CLOSE]
📰 News Check: [CLEAR / EVENT_HAPPENED / CONFLICTING]
🎯 Market Type: [BINARY / ONE_WAY / TIME_BOUND]
⚠️ Risk Flags: [list any warnings]

🧠 Claude's Take:
[2-3 sentence analysis of whether signal is valid or false positive]

Recommendation: [✅ PROCEED / ⚠️ CAUTION / 🚫 SKIP]
Confidence: [HIGH / MEDIUM / LOW]
```

### Technical Implementation

**File Structure:**
```
discord_intelligence_bot.py    # Main bot
config.py                       # Bot config (load from .env)
analysis.py                     # Claude API integration
```

**Environment Variables (.env):**
```
DISCORD_BOT_TOKEN=your_bot_token_here
DISCORD_CHANNEL_ID=your_channel_id_here
ANTHROPIC_API_KEY=your_claude_api_key_here
DISCORD_INTELLIGENCE_ENABLED=true
```

**Dependencies (add to requirements.txt):**
```
discord.py>=2.3.0
anthropic>=0.40.0
```

**Integration with Orchestrator:**
- Add discord intelligence bot as 3rd thread
- Only starts if DISCORD_INTELLIGENCE_ENABLED=true
- Graceful shutdown with other components
- Shared logging/error handling

### Claude API Implementation
```python
# Example analysis.py structure
from anthropic import Anthropic

def analyze_opportunity(market_question: str, signal_type: str, 
                       current_price: float, price_change: float) -> dict:
    """
    Use Claude API to analyze if opportunity is valid
    Returns dict with flags and recommendation
    """
    
    client = Anthropic(api_key=os.getenv("ANTHROPIC_API_KEY"))
    
    prompt = f"""
    Analyze this Polymarket trading opportunity for potential issues:
    
    Market: {market_question}
    Signal: {signal_type}
    Current Price: {current_price}
    Price Change: {price_change}%
    
    Perform these checks:
    1. Extract any deadline/date - how many days until resolution?
    2. Use web_search to check if the event already happened
    3. Identify if this is a one-way event (can't unhappen once it happens)
    4. Flag any red flags (extreme prices, near deadline, event already occurred)
    
    Return analysis in this format:
    - Timeline: [days until deadline, or "no deadline"]
    - News: [event status - "not happened" / "already happened" / "unclear"]
    - Risk Flags: [list warnings]
    - Recommendation: [PROCEED / CAUTION / SKIP]
    - Reasoning: [2-3 sentences]
    """
    
    response = client.messages.create(
        model="claude-sonnet-4-20250514",
        max_tokens=1000,
        messages=[{"role": "user", "content": prompt}]
    )
    
    # Parse response and structure return dict
    # Include web_search results if Claude used the tool
    
    return {
        'timeline': '...',
        'news_check': '...',
        'risk_flags': [...],
        'recommendation': '...',
        'reasoning': '...',
        'confidence': '...'
    }
```

## 🎯 Acceptance Criteria

**Phase 1: Bot Infrastructure (Critical)**
- Discord bot connects and monitors channel
- Detects "high_potential" messages
- Can reply in thread
- Graceful startup/shutdown
- Integrated into orchestrator.py

**Phase 2: Claude Analysis (Critical)**
- Claude API integration working
- Web search tool enabled for news verification
- Returns structured analysis
- Handles API errors gracefully (retries, fallbacks)

**Phase 3: Intelligence Checks (High Priority)**
- Timeline detection working (extracts deadlines from questions)
- News verification catches "event already happened" (like Somalia example)
- Extreme price flags (<5% or >95%)
- One-way event detection

**Phase 4: Response Formatting (Medium Priority)**
- Clean Discord embed with color coding
- Easy to scan visually
- Includes recommendation + confidence
- Links to sources if available

## ⚠️ Important Constraints

**DO:**
- Use web_search tool in Claude API calls for news verification
- Rate limit Claude API calls (max 1/min)
- Cache recent analyses (don't re-analyze same market within 5 min)
- Log all analyses to database (new table: `intelligence_checks`)
- Handle API errors gracefully (if Claude fails, still send basic analysis)

**DON'T:**
- Make bot respond to EVERY alert (only "high_potential")
- Make automated trading decisions (this is analysis only)
- Spam the channel (rate limit + thread replies keep it clean)
- Block the orchestrator if bot fails (isolated error handling)

## 📊 Database Schema Addition

Add new table to database.py:
```sql
CREATE TABLE intelligence_checks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    opportunity_id INTEGER,
    market_question TEXT,
    signal_type TEXT,
    timeline_status TEXT,
    news_status TEXT,
    risk_flags TEXT,
    recommendation TEXT,
    reasoning TEXT,
    confidence TEXT,
    claude_response TEXT,
    analyzed_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (opportunity_id) REFERENCES opportunities(id)
);
```

## 🧪 Testing Plan

**Manual Tests:**
1. Post fake "high_potential" message in Discord
2. Verify bot replies in thread within 10 seconds
3. Check analysis makes sense
4. Verify web search was used (check reasoning mentions news)

**Edge Cases:**
1. Market with no deadline mentioned
2. Market with event that already happened (Somalia test case)
3. Extreme price (2% or 98%)
4. API failure (Claude timeout)
5. Multiple alerts in quick succession (rate limiting)

## 🚀 Success Definition

**Bot is successful when:**
- Catches false positives like Somalia example (event already happened)
- Flags near-deadline markets appropriately
- Provides actionable "PROCEED/CAUTION/SKIP" recommendation
- Runs 24/7 without crashes
- Response time <30 seconds per analysis
- Cost <$2/day in Claude API calls

## 📝 Output Format

After Ralph completes, should have:
- `discord_intelligence_bot.py` - Working bot
- `analysis.py` - Claude API integration with web_search
- Updated `orchestrator.py` - Includes bot as 3rd thread
- Updated `.env.example` - Shows new env vars needed
- Updated `database.py` - New intelligence_checks table
- Updated `requirements.txt` - Discord.py + anthropic
- `README.md` updated with bot setup instructions

## 🎯 Ralph Command

Complete this build in phases:
1. Discord bot infrastructure + channel monitoring
2. Claude API integration with web_search
3. Intelligence check logic (timeline, news, flags)
4. Orchestrator integration
5. Testing with real alerts

Output <promise>INTELLIGENCE_BOT_COMPLETE</promise> when:
- Bot responds to test "high_potential" message
- Claude analysis includes web search results
- Bot integrated in orchestrator
- All acceptance criteria met
- Successfully catches "event already happened" scenario

--max-iterations 40