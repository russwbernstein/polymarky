# notifications.py
"""
Discord webhook notification system for Polymarket Trading System
Sends formatted embeds for opportunities, insider alerts, errors, and summaries.
"""

import os
import time
import requests
import traceback
from datetime import datetime
from typing import Optional
from dotenv import load_dotenv

load_dotenv()

DISCORD_WEBHOOK_URL = os.getenv("DISCORD_WEBHOOK_URL")

# Rate limiting: track last send time per alert type
_last_sent: dict = {}
RATE_LIMIT_SECONDS = 60  # Max 1 notification per type per minute

# Embed colors
COLOR_OPPORTUNITY = 0xFF6600  # Orange
COLOR_INSIDER = 0xFF0000      # Red
COLOR_ERROR = 0x990000        # Dark red
COLOR_SUMMARY = 0x00FF00      # Green
COLOR_INFO = 0x3498DB         # Blue


def _is_rate_limited(alert_type: str) -> bool:
    """Check if this alert type is rate-limited."""
    now = time.time()
    last = _last_sent.get(alert_type, 0)
    if now - last < RATE_LIMIT_SECONDS:
        return True
    _last_sent[alert_type] = now
    return False


def _send_embed(title: str, description: str, color: int,
                alert_type: str, fields: Optional[list] = None) -> bool:
    """
    Send a Discord webhook embed.
    Returns True on success, False on failure.
    Never raises exceptions (fails silently to avoid crashing scanner).
    """
    if not DISCORD_WEBHOOK_URL:
        return False

    if _is_rate_limited(alert_type):
        return False

    payload = {
        "embeds": [{
            "title": title,
            "description": description,
            "color": color,
            "timestamp": datetime.utcnow().isoformat(),
            "footer": {"text": "Polymarket Trading System"}
        }]
    }

    if fields:
        payload["embeds"][0]["fields"] = fields

    try:
        resp = requests.post(DISCORD_WEBHOOK_URL, json=payload, timeout=10)
        return resp.status_code in (200, 204)
    except Exception:
        return False


def send_opportunity_alert(market_question: str, signal_type: str,
                           action: str, current_price: float,
                           price_change_pct: float, confidence: str,
                           volume: float = 0, strategy: str = "",
                           price_tier: str = None, market_category: str = None,
                           time_window: str = None, high_potential: bool = False,
                           insider_count: int = 0, insider_names: list = None) -> bool:
    """Send wave trading opportunity notification with pattern indicators."""
    # Build pattern flags display
    flags = []
    if price_tier:
        tier_emoji = {"very_cheap": "💎", "cheap": "🟢", "low": "🟡",
                      "medium": "🟠", "high": "🔴"}.get(price_tier, "")
        flags.append(f"{tier_emoji} {price_tier.replace('_', ' ').title()}")
    if market_category:
        flags.append(f"📊 {market_category}")
    if time_window:
        window_emoji = {"overnight": "🌙", "morning": "🌅",
                        "afternoon": "☀️", "evening": "🌆"}.get(time_window, "")
        flags.append(f"{window_emoji} {time_window.title()}")

    flags_str = " | ".join(flags) if flags else ""

    # High potential or insider interest gets special treatment
    has_insider = insider_count > 0
    title_prefix = ""
    if high_potential and has_insider:
        title_prefix = "⭐🎯 HP + INSIDER: "
    elif high_potential:
        title_prefix = "⭐ HIGH POTENTIAL: "
    elif has_insider:
        title_prefix = "🎯 INSIDER INTEREST: "

    title = f"{title_prefix}Wave: {signal_type} Detected"

    description = (
        f"**Market:** {market_question[:100]}\n"
        f"**Signal:** {signal_type} | **Action:** {action}\n"
        f"**Price:** {current_price:.2f}c | **Change:** {price_change_pct:+.1f}%\n"
        f"**Confidence:** {confidence}"
    )

    if flags_str:
        description += f"\n\n**Indicators:** {flags_str}"

    fields = []
    if volume:
        fields.append({"name": "Volume", "value": f"${volume:,.0f}", "inline": True})
    if strategy:
        fields.append({"name": "Strategy", "value": strategy, "inline": True})
    if high_potential:
        fields.append({"name": "🎯 Signal", "value": "High potential 2x opportunity", "inline": False})

    # Add insider info
    if has_insider:
        names = insider_names[:3] if insider_names else []
        insider_str = f"{insider_count} insider(s) holding"
        if names:
            insider_str += f": {', '.join(names)}"
        fields.append({"name": "👀 Insider Interest", "value": insider_str, "inline": False})

    # Color priority: insider > high_potential > normal
    if has_insider:
        color = 0x9B59B6  # Purple for insider interest
    elif high_potential:
        color = 0x00FF00  # Green for high potential
    else:
        color = COLOR_OPPORTUNITY  # Orange

    return _send_embed(
        title=title,
        description=description,
        color=color,
        alert_type=f"opportunity_{signal_type}",
        fields=fields or None
    )


def send_insider_alert(wallet_nickname: str, insider_score: int,
                       market_question: str, outcome: str = "",
                       size: float = 0, category: str = "") -> bool:
    """Send insider wallet activity notification."""
    description = (
        f"**Wallet:** {wallet_nickname}\n"
        f"**Insider Score:** {insider_score}/100\n"
        f"**Market:** {market_question[:100]}\n"
        f"**Outcome:** {outcome}\n"
        f"**Size:** {size:.2f} shares"
    )
    fields = []
    if category:
        fields.append({"name": "Category", "value": category, "inline": True})
    signal = "STRONG COPY" if insider_score > 80 else "MONITOR"
    fields.append({"name": "Signal", "value": signal, "inline": True})

    return _send_embed(
        title="Insider Wallet Activity",
        description=description,
        color=COLOR_INSIDER,
        alert_type=f"insider_{wallet_nickname}",
        fields=fields
    )


def send_error_alert(error_message: str, context: str = "",
                     stack_trace: str = "") -> bool:
    """Send system error notification."""
    description = f"**Error:** {error_message[:200]}"
    if context:
        description += f"\n**Context:** {context}"
    if stack_trace:
        description += f"\n```\n{stack_trace[:500]}\n```"

    return _send_embed(
        title="System Error",
        description=description,
        color=COLOR_ERROR,
        alert_type="error"
    )


def send_daily_summary(uptime_hours: float, total_scans: int,
                       opportunities: dict, errors: int = 0,
                       markets_scanned: int = 0) -> bool:
    """
    Send daily performance summary.
    opportunities: dict of {signal_type: count}
    """
    total_opps = sum(opportunities.values())
    opp_breakdown = "\n".join(
        f"  {k}: {v}" for k, v in opportunities.items()
    ) if opportunities else "  None"

    description = (
        f"**Uptime:** {uptime_hours:.1f} hours\n"
        f"**Total Scans:** {total_scans:,}\n"
        f"**Markets Scanned:** {markets_scanned:,}\n"
        f"**Opportunities Detected:** {total_opps}\n"
        f"{opp_breakdown}\n"
        f"**Errors:** {errors}"
    )

    return _send_embed(
        title="Daily Summary",
        description=description,
        color=COLOR_SUMMARY,
        alert_type="daily_summary"
    )


def send_intelligence_report(market_id: str, market_question: str,
                             signal_type: str, current_price: float,
                             price_change_pct: float, recommendation: str,
                             confidence: str, timeline_status: str,
                             news_status: str, risk_flags: str,
                             reasoning: str) -> bool:
    """Send a Claude intelligence sanity-check report to Discord."""
    color_map = {
        "PROCEED": 0x3498DB,   # Blue
        "CAUTION": 0xFFFF00,   # Yellow
        "SKIP": 0xFF0000,      # Red
    }
    color = color_map.get(recommendation, 0xFFFF00)

    price_cents = current_price * 100
    description = (
        f"**Market:** {market_question[:120]}\n"
        f"**Signal:** {signal_type} | **Price:** {price_cents:.1f}c | "
        f"**Change:** {price_change_pct:+.1f}%"
    )

    fields = [
        {"name": "Timeline", "value": timeline_status or "Unknown", "inline": True},
        {"name": "News Check", "value": (news_status or "No data")[:200], "inline": False},
        {"name": "Risk Flags", "value": risk_flags or "None", "inline": True},
        {"name": "Confidence", "value": confidence, "inline": True},
        {"name": "Claude's Take", "value": (reasoning or "N/A")[:300], "inline": False},
    ]

    return _send_embed(
        title=f"SANITY CHECK: {recommendation}",
        description=description,
        color=color,
        alert_type=f"intelligence_{market_id}",
        fields=fields,
    )


def send_info(title: str, message: str) -> bool:
    """Send a general info notification."""
    return _send_embed(
        title=title,
        description=message,
        color=COLOR_INFO,
        alert_type="info"
    )


if __name__ == "__main__":
    # Test notifications
    if not DISCORD_WEBHOOK_URL:
        print("DISCORD_WEBHOOK_URL not set in .env - skipping test")
    else:
        success = send_info("Test Notification", "Polymarket Trading System is online.")
        print(f"Test notification sent: {'OK' if success else 'FAILED'}")
