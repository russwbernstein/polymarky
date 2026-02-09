# intelligence.py
"""
Claude-powered intelligence pipeline for Polymarket high-potential opportunities.
Consumes from a queue, calls Anthropic API with web search, and posts
structured sanity-check reports to Discord.
"""

import os
import time
import logging
import traceback
from datetime import datetime
from typing import Dict, Optional

from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger("intelligence")

ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "")
RATE_LIMIT_SECONDS = 60  # Max 1 Claude call per 60 seconds
CACHE_MINUTES = 5         # Skip re-analysis within 5 minutes


class IntelligencePipeline:
    """
    Consumes high_potential opportunities from a queue, runs Claude
    sanity-check analysis with web search, saves results to DB,
    and sends Discord webhook reports.
    """

    def __init__(self, queue, shutdown_event):
        self._queue = queue
        self._shutdown = shutdown_event
        self._last_api_call: float = 0.0
        self._client = None

    def _get_client(self):
        """Lazy-init the Anthropic client."""
        if self._client is None:
            if not ANTHROPIC_API_KEY:
                logger.warning("[INTELLIGENCE] ANTHROPIC_API_KEY not set - pipeline disabled")
                return None
            try:
                import anthropic
                self._client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)
            except Exception as e:
                logger.error(f"[INTELLIGENCE] Failed to init Anthropic client: {e}")
                return None
        return self._client

    def run(self):
        """Main loop: consume from queue, rate limit, analyze, report."""
        from database import get_recent_intelligence_check
        from notifications import send_error_alert

        logger.info("[INTELLIGENCE] Pipeline thread started.")
        print("[INTELLIGENCE] Pipeline thread started.")

        while not self._shutdown.is_set():
            try:
                # Block on queue with timeout so we can check shutdown
                try:
                    opp = self._queue.get(timeout=5)
                except Exception:
                    # queue.Empty
                    continue

                market_id = opp.get("market_id", "")
                question = opp.get("market_question", "")[:80]
                print(f"[INTELLIGENCE] Queued: {question}...")

                # Dedup: skip if analyzed within CACHE_MINUTES
                if self._is_cached(market_id):
                    print(f"[INTELLIGENCE] Skipped (cached): {question}...")
                    continue

                # Rate limit: wait if needed
                self._enforce_rate_limit()

                # Analyze
                result = self._analyze_opportunity(opp)
                if result is None:
                    print(f"[INTELLIGENCE] Analysis failed for: {question}...")
                    continue

                # Save to DB
                try:
                    from database import log_intelligence_check
                    log_intelligence_check(
                        opportunity_id=opp.get("opportunity_id"),
                        market_id=market_id,
                        market_question=opp.get("market_question", ""),
                        signal_type=opp.get("signal_type", ""),
                        current_price=opp.get("current_price", 0),
                        price_change_pct=opp.get("price_change_pct", 0),
                        timeline_status=result.get("timeline_status", ""),
                        news_status=result.get("news_status", ""),
                        risk_flags=result.get("risk_flags", ""),
                        recommendation=result.get("recommendation", ""),
                        confidence=result.get("confidence", ""),
                        reasoning=result.get("reasoning", ""),
                        claude_raw_response=result.get("raw_response", ""),
                    )
                except Exception as e:
                    print(f"[INTELLIGENCE] DB save error: {e}")

                # Send Discord report
                try:
                    from notifications import send_intelligence_report
                    send_intelligence_report(
                        market_id=market_id,
                        market_question=opp.get("market_question", ""),
                        signal_type=opp.get("signal_type", ""),
                        current_price=opp.get("current_price", 0),
                        price_change_pct=opp.get("price_change_pct", 0),
                        recommendation=result.get("recommendation", "CAUTION"),
                        confidence=result.get("confidence", "LOW"),
                        timeline_status=result.get("timeline_status", ""),
                        news_status=result.get("news_status", ""),
                        risk_flags=result.get("risk_flags", ""),
                        reasoning=result.get("reasoning", ""),
                    )
                except Exception as e:
                    print(f"[INTELLIGENCE] Discord send error: {e}")

                rec = result.get("recommendation", "?")
                print(f"[INTELLIGENCE] Done: {question}... -> {rec}")

            except Exception as e:
                print(f"[INTELLIGENCE] Loop error: {e}")
                traceback.print_exc()
                try:
                    send_error_alert(str(e), context="intelligence_pipeline")
                except Exception:
                    pass
                # Don't spin on repeated errors
                self._shutdown.wait(timeout=30)

        print("[INTELLIGENCE] Pipeline thread exited.")

    def _enforce_rate_limit(self):
        """Sleep if less than RATE_LIMIT_SECONDS since last API call."""
        elapsed = time.time() - self._last_api_call
        if elapsed < RATE_LIMIT_SECONDS:
            wait = RATE_LIMIT_SECONDS - elapsed
            print(f"[INTELLIGENCE] Rate limit: waiting {wait:.0f}s")
            self._shutdown.wait(timeout=wait)

    def _is_cached(self, market_id: str) -> bool:
        """Check if this market was analyzed within CACHE_MINUTES."""
        try:
            from database import get_recent_intelligence_check
            return get_recent_intelligence_check(market_id, minutes=CACHE_MINUTES) is not None
        except Exception:
            return False

    def _analyze_opportunity(self, opp: Dict) -> Optional[Dict]:
        """Call Claude API with web search and return structured analysis."""
        client = self._get_client()
        if client is None:
            return None

        prompt = self._build_prompt(opp)

        try:
            self._last_api_call = time.time()
            response = client.messages.create(
                model="claude-sonnet-4-20250514",
                max_tokens=1500,
                tools=[{
                    "type": "web_search_20250305",
                    "name": "web_search",
                    "max_uses": 3,
                }],
                system=(
                    "You are a prediction market analyst. Your job is to sanity-check "
                    "trading opportunities on Polymarket. For each opportunity:\n"
                    "1. Check if the event has a known deadline/timeline\n"
                    "2. Search for recent news about the event\n"
                    "3. Detect if this is a one-way/resolved event (already happened)\n"
                    "4. Flag extreme prices or suspicious patterns\n"
                    "5. Return a structured analysis\n\n"
                    "ALWAYS respond with these exact sections:\n"
                    "TIMELINE: <status of event timeline, e.g. 'Ongoing', 'Expired', 'Imminent'>\n"
                    "NEWS: <brief summary of recent relevant news>\n"
                    "RISK_FLAGS: <comma-separated flags, or 'None'>\n"
                    "RECOMMENDATION: <PROCEED|CAUTION|SKIP>\n"
                    "CONFIDENCE: <HIGH|MEDIUM|LOW>\n"
                    "REASONING: <1-2 sentence explanation>"
                ),
                messages=[{"role": "user", "content": prompt}],
            )

            # Extract text from response
            raw_text = ""
            for block in response.content:
                if hasattr(block, "text"):
                    raw_text += block.text

            result = self._parse_response(raw_text)
            result["raw_response"] = raw_text
            return result

        except Exception as e:
            print(f"[INTELLIGENCE] Claude API error: {e}")
            traceback.print_exc()
            return None

    def _build_prompt(self, opp: Dict) -> str:
        """Build the analysis prompt from opportunity data."""
        price_cents = opp.get("current_price", 0) * 100
        insider_info = ""
        if opp.get("insider_count", 0) > 0:
            names = opp.get("insider_names", [])
            insider_info = (
                f"\nInsider interest: {opp['insider_count']} insider wallet(s) "
                f"holding positions"
            )
            if names:
                insider_info += f" ({', '.join(names[:3])})"

        return (
            f"Sanity-check this Polymarket trading opportunity:\n\n"
            f"Market Question: {opp.get('market_question', 'Unknown')}\n"
            f"Signal: {opp.get('signal_type', '')} (price {'dip' if opp.get('signal_type') == 'DIP' else 'spike'})\n"
            f"Current Price: {price_cents:.1f} cents (probability ~{price_cents:.0f}%)\n"
            f"Price Change: {opp.get('price_change_pct', 0):+.1f}%\n"
            f"Volume: ${opp.get('volume', 0):,.0f}\n"
            f"Category: {opp.get('market_category', 'Unknown')}\n"
            f"Price Tier: {opp.get('price_tier', 'Unknown')}"
            f"{insider_info}\n\n"
            f"Please search for recent news about this event and assess whether "
            f"this is a legitimate trading opportunity or a trap (e.g. event already "
            f"resolved, deadline passed, misleading question)."
        )

    def _parse_response(self, response_text: str) -> Dict:
        """Extract structured fields from Claude's response text."""
        result = {
            "timeline_status": "",
            "news_status": "",
            "risk_flags": "",
            "recommendation": "CAUTION",
            "confidence": "LOW",
            "reasoning": "",
        }

        lines = response_text.strip().split("\n")
        for line in lines:
            line_stripped = line.strip()
            upper = line_stripped.upper()

            if upper.startswith("TIMELINE:"):
                result["timeline_status"] = line_stripped[len("TIMELINE:"):].strip()
            elif upper.startswith("NEWS:"):
                result["news_status"] = line_stripped[len("NEWS:"):].strip()
            elif upper.startswith("RISK_FLAGS:") or upper.startswith("RISK FLAGS:"):
                colon_idx = line_stripped.index(":")
                result["risk_flags"] = line_stripped[colon_idx + 1:].strip()
            elif upper.startswith("RECOMMENDATION:"):
                val = line_stripped[len("RECOMMENDATION:"):].strip().upper()
                if val in ("PROCEED", "CAUTION", "SKIP"):
                    result["recommendation"] = val
            elif upper.startswith("CONFIDENCE:"):
                val = line_stripped[len("CONFIDENCE:"):].strip().upper()
                if val in ("HIGH", "MEDIUM", "LOW"):
                    result["confidence"] = val
            elif upper.startswith("REASONING:"):
                result["reasoning"] = line_stripped[len("REASONING:"):].strip()

        return result
