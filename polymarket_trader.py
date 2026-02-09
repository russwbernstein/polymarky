# polymarket_trader.py
"""
Main integration script
Runs wave scanner, insider tracker, and position manager together
"""

from polymarket_wave_scanner import PolymarketWaveScanner
from insider_wallet_tracker import InsiderWalletTracker
from position_manager import PositionManager, Strategy
from datetime import datetime
import time

class PolymarketTrader:
    """
    Integrated trading system
    Combines wave detection, insider tracking, and position management
    """
    
    def __init__(self):
        self.scanner = PolymarketWaveScanner()
        self.insider_tracker = InsiderWalletTracker()
        self.position_manager = PositionManager()
        
        # Configuration
        self.auto_trade = False  # Set to True for automated trading
        self.max_position_size = 100.0  # Max $ per position
        self.max_open_positions = 10
    
    def setup_tracking(self):
        """Initialize wallet tracking"""
        # Add known insider wallets
        self.insider_tracker.add_wallet(
            address="ricosuave666_address",
            nickname="ricosuave666",
            category="Geopolitics"
        )
        # Add more as discovered
    
    def process_wave_opportunity(self, opportunity: dict):
        """
        Decide whether to act on wave opportunity
        """
        if len(self.position_manager.positions) >= self.max_open_positions:
            print("⚠️  Max positions reached, skipping opportunity")
            return
        
        market = opportunity['market']
        signal = opportunity['signal']
        
        # Determine strategy
        if opportunity['type'] == 'SPIKE':
            strategy = Strategy.SPIKE_FADE
            # Sell at spike price (would need to open short position)
            # For simplicity, we skip SELL signals in this version
            return
        
        elif opportunity['type'] == 'DIP':
            strategy = Strategy.DIP_BUY
            entry_price = opportunity['current_price']
            
        else:  # Mean reversion
            strategy = Strategy.MEAN_REVERSION
            entry_price = opportunity['current_price']
        
        # Size the position
        size = min(self.max_position_size, 
                   float(market.get('liquidity', 0)) * 0.01)  # 1% of liquidity
        
        if self.auto_trade:
            # Execute trade via API
            # position = self.execute_trade(market, entry_price, size)
            pass
        else:
            # Manual mode - just log opportunity
            print(f"\n💡 TRADE OPPORTUNITY (MANUAL MODE):")
            print(f"   Market: {market['question']}")
            print(f"   Strategy: {strategy.value}")
            print(f"   Entry Price: {entry_price:.2f}¢")
            print(f"   Suggested Size: ${size:.2f}")
            print()
    
    def process_insider_alert(self, alert: dict):
        """
        Decide whether to copy insider position
        """
        if len(self.position_manager.positions) >= self.max_open_positions:
            print("⚠️  Max positions reached, skipping insider copy")
            return
        
        insider_score = alert['insider_score']
        position = alert['position']
        wallet = alert['wallet']
        
        # Only copy if high insider score
        if insider_score < 70:
            print(f"ℹ️  Insider score too low ({insider_score}), not copying")
            return
        
        # Size conservatively (10% of insider size)
        size = min(
            self.max_position_size,
            float(position.get('size', 0)) * 0.10
        )
        
        if self.auto_trade:
            # Execute copy trade
            pass
        else:
            print(f"\n🚨 INSIDER COPY OPPORTUNITY (MANUAL MODE):")
            print(f"   Wallet: {wallet['nickname']}")
            print(f"   Insider Score: {insider_score}/100")
            print(f"   Market: {position.get('market_question', 'Unknown')}")
            print(f"   Entry Price: {float(position.get('entry_price', 0)):.2f}¢")
            print(f"   Suggested Size: ${size:.2f}")
            print()
    
    def run(self):
        """Main execution loop"""
        print("="*70)
        print("🌊 POLYMARKET WAVE TRADER")
        print("="*70)
        print(f"Mode: {'AUTO' if self.auto_trade else 'MANUAL'}")
        print(f"Max Position Size: ${self.max_position_size}")
        print(f"Max Open Positions: {self.max_open_positions}")
        print("="*70)
        print()
        
        # Setup
        self.setup_tracking()
        
        iteration = 0
        
        while True:
            try:
                iteration += 1
                print(f"\n[{datetime.now().strftime('%H:%M:%S')}] Scan #{iteration}")
                
                # 1. Scan for wave opportunities
                wave_opportunities = self.scanner.scan_all_markets()
                for opp in wave_opportunities:
                    self.process_wave_opportunity(opp)
                
                # 2. Check insider wallets
                insider_alerts = self.insider_tracker.monitor_wallets()
                for alert in insider_alerts:
                    self.process_insider_alert(alert)
                
                # 3. Update positions and check exits
                # Would fetch current prices here
                market_prices = {}  # {market_id: price}
                self.position_manager.update_all_positions(market_prices)
                
                closed_positions = self.position_manager.check_exits()
                
                # 4. Print dashboard periodically
                if iteration % 10 == 0:
                    self.position_manager.print_dashboard()
                
                # Wait before next iteration
                time.sleep(60)  # Scan every minute
                
            except KeyboardInterrupt:
                print("\n\n👋 Trader stopped by user")
                self.position_manager.print_dashboard()
                break
            except Exception as e:
                print(f"❌ Error in main loop: {e}")
                time.sleep(60)


def main():
    trader = PolymarketTrader()
    trader.run()


if __name__ == "__main__":
    main()