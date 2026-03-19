"""
Position Management System for HFT Trading Bot
Provides proper position tracking, P&L calculation, and risk management
"""

import time
import logging
from typing import Dict, Optional, Tuple
from dataclasses import dataclass, field
from enum import Enum


class PositionSide(Enum):
    LONG = "long"
    SHORT = "short"
    FLAT = "flat"


@dataclass
class Position:
    """Represents a trading position with proper tracking"""
    symbol: str
    side: PositionSide = PositionSide.FLAT
    quantity: float = 0.0
    avg_entry_price: float = 0.0
    total_cost: float = 0.0
    realized_pnl: float = 0.0
    unrealized_pnl: float = 0.0
    entry_time: Optional[float] = None
    last_update: float = field(default_factory=time.time)
    
    def update_unrealized_pnl(self, current_price: float) -> float:
        """Update unrealized P&L based on current market price"""
        if self.quantity == 0:
            self.unrealized_pnl = 0.0
        elif self.side == PositionSide.LONG:
            self.unrealized_pnl = self.quantity * (current_price - self.avg_entry_price)
        elif self.side == PositionSide.SHORT:
            self.unrealized_pnl = self.quantity * (self.avg_entry_price - current_price)
        
        self.last_update = time.time()
        return self.unrealized_pnl
    
    def get_total_pnl(self, current_price: float) -> float:
        """Get total P&L (realized + unrealized)"""
        self.update_unrealized_pnl(current_price)
        return self.realized_pnl + self.unrealized_pnl
    
    def get_position_value(self, current_price: float) -> float:
        """Get current position value"""
        return abs(self.quantity) * current_price


class PositionManager:
    """Manages trading positions with proper tracking and risk controls"""
    
    def __init__(self, initial_capital: float = 10000.0):
        self.positions: Dict[str, Position] = {}
        self.initial_capital = initial_capital
        self.available_capital = initial_capital
        self.total_realized_pnl = 0.0
        self.max_position_size_pct = 0.1  # 10% of capital per position
        self.max_total_exposure_pct = 0.5  # 50% total exposure
        
    def get_position(self, symbol: str) -> Position:
        """Get position for a symbol, create if doesn't exist"""
        if symbol not in self.positions:
            self.positions[symbol] = Position(symbol=symbol)
        return self.positions[symbol]
    
    def add_trade(self, symbol: str, side: str, quantity: float, price: float, 
                  fee: float = 0.0) -> Tuple[bool, str]:
        """
        Add a trade to the position
        Returns (success, message)
        """
        try:
            position = self.get_position(symbol)
            trade_value = quantity * price
            
            # Check if we have enough capital
            if side == 'buy' and trade_value > self.available_capital:
                return False, f"Insufficient capital. Need {trade_value}, have {self.available_capital}"
            
            # Update position based on trade side
            if side == 'buy':
                if position.side == PositionSide.SHORT:
                    # Covering short position
                    if quantity >= position.quantity:
                        # Fully cover and potentially go long
                        cover_quantity = position.quantity
                        remaining_quantity = quantity - cover_quantity

                        # Calculate realized P&L from covering short
                        realized_pnl = cover_quantity * (position.avg_entry_price - price) - fee
                        position.realized_pnl += realized_pnl
                        self.total_realized_pnl += realized_pnl
                        # Return capital from covering: cost to cover + P&L
                        self.available_capital -= cover_quantity * price  # Pay to buy back
                        self.available_capital += realized_pnl + fee  # Net P&L (fee already subtracted)

                        if remaining_quantity > 0:
                            # Go long with remaining quantity
                            position.side = PositionSide.LONG
                            position.quantity = remaining_quantity
                            position.avg_entry_price = price
                            position.total_cost = remaining_quantity * price
                            position.entry_time = time.time()
                            self.available_capital -= remaining_quantity * price
                        else:
                            # Flat position
                            position.side = PositionSide.FLAT
                            position.quantity = 0.0
                            position.avg_entry_price = 0.0
                            position.total_cost = 0.0
                    else:
                        # Partially cover short
                        position.quantity -= quantity
                        realized_pnl = quantity * (position.avg_entry_price - price) - fee
                        position.realized_pnl += realized_pnl
                        self.total_realized_pnl += realized_pnl
                        # Return capital from partial cover
                        self.available_capital -= quantity * price  # Pay to buy back
                        self.available_capital += realized_pnl + fee  # Net P&L
                
                else:
                    # Adding to long or opening long
                    if position.quantity == 0:
                        # Opening new long position
                        position.side = PositionSide.LONG
                        position.quantity = quantity
                        position.avg_entry_price = price
                        position.total_cost = trade_value
                        position.entry_time = time.time()
                        self.available_capital -= trade_value + fee
                    else:
                        # Adding to existing long position
                        new_total_cost = position.total_cost + trade_value
                        new_quantity = position.quantity + quantity
                        position.avg_entry_price = new_total_cost / new_quantity
                        position.quantity = new_quantity
                        position.total_cost = new_total_cost
                        self.available_capital -= trade_value + fee
            
            elif side == 'sell':
                if position.side == PositionSide.LONG:
                    # Selling long position
                    if quantity >= position.quantity:
                        # Fully close and potentially go short
                        close_quantity = position.quantity
                        remaining_quantity = quantity - close_quantity
                        
                        # Calculate realized P&L from closing long
                        realized_pnl = close_quantity * (price - position.avg_entry_price) - fee
                        position.realized_pnl += realized_pnl
                        self.total_realized_pnl += realized_pnl
                        self.available_capital += position.total_cost + realized_pnl
                        
                        if remaining_quantity > 0:
                            # Go short with remaining quantity
                            position.side = PositionSide.SHORT
                            position.quantity = remaining_quantity
                            position.avg_entry_price = price
                            position.total_cost = remaining_quantity * price
                            position.entry_time = time.time()
                        else:
                            # Flat position
                            position.side = PositionSide.FLAT
                            position.quantity = 0.0
                            position.avg_entry_price = 0.0
                            position.total_cost = 0.0
                    else:
                        # Partially close long
                        realized_pnl = quantity * (price - position.avg_entry_price) - fee
                        position.realized_pnl += realized_pnl
                        self.total_realized_pnl += realized_pnl
                        self.available_capital += quantity * position.avg_entry_price + realized_pnl
                        
                        position.quantity -= quantity
                        position.total_cost = position.quantity * position.avg_entry_price
                
                else:
                    # Adding to short or opening short
                    if position.quantity == 0:
                        # Opening new short position
                        position.side = PositionSide.SHORT
                        position.quantity = quantity
                        position.avg_entry_price = price
                        position.total_cost = trade_value
                        position.entry_time = time.time()
                        self.available_capital += trade_value - fee  # We receive cash from short sale
                    else:
                        # Adding to existing short position
                        new_total_cost = position.total_cost + trade_value
                        new_quantity = position.quantity + quantity
                        position.avg_entry_price = new_total_cost / new_quantity
                        position.quantity = new_quantity
                        position.total_cost = new_total_cost
                        self.available_capital += trade_value - fee
            
            logging.info(f"Trade executed: {side} {quantity} {symbol} @ {price}")
            logging.info(f"Position: {position.side.value} {position.quantity} @ {position.avg_entry_price}")
            
            return True, f"Trade executed successfully"
            
        except Exception as e:
            logging.error(f"Error adding trade: {e}")
            return False, f"Error: {e}"
    
    def get_portfolio_value(self, prices: Dict[str, float]) -> float:
        """
        Calculate total portfolio value.
        
        Portfolio Value = Available Capital + Current Market Value of Positions
        
        For LONG positions: market value = quantity * current_price
        For SHORT positions: market value = margin held + unrealized P&L
        """
        total_value = self.available_capital
        
        for symbol, position in self.positions.items():
            if position.quantity > 0 and symbol in prices:
                current_price = prices[symbol]
                if position.side == PositionSide.LONG:
                    # Long position: current market value
                    total_value += position.get_position_value(current_price)
                elif position.side == PositionSide.SHORT:
                    # Short position: we already received cash, add back unrealized P&L
                    # (negative if price went up, positive if price went down)
                    position.update_unrealized_pnl(current_price)
                    total_value += position.unrealized_pnl
        
        return total_value
    
    def get_total_exposure(self, prices: Dict[str, float]) -> float:
        """Calculate total position exposure"""
        total_exposure = 0.0
        
        for symbol, position in self.positions.items():
            if position.quantity > 0 and symbol in prices:
                total_exposure += position.get_position_value(prices[symbol])
        
        return total_exposure
    
    def check_position_limits(self, symbol: str, quantity: float, price: float) -> Tuple[bool, str]:
        """Check if new position would violate risk limits"""
        trade_value = quantity * price
        
        # Check individual position size limit
        portfolio_value = self.get_portfolio_value({symbol: price})
        max_position_value = portfolio_value * self.max_position_size_pct
        
        if trade_value > max_position_value:
            return False, f"Position size too large. Max: {max_position_value}, Requested: {trade_value}"
        
        # Check total exposure limit
        current_exposure = self.get_total_exposure({symbol: price})
        max_total_exposure = portfolio_value * self.max_total_exposure_pct
        
        if current_exposure + trade_value > max_total_exposure:
            return False, f"Total exposure too high. Max: {max_total_exposure}, Would be: {current_exposure + trade_value}"
        
        return True, "Position within limits"
    
    def get_position_summary(self, prices: Dict[str, float] = None) -> Dict:
        """Get summary of all positions"""
        if prices is None:
            prices = {}
        
        summary = {
            'available_capital': self.available_capital,
            'total_realized_pnl': self.total_realized_pnl,
            'portfolio_value': self.get_portfolio_value(prices),
            'total_exposure': self.get_total_exposure(prices),
            'positions': {}
        }
        
        for symbol, position in self.positions.items():
            if position.quantity > 0:
                current_price = prices.get(symbol, position.avg_entry_price)
                position.update_unrealized_pnl(current_price)
                
                summary['positions'][symbol] = {
                    'side': position.side.value,
                    'quantity': position.quantity,
                    'avg_entry_price': position.avg_entry_price,
                    'current_price': current_price,
                    'unrealized_pnl': position.unrealized_pnl,
                    'realized_pnl': position.realized_pnl,
                    'total_pnl': position.get_total_pnl(current_price),
                    'position_value': position.get_position_value(current_price)
                }
        
        return summary