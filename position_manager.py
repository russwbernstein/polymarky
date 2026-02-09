# position_manager.py
"""
Manages open Polymarket positions
Handles exits based on profit targets, stop losses, and strategy rules
"""

from datetime import datetime
from typing import List, Dict, Optional
from enum import Enum

class ExitReason(Enum):
    PROFIT_TARGET = "profit_target"
    STOP_LOSS = "stop_loss"
    INSIDER_EXIT = "insider_exit"
    MEAN_REVERSION = "mean_reversion"
    TIME_DECAY = "time_decay"
    MANUAL = "manual"

class Strategy(Enum):
    SPIKE_FADE = "spike_fade"
    DIP_BUY = "dip_buy"
    INSIDER_COPY = "insider_copy"
    MEAN_REVERSION = "mean_reversion"
    TIME_DECAY_SCALP = "time_decay_scalp"

class Position:
    """Represents an open Polymarket position"""
    
    def __init__(self, market_id: str, market_question: str, side: str,
                 entry_price: float, size: float, strategy: Strategy):
        self.market_id = market_id
        self.market_question = market_question
        self.side = side  # 'YES' or 'NO'
        self.entry_price = entry_price
        self.size = size
        self.strategy = strategy
        self.entry_time = datetime.now()
        
        # Performance tracking
        self.current_price = entry_price
        self.current_value = size * entry_price
        self.pnl = 0.0
        self.pnl_pct = 0.0
        
        # Exit parameters (set based on strategy)
        self.profit_target_pct = 0.20  # 20% profit target
        self.stop_loss_pct = 0.10  # 10% stop loss
        self.insider_wallet = None  # If following insider
        
        # Status
        self.is_open = True
        self.exit_price = None
        self.exit_time = None
        self.exit_reason = None
    
    def update_price(self, current_price: float):
        """Update position with current market price"""
        self.current_price = current_price
        self.current_value = self.size * current_price
        self.pnl = self.current_value - (self.size * self.entry_price)
        self.pnl_pct = (current_price - self.entry_price) / self.entry_price
    
    def should_exit(self) -> Optional[ExitReason]:
        """
        Check if position should be exited based on strategy rules
        """
        # Profit target hit
        if self.pnl_pct >= self.profit_target_pct:
            return ExitReason.PROFIT_TARGET
        
        # Stop loss hit
        if self.pnl_pct <= -self.stop_loss_pct:
            return ExitReason.STOP_LOSS
        
        # Strategy-specific exits
        if self.strategy == Strategy.SPIKE_FADE:
            # Exit when price drops back toward entry
            if self.current_price <= self.entry_price * 0.95:
                return ExitReason.MEAN_REVERSION
        
        elif self.strategy == Strategy.DIP_BUY:
            # Exit when price recovers
            if self.pnl_pct >= 0.10:  # 10% profit on dip buy
                return ExitReason.MEAN_REVERSION
        
        elif self.strategy == Strategy.INSIDER_COPY:
            # Exit if insider exited (checked by PositionManager)
            # This is handled externally
            pass
        
        elif self.strategy == Strategy.TIME_DECAY_SCALP:
            # Exit when premium fades
            holding_hours = (datetime.now() - self.entry_time).seconds / 3600
            if holding_hours > 24 and self.pnl_pct > 0:
                return ExitReason.TIME_DECAY
        
        return None
    
    def exit(self, exit_price: float, reason: ExitReason):
        """Close the position"""
        self.is_open = False
        self.exit_price = exit_price
        self.exit_time = datetime.now()
        self.exit_reason = reason
        self.update_price(exit_price)


class PositionManager:
    """
    Manages all open positions
    Monitors exits and executes trades
    """
    
    def __init__(self):
        self.positions: List[Position] = []
        self.closed_positions: List[Position] = []
    
    def open_position(self, market_id: str, market_question: str, side: str,
                      entry_price: float, size: float, strategy: Strategy,
                      insider_wallet: str = None) -> Position:
        """
        Open a new position
        """
        position = Position(
            market_id=market_id,
            market_question=market_question,
            side=side,
            entry_price=entry_price,
            size=size,
            strategy=strategy
        )
        
        # Set strategy-specific parameters
        if strategy == Strategy.SPIKE_FADE:
            position.profit_target_pct = 0.15  # 15% for spike fades
            position.stop_loss_pct = 0.08
        
        elif strategy == Strategy.DIP_BUY:
            position.profit_target_pct = 0.20  # 20% for dip buys
            position.stop_loss_pct = 0.10
        
        elif strategy == Strategy.INSIDER_COPY:
            position.profit_target_pct = 0.25  # 25% for insider copy
            position.stop_loss_pct = 0.10
            position.insider_wallet = insider_wallet
        
        elif strategy == Strategy.MEAN_REVERSION:
            position.profit_target_pct = 0.15  # 15% for mean reversion
            position.stop_loss_pct = 0.10
        
        self.positions.append(position)
        
        print(f"✅ Opened {strategy.value} position: {market_question[:50]}...")
        print(f"   Entry: {entry_price:.2f}¢ | Size: ${size:.2f}")
        
        return position
    
    def update_all_positions(self, market_prices: Dict[str, float]):
        """
        Update all positions with current prices
        market_prices: {market_id: current_price}
        """
        for position in self.positions:
            if position.market_id in market_prices:
                position.update_price(market_prices[position.market_id])
    
    def check_exits(self, insider_exits: Dict[str, bool] = None) -> List[Position]:
        """
        Check all positions for exit conditions
        insider_exits: {wallet_address: has_exited}
        """
        positions_to_close = []
        
        for position in self.positions:
            # Check standard exit conditions
            exit_reason = position.should_exit()
            
            # Check if insider exited (if applicable)
            if position.strategy == Strategy.INSIDER_COPY and position.insider_wallet:
                if insider_exits and insider_exits.get(position.insider_wallet):
                    exit_reason = ExitReason.INSIDER_EXIT
            
            if exit_reason:
                self.close_position(position, exit_reason)
                positions_to_close.append(position)
        
        return positions_to_close
    
    def close_position(self, position: Position, reason: ExitReason):
        """Close a position"""
        position.exit(position.current_price, reason)
        
        self.positions.remove(position)
        self.closed_positions.append(position)
        
        print(f"\n{'='*70}")
        print(f"🔴 CLOSED POSITION - {reason.value.upper()}")
        print(f"{'='*70}")
        print(f"Market: {position.market_question[:50]}...")
        print(f"Strategy: {position.strategy.value}")
        print(f"Entry: {position.entry_price:.2f}¢ → Exit: {position.exit_price:.2f}¢")
        print(f"P&L: ${position.pnl:.2f} ({position.pnl_pct*100:.1f}%)")
        print(f"Hold Time: {(position.exit_time - position.entry_time).seconds / 3600:.1f} hours")
        print(f"{'='*70}\n")
    
    def get_total_pnl(self) -> float:
        """Get total P&L across all positions"""
        open_pnl = sum(p.pnl for p in self.positions)
        closed_pnl = sum(p.pnl for p in self.closed_positions)
        return open_pnl + closed_pnl
    
    def get_stats(self) -> Dict:
        """Get performance statistics"""
        total_positions = len(self.positions) + len(self.closed_positions)
        if total_positions == 0:
            return {}
        
        winning_positions = sum(1 for p in self.closed_positions if p.pnl > 0)
        win_rate = winning_positions / len(self.closed_positions) if self.closed_positions else 0
        
        total_pnl = self.get_total_pnl()
        avg_pnl = total_pnl / total_positions
        
        return {
            'total_positions': total_positions,
            'open_positions': len(self.positions),
            'closed_positions': len(self.closed_positions),
            'win_rate': win_rate,
            'total_pnl': total_pnl,
            'avg_pnl': avg_pnl
        }
    
    def print_dashboard(self):
        """Print current position dashboard"""
        stats = self.get_stats()
        
        print(f"\n{'='*70}")
        print("📊 POSITION DASHBOARD")
        print(f"{'='*70}")
        print(f"Open Positions: {stats.get('open_positions', 0)}")
        print(f"Closed Positions: {stats.get('closed_positions', 0)}")
        print(f"Win Rate: {stats.get('win_rate', 0)*100:.1f}%")
        print(f"Total P&L: ${stats.get('total_pnl', 0):.2f}")
        print(f"{'='*70}\n")
        
        if self.positions:
            print("📈 OPEN POSITIONS:")
            for i, pos in enumerate(self.positions, 1):
                print(f"{i}. {pos.market_question[:40]}...")
                print(f"   {pos.strategy.value} | Entry: {pos.entry_price:.2f}¢ → Current: {pos.current_price:.2f}¢")
                print(f"   P&L: ${pos.pnl:.2f} ({pos.pnl_pct*100:.1f}%)")
                print()


def main():
    """Example usage"""
    manager = PositionManager()
    
    # Open some example positions
    manager.open_position(
        market_id="example_1",
        market_question="Will Trump acquire Greenland?",
        side="YES",
        entry_price=0.25,
        size=100.0,
        strategy=Strategy.DIP_BUY
    )
    
    manager.open_position(
        market_id="example_2",
        market_question="Will Israel strike Iran by Jan 31?",
        side="YES",
        entry_price=0.35,
        size=200.0,
        strategy=Strategy.INSIDER_COPY,
        insider_wallet="ricosuave666"
    )
    
    # Simulate price updates
    manager.update_all_positions({
        "example_1": 0.30,  # +20% (hit profit target)
        "example_2": 0.40   # +14%
    })
    
    # Check for exits
    manager.check_exits()
    
    # Print dashboard
    manager.print_dashboard()


if __name__ == "__main__":
    main()