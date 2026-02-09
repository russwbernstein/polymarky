# database.py
"""
SQLite database for Polymarket Trading System
Handles connection, initialization, and helper functions
"""

import sqlite3
import os
from datetime import datetime
from typing import List, Dict, Optional

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "polymarket_data.db")


def get_connection() -> sqlite3.Connection:
    """Get database connection with row factory"""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db():
    """
    Initialize database with all tables.
    Idempotent - safe to run multiple times.
    """
    conn = get_connection()
    cursor = conn.cursor()

    cursor.executescript("""
        CREATE TABLE IF NOT EXISTS opportunities (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp DATETIME DEFAULT CURRENT_TIMESTAMP,
            market_id TEXT NOT NULL,
            market_question TEXT,
            signal_type TEXT,
            strategy TEXT,
            action TEXT,
            current_price REAL,
            previous_price REAL,
            price_change_pct REAL,
            volume REAL,
            confidence TEXT,
            executed BOOLEAN DEFAULT 0,
            notes TEXT,
            -- Pattern indicator flags
            price_tier TEXT,
            market_category TEXT,
            time_window TEXT,
            high_potential BOOLEAN DEFAULT 0
        );

        CREATE INDEX IF NOT EXISTS idx_opportunities_timestamp ON opportunities(timestamp);
        CREATE INDEX IF NOT EXISTS idx_opportunities_signal_type ON opportunities(signal_type);

        CREATE TABLE IF NOT EXISTS tracked_wallets (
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
            active BOOLEAN DEFAULT 1,
            source TEXT DEFAULT 'manual',
            leaderboard_rank INTEGER,
            leaderboard_category TEXT,
            last_leaderboard_sync DATETIME
        );

        CREATE TABLE IF NOT EXISTS wallet_positions (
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

        -- Active insider positions (synced snapshot of current holdings)
        CREATE TABLE IF NOT EXISTS insider_positions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            wallet_address TEXT NOT NULL,
            wallet_nickname TEXT,
            insider_score INTEGER,
            condition_id TEXT NOT NULL,
            asset_id TEXT,
            market_question TEXT,
            size REAL,
            avg_price REAL,
            current_value REAL,
            pnl REAL,
            pnl_percent REAL,
            last_synced DATETIME DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(wallet_address, asset_id)
        );

        CREATE INDEX IF NOT EXISTS idx_insider_positions_condition ON insider_positions(condition_id);
        CREATE INDEX IF NOT EXISTS idx_insider_positions_wallet ON insider_positions(wallet_address);

        CREATE TABLE IF NOT EXISTS market_states (
            market_id TEXT PRIMARY KEY,
            market_question TEXT,
            status TEXT DEFAULT 'WATCHING',
            status_price REAL,
            status_time DATETIME DEFAULT CURRENT_TIMESTAMP,
            entry_price REAL,
            entry_time DATETIME,
            paper_position_size REAL DEFAULT 0,
            last_notified_status TEXT,
            last_notified_time DATETIME
        );

        CREATE INDEX IF NOT EXISTS idx_market_states_status ON market_states(status);

        CREATE TABLE IF NOT EXISTS positions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            market_id TEXT NOT NULL,
            market_question TEXT,
            side TEXT,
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

        CREATE TABLE IF NOT EXISTS intelligence_checks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            opportunity_id INTEGER,
            market_id TEXT,
            market_question TEXT,
            signal_type TEXT,
            current_price REAL,
            price_change_pct REAL,
            timeline_status TEXT,
            news_status TEXT,
            risk_flags TEXT,
            recommendation TEXT,
            confidence TEXT,
            reasoning TEXT,
            claude_raw_response TEXT,
            analyzed_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (opportunity_id) REFERENCES opportunities(id)
        );

        CREATE INDEX IF NOT EXISTS idx_intelligence_market_id ON intelligence_checks(market_id);
        CREATE INDEX IF NOT EXISTS idx_intelligence_analyzed_at ON intelligence_checks(analyzed_at);

        -- Live snapshot of user's own positions (replaced on each sync)
        CREATE TABLE IF NOT EXISTS my_positions (
            asset_id TEXT PRIMARY KEY,
            condition_id TEXT,
            market_question TEXT,
            size REAL,
            avg_price REAL,
            current_value REAL,
            pnl REAL,
            pnl_percent REAL,
            last_synced DATETIME DEFAULT CURRENT_TIMESTAMP
        );

        CREATE INDEX IF NOT EXISTS idx_my_positions_condition ON my_positions(condition_id);

        -- Append-only log of detected entries/exits
        CREATE TABLE IF NOT EXISTS my_trades (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            condition_id TEXT,
            asset_id TEXT,
            market_question TEXT,
            trade_type TEXT,
            size REAL,
            size_delta REAL,
            price REAL,
            value REAL,
            pnl REAL,
            pnl_percent REAL,
            detected_at DATETIME DEFAULT CURRENT_TIMESTAMP
        );

        CREATE INDEX IF NOT EXISTS idx_my_trades_detected ON my_trades(detected_at);
        CREATE INDEX IF NOT EXISTS idx_my_trades_condition ON my_trades(condition_id);

        -- Paper trading positions for 15-minute premium capture strategy
        CREATE TABLE IF NOT EXISTS paper_positions (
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
            winner TEXT,
            final_pnl REAL,
            final_pnl_percent REAL,

            -- Strategy tracking
            exit_reason TEXT,
            premium_captured BOOLEAN DEFAULT 0,
            max_combined_seen REAL,
            time_remaining_at_entry REAL,

            last_updated DATETIME DEFAULT CURRENT_TIMESTAMP
        );

        CREATE INDEX IF NOT EXISTS idx_paper_positions_open ON paper_positions(is_closed);
        CREATE INDEX IF NOT EXISTS idx_paper_positions_entry ON paper_positions(entry_time);
        CREATE INDEX IF NOT EXISTS idx_paper_positions_market ON paper_positions(market_id);

        -- Price snapshots for analyzing market movement patterns over time
        CREATE TABLE IF NOT EXISTS price_snapshots (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            market_id TEXT NOT NULL,
            crypto TEXT,
            timestamp DATETIME DEFAULT CURRENT_TIMESTAMP,
            yes_price REAL,
            no_price REAL,
            time_remaining REAL
        );

        CREATE INDEX IF NOT EXISTS idx_snapshots_market ON price_snapshots(market_id);
        CREATE INDEX IF NOT EXISTS idx_snapshots_time ON price_snapshots(timestamp);

        -- Paper trading sessions (non-destructive reset)
        CREATE TABLE IF NOT EXISTS paper_sessions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            started_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            ended_at TEXT,
            notes TEXT
        );
    """)

    # Add new columns if they don't exist (migration for existing DBs)
    try:
        cursor.execute("ALTER TABLE opportunities ADD COLUMN price_tier TEXT")
    except sqlite3.OperationalError:
        pass  # Column already exists
    try:
        cursor.execute("ALTER TABLE opportunities ADD COLUMN market_category TEXT")
    except sqlite3.OperationalError:
        pass
    try:
        cursor.execute("ALTER TABLE opportunities ADD COLUMN time_window TEXT")
    except sqlite3.OperationalError:
        pass
    try:
        cursor.execute("ALTER TABLE opportunities ADD COLUMN high_potential BOOLEAN DEFAULT 0")
    except sqlite3.OperationalError:
        pass

    # Wallet table migrations
    for col, col_def in [
        ("source", "TEXT DEFAULT 'manual'"),
        ("leaderboard_rank", "INTEGER"),
        ("leaderboard_category", "TEXT"),
        ("last_leaderboard_sync", "DATETIME"),
    ]:
        try:
            cursor.execute(f"ALTER TABLE tracked_wallets ADD COLUMN {col} {col_def}")
        except sqlite3.OperationalError:
            pass  # Column already exists

    # Paper positions migrations
    for col, col_def in [
        ("strategy", "TEXT DEFAULT 'BOTH_SIDES'"),
        ("realized_pnl", "REAL DEFAULT 0"),
        ("ladder_sells", "INTEGER DEFAULT 0"),
        ("estimated_fees", "REAL DEFAULT 0"),
        ("order_id", "TEXT"),
        ("session_id", "INTEGER"),
        ("last_conviction_side", "TEXT"),
        ("conviction_buys", "INTEGER DEFAULT 1"),
        ("recovery_ladder", "BOOLEAN DEFAULT 0"),
        ("confidence_score", "INTEGER"),
    ]:
        try:
            cursor.execute(
                f"ALTER TABLE paper_positions ADD COLUMN {col} {col_def}"
            )
        except sqlite3.OperationalError:
            pass  # Column already exists

    # Backfill last_conviction_side for existing CONVICTION positions
    cursor.execute("""
        UPDATE paper_positions
        SET last_conviction_side = CASE
            WHEN yes_shares > 0 AND (no_shares IS NULL OR no_shares = 0) THEN 'YES'
            WHEN no_shares > 0 AND (yes_shares IS NULL OR yes_shares = 0) THEN 'NO'
            ELSE NULL
        END
        WHERE strategy = 'CONVICTION'
          AND last_conviction_side IS NULL
    """)

    # Auto-create session 1 if no sessions exist
    existing_sessions = cursor.execute("SELECT COUNT(*) FROM paper_sessions").fetchone()[0]
    if existing_sessions == 0:
        cursor.execute("INSERT INTO paper_sessions (started_at) VALUES (CURRENT_TIMESTAMP)")
        print("  Created initial session #1")

    # Backfill any paper_positions with NULL session_id to session 1
    cursor.execute("""
        UPDATE paper_positions SET session_id = 1
        WHERE session_id IS NULL
    """)
    backfilled = cursor.rowcount
    if backfilled > 0:
        print(f"  Backfilled {backfilled} paper_positions to session #1")

    conn.commit()
    conn.close()
    print(f"Database initialized: {DB_PATH}")


# --- Opportunity helpers ---

def log_opportunity(market_id: str, market_question: str, signal_type: str,
                    strategy: str, action: str, current_price: float,
                    previous_price: float, price_change_pct: float,
                    volume: float = 0, confidence: str = "MEDIUM",
                    notes: str = None, price_tier: str = None,
                    market_category: str = None, time_window: str = None,
                    high_potential: bool = False) -> int:
    """Log a detected opportunity. Returns row id."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("""
        INSERT INTO opportunities
            (market_id, market_question, signal_type, strategy, action,
             current_price, previous_price, price_change_pct, volume,
             confidence, notes, price_tier, market_category, time_window,
             high_potential)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (market_id, market_question, signal_type, strategy, action,
          current_price, previous_price, price_change_pct, volume,
          confidence, notes, price_tier, market_category, time_window,
          1 if high_potential else 0))
    conn.commit()
    row_id = cursor.lastrowid
    conn.close()
    return row_id


def get_recent_opportunities(hours: int = 24, signal_type: str = None) -> List[Dict]:
    """Get opportunities from the last N hours."""
    conn = get_connection()
    query = "SELECT * FROM opportunities WHERE timestamp > datetime('now', ?)"
    params = [f"-{hours} hours"]
    if signal_type:
        query += " AND signal_type = ?"
        params.append(signal_type)
    query += " ORDER BY timestamp DESC"
    rows = conn.execute(query, params).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_opportunity_counts(hours: int = 24) -> Dict[str, int]:
    """Get opportunity counts by signal type for last N hours."""
    conn = get_connection()
    rows = conn.execute("""
        SELECT signal_type, COUNT(*) as count
        FROM opportunities
        WHERE timestamp > datetime('now', ?)
        GROUP BY signal_type
    """, [f"-{hours} hours"]).fetchall()
    conn.close()
    return {r["signal_type"]: r["count"] for r in rows}


# --- Wallet helpers ---

def upsert_wallet(address: str, nickname: str = None, category: str = None,
                  insider_score: int = None, source: str = None) -> None:
    """Insert or update a tracked wallet."""
    conn = get_connection()
    conn.execute("""
        INSERT INTO tracked_wallets (address, nickname, category, insider_score, source)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(address) DO UPDATE SET
            nickname = COALESCE(excluded.nickname, tracked_wallets.nickname),
            category = COALESCE(excluded.category, tracked_wallets.category),
            insider_score = COALESCE(excluded.insider_score, tracked_wallets.insider_score),
            source = COALESCE(excluded.source, tracked_wallets.source)
    """, (address.lower(), nickname, category, insider_score, source or 'manual'))
    conn.commit()
    conn.close()


def upsert_leaderboard_wallet(address: str, nickname: str, category: str,
                              rank: int, pnl: float = None, volume: float = None,
                              leaderboard_category: str = "OVERALL") -> bool:
    """
    Insert or update a wallet from leaderboard sync.
    Returns True if this is a new wallet, False if updated.
    """
    conn = get_connection()
    cursor = conn.cursor()

    # Ensure rank is int
    rank = int(rank) if rank else 99

    # Check if wallet exists
    existing = cursor.execute(
        "SELECT id, insider_score, source FROM tracked_wallets WHERE address = ?",
        (address.lower(),)
    ).fetchone()

    # Calculate insider score based on rank (top 10 = 80-90, proportional)
    # Rank 1 = 90, Rank 10 = 80
    base_score = max(80, 90 - (rank - 1))

    now = datetime.now().isoformat()
    source_tag = f"leaderboard_{leaderboard_category.lower()}"

    if existing:
        # Update existing - preserve manually set high scores
        current_score = existing["insider_score"] or 0
        # Only lower score if it was also from leaderboard
        if existing["source"] and existing["source"].startswith("leaderboard"):
            new_score = base_score
        else:
            new_score = max(current_score, base_score)

        cursor.execute("""
            UPDATE tracked_wallets SET
                nickname = COALESCE(?, nickname),
                leaderboard_rank = ?,
                leaderboard_category = ?,
                last_leaderboard_sync = ?,
                insider_score = ?,
                total_pnl = COALESCE(?, total_pnl),
                active = 1
            WHERE address = ?
        """, (nickname, rank, leaderboard_category, now, new_score, pnl, address.lower()))
        is_new = False
    else:
        # Insert new wallet
        cursor.execute("""
            INSERT INTO tracked_wallets
                (address, nickname, category, insider_score, source,
                 leaderboard_rank, leaderboard_category, last_leaderboard_sync,
                 total_pnl, active)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1)
        """, (address.lower(), nickname, category.lower(), base_score, source_tag,
              rank, leaderboard_category, now, pnl))
        is_new = True

    conn.commit()
    conn.close()
    return is_new


def get_leaderboard_wallets() -> List[Dict]:
    """Get all wallets sourced from leaderboard."""
    conn = get_connection()
    rows = conn.execute("""
        SELECT * FROM tracked_wallets
        WHERE source LIKE 'leaderboard_%'
        ORDER BY leaderboard_category, leaderboard_rank
    """).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_wallet_count_by_source() -> Dict[str, int]:
    """Get count of wallets grouped by source."""
    conn = get_connection()
    rows = conn.execute("""
        SELECT COALESCE(source, 'manual') as source, COUNT(*) as count
        FROM tracked_wallets WHERE active = 1
        GROUP BY source
    """).fetchall()
    conn.close()
    return {r["source"]: r["count"] for r in rows}


def get_active_wallets() -> List[Dict]:
    """Get all active tracked wallets."""
    conn = get_connection()
    rows = conn.execute(
        "SELECT * FROM tracked_wallets WHERE active = 1 ORDER BY insider_score DESC"
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def update_wallet_stats(address: str, last_checked: str = None,
                        total_positions: int = None, win_rate: float = None,
                        total_pnl: float = None) -> None:
    """Update wallet statistics."""
    conn = get_connection()
    updates = []
    params = []
    if last_checked:
        updates.append("last_checked = ?")
        params.append(last_checked)
    if total_positions is not None:
        updates.append("total_positions = ?")
        params.append(total_positions)
    if win_rate is not None:
        updates.append("win_rate = ?")
        params.append(win_rate)
    if total_pnl is not None:
        updates.append("total_pnl = ?")
        params.append(total_pnl)
    if updates:
        params.append(address.lower())
        conn.execute(
            f"UPDATE tracked_wallets SET {', '.join(updates)} WHERE address = ?",
            params
        )
        conn.commit()
    conn.close()


# --- Wallet position helpers ---

def log_wallet_position(wallet_address: str, market_id: str,
                        market_question: str = None, outcome: str = None,
                        size: float = None, entry_price: float = None) -> int:
    """Log a new insider wallet position. Returns row id."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("""
        INSERT INTO wallet_positions
            (wallet_address, market_id, market_question, outcome, size, entry_price)
        VALUES (?, ?, ?, ?, ?, ?)
    """, (wallet_address.lower(), market_id, market_question, outcome, size, entry_price))
    conn.commit()
    row_id = cursor.lastrowid
    conn.close()
    return row_id


def get_wallet_positions(wallet_address: str) -> List[Dict]:
    """Get all logged positions for a wallet."""
    conn = get_connection()
    rows = conn.execute(
        "SELECT * FROM wallet_positions WHERE wallet_address = ? ORDER BY detected_at DESC",
        (wallet_address.lower(),)
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


# --- Active Insider Position helpers ---

def upsert_insider_position(wallet_address: str, wallet_nickname: str, insider_score: int,
                            condition_id: str, asset_id: str, market_question: str,
                            size: float, avg_price: float, current_value: float = None,
                            pnl: float = None, pnl_percent: float = None) -> None:
    """Insert or update an active insider position."""
    conn = get_connection()
    conn.execute("""
        INSERT INTO insider_positions
            (wallet_address, wallet_nickname, insider_score, condition_id, asset_id,
             market_question, size, avg_price, current_value, pnl, pnl_percent, last_synced)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
        ON CONFLICT(wallet_address, asset_id) DO UPDATE SET
            size = excluded.size,
            avg_price = excluded.avg_price,
            current_value = excluded.current_value,
            pnl = excluded.pnl,
            pnl_percent = excluded.pnl_percent,
            last_synced = CURRENT_TIMESTAMP
    """, (wallet_address.lower(), wallet_nickname, insider_score, condition_id, asset_id,
          market_question, size, avg_price, current_value, pnl, pnl_percent))
    conn.commit()
    conn.close()


def clear_insider_positions_for_wallet(wallet_address: str) -> None:
    """Clear all positions for a wallet (before re-syncing)."""
    conn = get_connection()
    conn.execute("DELETE FROM insider_positions WHERE wallet_address = ?",
                 (wallet_address.lower(),))
    conn.commit()
    conn.close()


def get_insider_positions_for_market(condition_id: str) -> List[Dict]:
    """Get all insider positions for a specific market/condition."""
    conn = get_connection()
    rows = conn.execute("""
        SELECT * FROM insider_positions
        WHERE condition_id = ?
        ORDER BY insider_score DESC, size DESC
    """, (condition_id,)).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_markets_with_insider_interest() -> List[Dict]:
    """Get all markets where insiders have positions, with aggregated stats."""
    conn = get_connection()
    rows = conn.execute("""
        SELECT
            condition_id,
            market_question,
            COUNT(DISTINCT wallet_address) as num_insiders,
            MAX(insider_score) as max_score,
            SUM(size) as total_size,
            AVG(avg_price) as avg_entry_price,
            GROUP_CONCAT(wallet_nickname, ', ') as wallets
        FROM insider_positions
        GROUP BY condition_id
        ORDER BY max_score DESC, num_insiders DESC
    """).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_insider_position_count() -> int:
    """Get total count of insider positions being tracked."""
    conn = get_connection()
    count = conn.execute("SELECT COUNT(*) FROM insider_positions").fetchone()[0]
    conn.close()
    return count


def get_insider_summary() -> Dict:
    """Get summary stats for insider positions."""
    conn = get_connection()
    stats = {}
    stats["total_positions"] = conn.execute(
        "SELECT COUNT(*) FROM insider_positions").fetchone()[0]
    stats["unique_markets"] = conn.execute(
        "SELECT COUNT(DISTINCT condition_id) FROM insider_positions").fetchone()[0]
    stats["unique_wallets"] = conn.execute(
        "SELECT COUNT(DISTINCT wallet_address) FROM insider_positions").fetchone()[0]
    stats["total_size"] = conn.execute(
        "SELECT COALESCE(SUM(size), 0) FROM insider_positions").fetchone()[0]
    conn.close()
    return stats


# --- Market state helpers ---

# Valid status transitions
VALID_STATUSES = ['WATCHING', 'BUY_INDICATED', 'HOLDING', 'SELL_INDICATED']


def get_market_state(market_id: str) -> Optional[Dict]:
    """Get current state for a market. Returns None if not tracked."""
    conn = get_connection()
    row = conn.execute(
        "SELECT * FROM market_states WHERE market_id = ?", (market_id,)
    ).fetchone()
    conn.close()
    return dict(row) if row else None


def upsert_market_state(market_id: str, market_question: str, status: str,
                        status_price: float, entry_price: float = None,
                        entry_time: str = None, paper_position_size: float = None) -> bool:
    """
    Update or insert market state. Returns True if status actually changed.
    """
    conn = get_connection()
    cursor = conn.cursor()

    # Check current state
    current = cursor.execute(
        "SELECT status FROM market_states WHERE market_id = ?", (market_id,)
    ).fetchone()

    status_changed = current is None or current['status'] != status

    if current is None:
        # Insert new
        cursor.execute("""
            INSERT INTO market_states
                (market_id, market_question, status, status_price, status_time,
                 entry_price, entry_time, paper_position_size)
            VALUES (?, ?, ?, ?, datetime('now'), ?, ?, ?)
        """, (market_id, market_question, status, status_price,
              entry_price, entry_time, paper_position_size or 0))
    else:
        # Update existing
        updates = ["status = ?", "status_price = ?", "status_time = datetime('now')",
                   "market_question = ?"]
        params = [status, status_price, market_question]

        if entry_price is not None:
            updates.append("entry_price = ?")
            params.append(entry_price)
        if entry_time is not None:
            updates.append("entry_time = ?")
            params.append(entry_time)
        if paper_position_size is not None:
            updates.append("paper_position_size = ?")
            params.append(paper_position_size)

        params.append(market_id)
        cursor.execute(
            f"UPDATE market_states SET {', '.join(updates)} WHERE market_id = ?",
            params
        )

    conn.commit()
    conn.close()
    return status_changed


def mark_notified(market_id: str, status: str) -> None:
    """Mark that we've sent a notification for this status."""
    conn = get_connection()
    conn.execute("""
        UPDATE market_states
        SET last_notified_status = ?, last_notified_time = datetime('now')
        WHERE market_id = ?
    """, (status, market_id))
    conn.commit()
    conn.close()


def should_notify(market_id: str, new_status: str) -> bool:
    """
    Check if we should send a notification for this market state change.
    Returns True if status changed or we haven't notified for this status.
    """
    state = get_market_state(market_id)
    if state is None:
        return True  # New market, always notify

    # Notify if status is different from last notified status
    return state.get('last_notified_status') != new_status


def get_markets_by_status(status: str) -> List[Dict]:
    """Get all markets with a given status."""
    conn = get_connection()
    rows = conn.execute(
        "SELECT * FROM market_states WHERE status = ? ORDER BY status_time DESC",
        (status,)
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def clear_stale_states(hours: int = 24) -> int:
    """
    Reset markets that have been in BUY_INDICATED or SELL_INDICATED
    for too long without action back to WATCHING.
    Returns number of markets reset.
    """
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("""
        UPDATE market_states
        SET status = 'WATCHING', status_time = datetime('now')
        WHERE status IN ('BUY_INDICATED', 'SELL_INDICATED')
        AND status_time < datetime('now', ?)
    """, (f'-{hours} hours',))
    count = cursor.rowcount
    conn.commit()
    conn.close()
    return count


def paper_buy(market_id: str, price: float, size: float = 100) -> bool:
    """Execute a paper buy. Transitions BUY_INDICATED -> HOLDING."""
    state = get_market_state(market_id)
    if state and state['status'] == 'BUY_INDICATED':
        return upsert_market_state(
            market_id=market_id,
            market_question=state['market_question'],
            status='HOLDING',
            status_price=price,
            entry_price=price,
            entry_time=datetime.now().isoformat(),
            paper_position_size=size
        )
    return False


def paper_sell(market_id: str, price: float) -> Optional[Dict]:
    """
    Execute a paper sell. Transitions SELL_INDICATED -> WATCHING.
    Returns trade summary with P&L.
    """
    state = get_market_state(market_id)
    if state and state['status'] == 'SELL_INDICATED' and state.get('entry_price'):
        entry = state['entry_price']
        size = state.get('paper_position_size', 100)
        pnl_pct = ((price - entry) / entry) * 100 if entry > 0 else 0
        pnl_dollars = size * (price - entry) / entry if entry > 0 else 0

        upsert_market_state(
            market_id=market_id,
            market_question=state['market_question'],
            status='WATCHING',
            status_price=price,
            entry_price=None,
            paper_position_size=0
        )

        return {
            'market_id': market_id,
            'market_question': state['market_question'],
            'entry_price': entry,
            'exit_price': price,
            'size': size,
            'pnl_pct': pnl_pct,
            'pnl_dollars': pnl_dollars
        }
    return None


# --- User position helpers ---

def log_position(market_id: str, market_question: str, side: str,
                 strategy: str, entry_price: float, size: float,
                 profit_target: float, stop_loss: float) -> int:
    """Log a new user position. Returns row id."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("""
        INSERT INTO positions
            (market_id, market_question, side, strategy, entry_price, size,
             profit_target, stop_loss, current_price, current_pnl)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0)
    """, (market_id, market_question, side, strategy, entry_price, size,
          profit_target, stop_loss, entry_price))
    conn.commit()
    row_id = cursor.lastrowid
    conn.close()
    return row_id


def close_position(position_id: int, exit_price: float, exit_reason: str) -> None:
    """Close a user position."""
    conn = get_connection()
    conn.execute("""
        UPDATE positions SET
            exit_price = ?, exit_time = datetime('now'),
            exit_reason = ?, is_open = 0,
            current_price = ?, current_pnl = (? - entry_price) * size
        WHERE id = ?
    """, (exit_price, exit_reason, exit_price, exit_price, position_id))
    conn.commit()
    conn.close()


def get_open_positions() -> List[Dict]:
    """Get all open user positions."""
    conn = get_connection()
    rows = conn.execute(
        "SELECT * FROM positions WHERE is_open = 1 ORDER BY entry_time DESC"
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_position_stats() -> Dict:
    """Get overall position performance stats."""
    conn = get_connection()
    row = conn.execute("""
        SELECT
            COUNT(*) as total,
            SUM(CASE WHEN is_open = 1 THEN 1 ELSE 0 END) as open_count,
            SUM(CASE WHEN is_open = 0 THEN 1 ELSE 0 END) as closed_count,
            SUM(CASE WHEN is_open = 0 AND current_pnl > 0 THEN 1 ELSE 0 END) as wins,
            SUM(current_pnl) as total_pnl
        FROM positions
    """).fetchone()
    conn.close()
    result = dict(row)
    closed = result["closed_count"] or 0
    result["win_rate"] = (result["wins"] or 0) / closed if closed > 0 else 0
    return result


# --- My position / trade helpers ---

def get_my_positions() -> Dict[str, Dict]:
    """Get all current positions as {asset_id: row_dict}."""
    conn = get_connection()
    rows = conn.execute("SELECT * FROM my_positions").fetchall()
    conn.close()
    return {r["asset_id"]: dict(r) for r in rows}


def sync_my_positions(positions: List[Dict]) -> None:
    """Replace all rows in my_positions with fresh snapshot."""
    conn = get_connection()
    conn.execute("DELETE FROM my_positions")
    for pos in positions:
        conn.execute("""
            INSERT INTO my_positions
                (asset_id, condition_id, market_question, size, avg_price,
                 current_value, pnl, pnl_percent, last_synced)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
        """, (
            pos.get("asset_id", ""),
            pos.get("condition_id", ""),
            pos.get("market_question", ""),
            pos.get("size", 0),
            pos.get("avg_price", 0),
            pos.get("current_value"),
            pos.get("pnl"),
            pos.get("pnl_percent"),
        ))
    conn.commit()
    conn.close()


def log_my_trade(condition_id: str, asset_id: str, market_question: str,
                 trade_type: str, size: float, size_delta: float,
                 price: float, value: float = None,
                 pnl: float = None, pnl_percent: float = None) -> int:
    """Log a detected trade event (OPEN/CLOSE/INCREASE/DECREASE). Returns row id."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("""
        INSERT INTO my_trades
            (condition_id, asset_id, market_question, trade_type,
             size, size_delta, price, value, pnl, pnl_percent)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (condition_id, asset_id, market_question, trade_type,
          size, size_delta, price, value, pnl, pnl_percent))
    conn.commit()
    row_id = cursor.lastrowid
    conn.close()
    return row_id


def get_my_trades(hours: int = 24) -> List[Dict]:
    """Get trade log for the last N hours."""
    conn = get_connection()
    rows = conn.execute("""
        SELECT * FROM my_trades
        WHERE detected_at > datetime('now', ?)
        ORDER BY detected_at DESC
    """, (f"-{hours} hours",)).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_my_trade_stats() -> Dict:
    """Get aggregate stats from trade history."""
    conn = get_connection()
    row = conn.execute("""
        SELECT
            COUNT(*) as total_trades,
            SUM(CASE WHEN trade_type = 'OPEN' THEN 1 ELSE 0 END) as opens,
            SUM(CASE WHEN trade_type = 'CLOSE' THEN 1 ELSE 0 END) as closes,
            SUM(CASE WHEN trade_type = 'CLOSE' AND pnl > 0 THEN 1 ELSE 0 END) as wins,
            SUM(CASE WHEN trade_type = 'CLOSE' AND pnl <= 0 THEN 1 ELSE 0 END) as losses,
            SUM(CASE WHEN trade_type = 'CLOSE' THEN pnl ELSE 0 END) as total_pnl
        FROM my_trades
    """).fetchone()
    conn.close()
    result = dict(row)
    closes = result.get("closes") or 0
    result["win_rate"] = (result.get("wins") or 0) / closes if closes > 0 else 0
    return result


# --- Intelligence check helpers ---

def log_intelligence_check(opportunity_id: Optional[int], market_id: str,
                           market_question: str, signal_type: str,
                           current_price: float, price_change_pct: float,
                           timeline_status: str, news_status: str,
                           risk_flags: str, recommendation: str,
                           confidence: str, reasoning: str,
                           claude_raw_response: str) -> int:
    """Log a Claude intelligence check result. Returns row id."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("""
        INSERT INTO intelligence_checks
            (opportunity_id, market_id, market_question, signal_type,
             current_price, price_change_pct, timeline_status, news_status,
             risk_flags, recommendation, confidence, reasoning,
             claude_raw_response)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (opportunity_id, market_id, market_question, signal_type,
          current_price, price_change_pct, timeline_status, news_status,
          risk_flags, recommendation, confidence, reasoning,
          claude_raw_response))
    conn.commit()
    row_id = cursor.lastrowid
    conn.close()
    return row_id


def get_recent_intelligence_check(market_id: str, minutes: int = 5) -> Optional[Dict]:
    """Get most recent intelligence check for a market within N minutes. Returns None if none."""
    conn = get_connection()
    row = conn.execute("""
        SELECT * FROM intelligence_checks
        WHERE market_id = ?
          AND analyzed_at > datetime('now', ?)
        ORDER BY analyzed_at DESC
        LIMIT 1
    """, (market_id, f"-{minutes} minutes")).fetchone()
    conn.close()
    return dict(row) if row else None


# --- Session helpers ---

def get_current_session() -> Dict:
    """Get the current (active, un-ended) session. Returns dict with id, started_at, etc."""
    conn = get_connection()
    row = conn.execute(
        "SELECT * FROM paper_sessions WHERE ended_at IS NULL ORDER BY id DESC LIMIT 1"
    ).fetchone()
    conn.close()
    if row:
        return dict(row)
    # Fallback: no active session — return the latest session
    conn = get_connection()
    row = conn.execute("SELECT * FROM paper_sessions ORDER BY id DESC LIMIT 1").fetchone()
    conn.close()
    return dict(row) if row else {"id": 1, "started_at": datetime.now().isoformat(), "ended_at": None, "notes": None}


def start_new_session(notes: str = None) -> int:
    """Close the current session and start a new one. Returns the new session id."""
    conn = get_connection()
    cursor = conn.cursor()
    # End all currently-open sessions
    cursor.execute(
        "UPDATE paper_sessions SET ended_at = CURRENT_TIMESTAMP WHERE ended_at IS NULL"
    )
    # Start new session
    cursor.execute(
        "INSERT INTO paper_sessions (started_at, notes) VALUES (CURRENT_TIMESTAMP, ?)",
        (notes,)
    )
    new_id = cursor.lastrowid
    conn.commit()
    conn.close()
    return new_id


def get_all_sessions() -> List[Dict]:
    """Return all sessions with summary stats (trade count, wins, losses, P&L)."""
    conn = get_connection()
    rows = conn.execute("""
        SELECT
            s.id,
            s.started_at,
            s.ended_at,
            s.notes,
            COUNT(p.id) as trade_count,
            SUM(CASE WHEN p.is_closed = 1 AND p.final_pnl > 0 THEN 1 ELSE 0 END) as wins,
            SUM(CASE WHEN p.is_closed = 1 AND p.final_pnl <= 0 THEN 1 ELSE 0 END) as losses,
            COALESCE(SUM(CASE WHEN p.is_closed = 1 THEN p.final_pnl ELSE 0 END), 0) as total_pnl
        FROM paper_sessions s
        LEFT JOIN paper_positions p ON p.session_id = s.id
        GROUP BY s.id
        ORDER BY s.id DESC
    """).fetchall()
    conn.close()
    return [dict(r) for r in rows]


# --- Paper position helpers ---

def insert_paper_position(market_id: str, market_question: str, crypto: str,
                          yes_entry_price: float, yes_shares: float,
                          no_entry_price: float, no_shares: float,
                          total_cost: float, entry_combined: float,
                          time_remaining: float = None,
                          strategy: str = "BOTH_SIDES",
                          session_id: int = None,
                          last_conviction_side: str = None,
                          confidence_score: int = None) -> int:
    """Insert a new paper position. Returns row id."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("""
        INSERT INTO paper_positions
            (market_id, market_question, crypto,
             yes_entry_price, yes_shares, no_entry_price, no_shares,
             total_cost, entry_combined,
             yes_current_price, no_current_price, current_combined,
             current_pnl, current_pnl_percent, max_combined_seen,
             time_remaining_at_entry, strategy, session_id, last_conviction_side,
             confidence_score)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 0, ?, ?, ?, ?, ?, ?)
    """, (market_id, market_question, crypto,
          yes_entry_price, yes_shares, no_entry_price, no_shares,
          total_cost, entry_combined,
          yes_entry_price, no_entry_price, entry_combined,
          entry_combined, time_remaining, strategy, session_id,
          last_conviction_side, confidence_score))
    conn.commit()
    row_id = cursor.lastrowid
    conn.close()
    return row_id


def get_open_paper_positions(session_id: int = None) -> List[Dict]:
    """Get all open (not closed) paper positions, optionally filtered by session."""
    conn = get_connection()
    query = "SELECT * FROM paper_positions WHERE is_closed = 0"
    params = []
    if session_id is not None:
        query += " AND session_id = ?"
        params.append(session_id)
    query += " ORDER BY entry_time DESC"
    rows = conn.execute(query, params).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_closed_paper_positions(limit: int = 50, session_id: int = None) -> List[Dict]:
    """Get recently closed paper positions, optionally filtered by session."""
    conn = get_connection()
    query = "SELECT * FROM paper_positions WHERE is_closed = 1"
    params = []
    if session_id is not None:
        query += " AND session_id = ?"
        params.append(session_id)
    query += " ORDER BY resolution_time DESC LIMIT ?"
    params.append(limit)
    rows = conn.execute(query, params).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def has_paper_position(market_id: str) -> bool:
    """Check if we already have an open position on this market."""
    conn = get_connection()
    row = conn.execute(
        "SELECT id FROM paper_positions WHERE market_id = ? AND is_closed = 0",
        (market_id,)
    ).fetchone()
    conn.close()
    return row is not None


def get_open_conviction_position(market_id: str) -> Optional[Dict]:
    """Get the open CONVICTION position for a market, or None."""
    conn = get_connection()
    row = conn.execute(
        "SELECT * FROM paper_positions WHERE market_id = ? AND is_closed = 0 AND strategy = 'CONVICTION'",
        (market_id,)
    ).fetchone()
    conn.close()
    return dict(row) if row else None


def has_completed_position(market_id: str) -> bool:
    """Check if we already have a closed position on this market (prevents re-entry)."""
    conn = get_connection()
    row = conn.execute(
        "SELECT id FROM paper_positions WHERE market_id = ? AND is_closed = 1 LIMIT 1",
        (market_id,)
    ).fetchone()
    conn.close()
    return row is not None


def get_total_paper_exposure(session_id: int = None) -> float:
    """Return total $ exposure across all open positions (sum of total_cost)."""
    conn = get_connection()
    if session_id is not None:
        row = conn.execute(
            "SELECT COALESCE(SUM(total_cost), 0) as total FROM paper_positions WHERE is_closed = 0 AND session_id = ?",
            (session_id,)
        ).fetchone()
    else:
        row = conn.execute(
            "SELECT COALESCE(SUM(total_cost), 0) as total FROM paper_positions WHERE is_closed = 0"
        ).fetchone()
    conn.close()
    return float(row["total"])


def get_market_exposure(market_id: str) -> float:
    """Return total $ exposure in a specific market (open positions only)."""
    conn = get_connection()
    row = conn.execute(
        "SELECT COALESCE(SUM(total_cost), 0) as total FROM paper_positions WHERE market_id = ? AND is_closed = 0",
        (market_id,)
    ).fetchone()
    conn.close()
    return float(row["total"])


def count_open_paper_positions(session_id: int = None) -> int:
    """Return count of open paper positions."""
    conn = get_connection()
    if session_id is not None:
        row = conn.execute(
            "SELECT COUNT(*) as cnt FROM paper_positions WHERE is_closed = 0 AND session_id = ?",
            (session_id,)
        ).fetchone()
    else:
        row = conn.execute(
            "SELECT COUNT(*) as cnt FROM paper_positions WHERE is_closed = 0"
        ).fetchone()
    conn.close()
    return int(row["cnt"])


def add_conviction_shares(position_id: int, side: str, price: float,
                          shares: float, cost: float) -> None:
    """
    Add shares to an existing CONVICTION position (hedge buy).
    Calculates weighted-average entry price for the side being added,
    accumulates total_cost, and updates tracking fields.
    """
    conn = get_connection()
    pos = conn.execute("SELECT * FROM paper_positions WHERE id = ?",
                       (position_id,)).fetchone()
    if not pos:
        conn.close()
        return

    pos = dict(pos)

    if side == "YES":
        old_shares = pos["yes_shares"] or 0
        old_price = pos["yes_entry_price"] or 0
        new_total_shares = old_shares + shares
        if new_total_shares > 0:
            weighted_price = (old_price * old_shares + price * shares) / new_total_shares
        else:
            weighted_price = price
        conn.execute("""
            UPDATE paper_positions SET
                yes_entry_price = ?,
                yes_shares = ?,
                total_cost = COALESCE(total_cost, 0) + ?,
                last_conviction_side = 'YES',
                conviction_buys = COALESCE(conviction_buys, 1) + 1,
                last_updated = CURRENT_TIMESTAMP
            WHERE id = ?
        """, (weighted_price, new_total_shares, cost, position_id))
    else:
        old_shares = pos["no_shares"] or 0
        old_price = pos["no_entry_price"] or 0
        new_total_shares = old_shares + shares
        if new_total_shares > 0:
            weighted_price = (old_price * old_shares + price * shares) / new_total_shares
        else:
            weighted_price = price
        conn.execute("""
            UPDATE paper_positions SET
                no_entry_price = ?,
                no_shares = ?,
                total_cost = COALESCE(total_cost, 0) + ?,
                last_conviction_side = 'NO',
                conviction_buys = COALESCE(conviction_buys, 1) + 1,
                last_updated = CURRENT_TIMESTAMP
            WHERE id = ?
        """, (weighted_price, new_total_shares, cost, position_id))

    conn.commit()
    conn.close()


def activate_recovery_ladder(position_id: int, side: str, price: float,
                             shares: float, cost: float) -> None:
    """
    Activate recovery ladder on a CONVICTION position: buy the other side
    and flip into active laddering mode.
    """
    conn = get_connection()
    if side == "YES":
        conn.execute("""
            UPDATE paper_positions SET
                yes_entry_price = ?,
                yes_shares = ?,
                total_cost = COALESCE(total_cost, 0) + ?,
                recovery_ladder = 1,
                last_updated = CURRENT_TIMESTAMP
            WHERE id = ?
        """, (price, shares, cost, position_id))
    else:
        conn.execute("""
            UPDATE paper_positions SET
                no_entry_price = ?,
                no_shares = ?,
                total_cost = COALESCE(total_cost, 0) + ?,
                recovery_ladder = 1,
                last_updated = CURRENT_TIMESTAMP
            WHERE id = ?
        """, (price, shares, cost, position_id))
    conn.commit()
    conn.close()


def update_paper_position_prices(position_id: int, yes_current: float,
                                 no_current: float, pnl: float,
                                 pnl_percent: float) -> None:
    """Update current prices and P&L for an open position."""
    combined = yes_current + no_current
    conn = get_connection()
    conn.execute("""
        UPDATE paper_positions SET
            yes_current_price = ?,
            no_current_price = ?,
            current_combined = ?,
            current_pnl = ?,
            current_pnl_percent = ?,
            max_combined_seen = MAX(COALESCE(max_combined_seen, 0), ?),
            last_updated = CURRENT_TIMESTAMP
        WHERE id = ?
    """, (yes_current, no_current, combined, pnl, pnl_percent, combined, position_id))
    conn.commit()
    conn.close()


def mark_paper_side_sold(position_id: int, side: str, sell_price: float,
                         pnl: float) -> None:
    """Mark YES or NO side as sold (premium capture)."""
    conn = get_connection()
    now = datetime.now().isoformat()
    if side.upper() == "YES":
        conn.execute("""
            UPDATE paper_positions SET
                yes_sold = 1, yes_sell_price = ?, yes_sell_time = ?, yes_pnl = ?,
                premium_captured = 1, last_updated = CURRENT_TIMESTAMP
            WHERE id = ?
        """, (sell_price, now, pnl, position_id))
    else:
        conn.execute("""
            UPDATE paper_positions SET
                no_sold = 1, no_sell_price = ?, no_sell_time = ?, no_pnl = ?,
                premium_captured = 1, last_updated = CURRENT_TIMESTAMP
            WHERE id = ?
        """, (sell_price, now, pnl, position_id))
    conn.commit()
    conn.close()


def rebuy_paper_side(position_id: int, side: str, buy_price: float,
                     shares: float, sold_pnl: float) -> None:
    """
    After selling a side for premium capture, rebuy it at the current price.
    Accumulates the realized P&L and resets the side for another round.
    """
    conn = get_connection()
    if side.upper() == "YES":
        conn.execute("""
            UPDATE paper_positions SET
                yes_sold = 0, yes_sell_price = NULL, yes_sell_time = NULL, yes_pnl = NULL,
                yes_entry_price = ?, yes_shares = ?,
                realized_pnl = COALESCE(realized_pnl, 0) + ?,
                ladder_sells = COALESCE(ladder_sells, 0) + 1,
                last_updated = CURRENT_TIMESTAMP
            WHERE id = ?
        """, (buy_price, shares, sold_pnl, position_id))
    else:
        conn.execute("""
            UPDATE paper_positions SET
                no_sold = 0, no_sell_price = NULL, no_sell_time = NULL, no_pnl = NULL,
                no_entry_price = ?, no_shares = ?,
                realized_pnl = COALESCE(realized_pnl, 0) + ?,
                ladder_sells = COALESCE(ladder_sells, 0) + 1,
                last_updated = CURRENT_TIMESTAMP
            WHERE id = ?
        """, (buy_price, shares, sold_pnl, position_id))
    conn.commit()
    conn.close()


def close_paper_position(position_id: int, winner: str, final_pnl: float,
                         final_pnl_percent: float, exit_reason: str) -> None:
    """Close a paper position at resolution or emergency exit."""
    conn = get_connection()
    conn.execute("""
        UPDATE paper_positions SET
            is_closed = 1,
            resolution_time = CURRENT_TIMESTAMP,
            winner = ?,
            final_pnl = ?,
            final_pnl_percent = ?,
            exit_reason = ?,
            last_updated = CURRENT_TIMESTAMP
        WHERE id = ?
    """, (winner, final_pnl, final_pnl_percent, exit_reason, position_id))
    conn.commit()
    conn.close()


def emergency_close_paper_position(position_id: int, yes_price: float,
                                   no_price: float) -> float:
    """Emergency close: sell both sides at current prices. Returns final P&L."""
    conn = get_connection()
    row = conn.execute("SELECT * FROM paper_positions WHERE id = ?",
                       (position_id,)).fetchone()
    if not row:
        conn.close()
        return 0.0
    pos = dict(row)

    yes_pnl = 0.0
    no_pnl = 0.0

    if not pos["yes_sold"]:
        yes_pnl = (yes_price - pos["yes_entry_price"]) * pos["yes_shares"]
    else:
        yes_pnl = pos["yes_pnl"] or 0.0

    if not pos["no_sold"]:
        no_pnl = (no_price - pos["no_entry_price"]) * pos["no_shares"]
    else:
        no_pnl = pos["no_pnl"] or 0.0

    realized = pos.get("realized_pnl") or 0
    final_pnl = yes_pnl + no_pnl + realized
    total_cost = pos["total_cost"] or 20.0

    conn.execute("""
        UPDATE paper_positions SET
            is_closed = 1,
            resolution_time = CURRENT_TIMESTAMP,
            yes_sold = 1, yes_sell_price = COALESCE(yes_sell_price, ?),
            yes_pnl = COALESCE(yes_pnl, ?),
            no_sold = 1, no_sell_price = COALESCE(no_sell_price, ?),
            no_pnl = COALESCE(no_pnl, ?),
            final_pnl = ?,
            final_pnl_percent = ?,
            exit_reason = 'EMERGENCY',
            last_updated = CURRENT_TIMESTAMP
        WHERE id = ?
    """, (yes_price, yes_pnl, no_price, no_pnl,
          final_pnl, final_pnl / total_cost if total_cost else 0,
          position_id))
    conn.commit()
    conn.close()
    return final_pnl


def get_paper_trade_stats(session_id: int = None) -> Dict:
    """Get aggregate stats from paper positions, optionally filtered by session."""
    conn = get_connection()
    where = ""
    params = []
    if session_id is not None:
        where = " WHERE session_id = ?"
        params.append(session_id)
    row = conn.execute(f"""
        SELECT
            COUNT(*) as total_trades,
            SUM(CASE WHEN is_closed = 1 THEN 1 ELSE 0 END) as closed_trades,
            SUM(CASE WHEN is_closed = 0 THEN 1 ELSE 0 END) as open_trades,
            SUM(CASE WHEN is_closed = 1 AND final_pnl > 0 THEN 1 ELSE 0 END) as wins,
            SUM(CASE WHEN is_closed = 1 AND final_pnl <= 0 THEN 1 ELSE 0 END) as losses,
            SUM(CASE WHEN is_closed = 1 THEN final_pnl ELSE 0 END) as total_pnl,
            AVG(CASE WHEN is_closed = 1 AND final_pnl > 0 THEN final_pnl END) as avg_win,
            AVG(CASE WHEN is_closed = 1 AND final_pnl <= 0 THEN final_pnl END) as avg_loss,
            MAX(CASE WHEN is_closed = 1 THEN final_pnl END) as best_trade,
            MIN(CASE WHEN is_closed = 1 THEN final_pnl END) as worst_trade,
            SUM(CASE WHEN premium_captured = 1 THEN 1 ELSE 0 END) as premium_captures,
            SUM(total_cost) as total_invested,
            SUM(CASE WHEN strategy = 'CONVICTION' THEN 1 ELSE 0 END) as conviction_trades,
            SUM(CASE WHEN strategy = 'CONVICTION' AND is_closed = 1 AND final_pnl > 0 THEN 1 ELSE 0 END) as conviction_wins,
            SUM(CASE WHEN strategy = 'CONVICTION' AND is_closed = 1 THEN final_pnl ELSE 0 END) as conviction_pnl,
            SUM(CASE WHEN realized_pnl > 0 THEN 1 ELSE 0 END) as ladder_trades,
            SUM(COALESCE(realized_pnl, 0)) as total_ladder_pnl,
            SUM(COALESCE(estimated_fees, 0)) as total_fees,
            SUM(CASE WHEN COALESCE(conviction_buys, 1) > 1 AND COALESCE(recovery_ladder, 0) = 0 THEN 1 ELSE 0 END) as hedge_trades,
            SUM(CASE WHEN COALESCE(conviction_buys, 1) > 1 AND COALESCE(recovery_ladder, 0) = 0 AND is_closed = 1 AND final_pnl > 0 THEN 1 ELSE 0 END) as hedge_wins,
            SUM(CASE WHEN COALESCE(conviction_buys, 1) > 1 AND COALESCE(recovery_ladder, 0) = 0 AND is_closed = 1 THEN final_pnl ELSE 0 END) as hedge_pnl,
            AVG(CASE WHEN COALESCE(conviction_buys, 1) > 1 AND COALESCE(recovery_ladder, 0) = 0 THEN conviction_buys END) as avg_hedge_buys,
            SUM(CASE WHEN recovery_ladder = 1 THEN 1 ELSE 0 END) as recovery_trades,
            SUM(CASE WHEN recovery_ladder = 1 AND is_closed = 1 AND final_pnl > 0 THEN 1 ELSE 0 END) as recovery_wins,
            SUM(CASE WHEN recovery_ladder = 1 AND is_closed = 1 THEN final_pnl ELSE 0 END) as recovery_pnl
        FROM paper_positions{where}
    """, params).fetchone()
    conn.close()
    result = dict(row)
    closed = result.get("closed_trades") or 0
    result["win_rate"] = (result.get("wins") or 0) / closed if closed > 0 else 0
    total_invested = result.get("total_invested") or 0
    result["roi"] = (result.get("total_pnl") or 0) / total_invested if total_invested > 0 else 0
    result["premium_capture_rate"] = (result.get("premium_captures") or 0) / closed if closed > 0 else 0
    return result


# --- Polymarket fee calculation ---

def polymarket_fee_rate(price: float) -> float:
    """Polymarket effective fee rate at a given price/probability.
    Formula: 0.25 * (price * (1 - price))^2
    Peak 1.56% at 50%, drops to 0.20% at 90%, ~0 at extremes.
    Only applies to 15-minute crypto markets.
    """
    p = max(0.0, min(1.0, price))
    return 0.25 * (p * (1 - p)) ** 2


def polymarket_fee(dollar_amount: float, price: float) -> float:
    """Calculate Polymarket fee on a trade of dollar_amount at given price."""
    return dollar_amount * polymarket_fee_rate(price)


def add_position_fees(position_id: int, fee: float) -> None:
    """Accumulate fees on a paper position."""
    conn = get_connection()
    conn.execute("""
        UPDATE paper_positions SET
            estimated_fees = COALESCE(estimated_fees, 0) + ?,
            last_updated = CURRENT_TIMESTAMP
        WHERE id = ?
    """, (fee, position_id))
    conn.commit()
    conn.close()


def set_paper_position_order_id(position_id: int, order_id: str) -> None:
    """Set the CLOB order_id on a paper position (live trading)."""
    conn = get_connection()
    conn.execute("""
        UPDATE paper_positions SET
            order_id = ?,
            last_updated = CURRENT_TIMESTAMP
        WHERE id = ?
    """, (order_id, position_id))
    conn.commit()
    conn.close()


def log_price_snapshot(market_id: str, crypto: str, yes_price: float,
                       no_price: float, time_remaining: float) -> None:
    """Log a price snapshot for market movement analysis."""
    conn = get_connection()
    conn.execute("""
        INSERT INTO price_snapshots (market_id, crypto, yes_price, no_price, time_remaining)
        VALUES (?, ?, ?, ?, ?)
    """, (market_id, crypto, yes_price, no_price, time_remaining))
    conn.commit()
    conn.close()


def reset_paper_positions() -> int:
    """Start a new session (preserves all data). Returns the new session id."""
    return start_new_session(notes="Reset from dashboard")


# --- Initialize on import ---
if __name__ == "__main__":
    init_db()
    print("Database ready. Tables created successfully.")
