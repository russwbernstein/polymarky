# orchestrator.py
"""
Polymarket Trading System Orchestrator
Runs all scanners concurrently in a single process.
- Wave scanner (continuous, every SCAN_INTERVAL seconds)
- Insider wallet tracker (every INSIDER_CHECK_INTERVAL seconds)
- Leaderboard sync (on startup and daily)
Graceful shutdown on Ctrl+C stops all threads cleanly.
"""

import os
import queue
import signal
import threading
import time
from datetime import datetime
from dotenv import load_dotenv

from database import init_db
from notifications import send_info, send_error_alert

load_dotenv()

# Leaderboard sync configuration
LEADERBOARD_SYNC_HOUR = int(os.getenv("LEADERBOARD_SYNC_HOUR", "6"))  # 6 AM daily

# Intelligence pipeline configuration
INTELLIGENCE_ENABLED = os.getenv("INTELLIGENCE_ENABLED", "true").lower() in ("true", "1", "yes")

# Paper trader configuration
PAPER_TRADER_ENABLED = os.getenv("PAPER_TRADER_ENABLED", "true").lower() in ("true", "1", "yes")


class Orchestrator:
    """Manages all scanner threads."""

    def __init__(self):
        self._shutdown = threading.Event()
        self._threads: list = []
        self._intelligence_queue = queue.Queue(maxsize=50)

    def _handle_shutdown(self, signum, frame):
        sig = "SIGINT" if signum == signal.SIGINT else "SIGTERM"
        print(f"\n[ORCHESTRATOR] Received {sig}. Stopping all scanners...")
        self._shutdown.set()

    def _run_wave_scanner(self):
        """Run the wave scanner in this thread."""
        from polymarket_wave_scanner import PolymarketWaveScanner
        scanner = PolymarketWaveScanner()
        # Share the shutdown event so it stops when orchestrator stops
        scanner._shutdown = self._shutdown
        # Share the intelligence queue for high-potential opportunities
        if INTELLIGENCE_ENABLED:
            scanner.intelligence_queue = self._intelligence_queue
        print("[ORCHESTRATOR] Wave scanner thread started.")
        scanner.run()
        print("[ORCHESTRATOR] Wave scanner thread exited.")

    def _run_insider_tracker(self):
        """Run the insider wallet tracker in this thread."""
        from insider_wallet_tracker import InsiderWalletTracker, CHECK_INTERVAL
        tracker = InsiderWalletTracker()

        # Baseline check (runs in this thread, doesn't block others)
        tracker.run_check()
        print("[ORCHESTRATOR] Insider tracker baseline complete.")

        while not self._shutdown.is_set():
            try:
                found = tracker.run_check()
                if found:
                    ts = datetime.now().strftime('%H:%M:%S')
                    print(f"[INSIDER {ts}] {found} new position(s) detected!")
            except Exception as e:
                print(f"[INSIDER ERROR] {e}")
                try:
                    import traceback
                    send_error_alert(str(e), context="insider_tracker",
                                     stack_trace=traceback.format_exc())
                except Exception:
                    pass

            self._shutdown.wait(timeout=CHECK_INTERVAL)

        print("[ORCHESTRATOR] Insider tracker thread exited.")

    def _run_leaderboard_sync(self):
        """Run daily leaderboard sync (includes startup sync)."""
        from leaderboard_sync import sync_all_leaderboards

        # Run startup sync immediately in this thread
        print("[ORCHESTRATOR] Running startup leaderboard sync...")
        try:
            results = sync_all_leaderboards(notify=True)
            print(f"[ORCHESTRATOR] Leaderboard sync: {results['total_new']} new wallets added")
        except Exception as e:
            print(f"[ORCHESTRATOR] Leaderboard sync failed: {e}")

        last_sync_day = datetime.now().date()

        while not self._shutdown.is_set():
            now = datetime.now()

            # Sync if it's the right hour and we haven't synced today
            if now.hour == LEADERBOARD_SYNC_HOUR and now.date() != last_sync_day:
                try:
                    print(f"[LEADERBOARD {now.strftime('%H:%M:%S')}] Running daily sync...")
                    results = sync_all_leaderboards(notify=True)
                    last_sync_day = now.date()
                    print(f"[LEADERBOARD] Sync complete: {results['total_new']} new, "
                          f"{results['total_updated']} updated")
                except Exception as e:
                    print(f"[LEADERBOARD ERROR] {e}")
                    try:
                        import traceback
                        send_error_alert(str(e), context="leaderboard_sync",
                                         stack_trace=traceback.format_exc())
                    except Exception:
                        pass

            # Check every 10 minutes
            self._shutdown.wait(timeout=600)

        print("[ORCHESTRATOR] Leaderboard sync thread exited.")

    def _run_insider_position_sync(self):
        """Run periodic insider position sync (startup + every 4 hours)."""
        from insider_wallet_tracker import sync_all_insider_positions

        # Run startup sync immediately in this thread
        print("[ORCHESTRATOR] Running startup insider position sync...")
        try:
            results = sync_all_insider_positions(notify=False)
            print(f"[ORCHESTRATOR] Insider positions: {results['total_positions']} "
                  f"across {results['unique_markets']} markets")
        except Exception as e:
            print(f"[ORCHESTRATOR] Insider position sync failed: {e}")

        last_sync_hour = datetime.now().hour

        while not self._shutdown.is_set():
            now = datetime.now()

            # Sync every 4 hours (at hours 0, 4, 8, 12, 16, 20)
            if now.hour % 4 == 0 and now.hour != last_sync_hour:
                try:
                    print(f"[POSITIONS {now.strftime('%H:%M:%S')}] Syncing insider positions...")
                    results = sync_all_insider_positions(notify=False)
                    last_sync_hour = now.hour
                    print(f"[POSITIONS] Sync complete: {results['total_positions']} positions")
                except Exception as e:
                    print(f"[POSITIONS ERROR] {e}")
                    try:
                        import traceback
                        send_error_alert(str(e), context="insider_position_sync",
                                         stack_trace=traceback.format_exc())
                    except Exception:
                        pass

            # Check every 30 minutes
            self._shutdown.wait(timeout=1800)

        print("[ORCHESTRATOR] Insider position sync thread exited.")

    def _run_intelligence_pipeline(self):
        """Run the Claude intelligence pipeline in this thread."""
        from intelligence import IntelligencePipeline
        pipeline = IntelligencePipeline(self._intelligence_queue, self._shutdown)
        print("[ORCHESTRATOR] Intelligence pipeline thread started.")
        pipeline.run()
        print("[ORCHESTRATOR] Intelligence pipeline thread exited.")

    def _run_my_position_sync(self):
        """Run the user's own position sync in this thread."""
        from my_position_sync import MyPositionSync
        sync = MyPositionSync(self._shutdown)
        sync.run()

    def _run_paper_trader(self):
        """Run the 15-minute crypto paper trader in this thread."""
        from paper_trader_worker import PaperTrader
        trader = PaperTrader(shutdown_event=self._shutdown)
        print("[ORCHESTRATOR] Paper trader thread started.")
        trader.run()
        print("[ORCHESTRATOR] Paper trader thread exited.")

    def run(self):
        """Start all scanner threads and wait for shutdown."""
        # Initialize shared database and seed wallets BEFORE launching threads
        # so all threads have wallet data available immediately
        init_db()
        from insider_wallet_tracker import seed_wallets
        seed_wallets()

        # Register signal handlers
        signal.signal(signal.SIGINT, self._handle_shutdown)
        signal.signal(signal.SIGTERM, self._handle_shutdown)

        threads_list = "wave_scanner, insider_tracker, leaderboard_sync, position_sync, my_positions"
        if INTELLIGENCE_ENABLED:
            threads_list += ", intelligence"
        if PAPER_TRADER_ENABLED:
            threads_list += ", paper_trader"

        print("=" * 70)
        print("POLYMARKET TRADING SYSTEM ORCHESTRATOR")
        print("=" * 70)
        print(f"  Started: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
        print(f"  Threads: {threads_list}")
        print(f"  Daily leaderboard sync at: {LEADERBOARD_SYNC_HOUR}:00")
        print(f"  Position sync every 4 hours")
        print(f"  My position sync: every 60s")
        print(f"  Intelligence pipeline: {'ENABLED' if INTELLIGENCE_ENABLED else 'DISABLED'}")
        print(f"  Paper trader: {'ENABLED' if PAPER_TRADER_ENABLED else 'DISABLED'}")
        print(f"  Ctrl+C to stop all scanners")
        print("=" * 70)
        print()

        send_info("System Online",
                  "Orchestrator started. All threads launching in parallel.")

        # Start all threads immediately - each handles its own startup sync
        thread_defs = [
            ("wave_scanner", self._run_wave_scanner),
            ("insider_tracker", self._run_insider_tracker),
            ("leaderboard_sync", self._run_leaderboard_sync),
            ("position_sync", self._run_insider_position_sync),
            ("my_positions", self._run_my_position_sync),
        ]

        if INTELLIGENCE_ENABLED:
            thread_defs.append(("intelligence", self._run_intelligence_pipeline))

        if PAPER_TRADER_ENABLED:
            thread_defs.append(("paper_trader", self._run_paper_trader))

        self._threads = []
        for name, target in thread_defs:
            t = threading.Thread(target=target, name=name, daemon=True)
            self._threads.append(t)
            t.start()

        # Wait for shutdown signal
        try:
            while not self._shutdown.is_set():
                self._shutdown.wait(timeout=1)
        except KeyboardInterrupt:
            self._shutdown.set()

        # Wait for threads to finish (with timeout)
        print("\n[ORCHESTRATOR] Waiting for threads to finish...")
        for t in self._threads:
            t.join(timeout=10)

        print("[ORCHESTRATOR] All scanners stopped.")
        send_info("System Offline", "Orchestrator shut down cleanly.")


def main():
    orchestrator = Orchestrator()
    orchestrator.run()


if __name__ == "__main__":
    main()
