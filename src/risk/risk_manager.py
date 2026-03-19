"""
Advanced Risk Management System for HFT Trading
Provides comprehensive risk controls, stop-loss, volatility-based sizing, and circuit breakers
"""

import time
import logging
import numpy as np
from typing import Dict, Optional, Tuple
from dataclasses import dataclass, field
from collections import deque
from enum import Enum


class RiskLevel(Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


@dataclass
class RiskMetrics:
    """Risk metrics calculation and tracking"""
    portfolio_value: float = 0.0
    total_exposure: float = 0.0
    var_95: float = 0.0  # Value at Risk 95%
    max_drawdown: float = 0.0
    current_drawdown: float = 0.0
    sharpe_ratio: float = 0.0
    volatility: float = 0.0
    last_update: float = field(default_factory=time.time)


class AdvancedRiskManager:
    """Advanced risk management system for HFT trading"""
    
    def __init__(self, initial_capital: float = 10000.0, volatility_interval_seconds: float = 0.1, 
                 price_history_length: int = 3000, config: Dict = None):
        """
        Initialize risk manager with configurable parameters.
        
        Args:
            initial_capital: Starting capital for risk calculations
            volatility_interval_seconds: Data sampling interval for volatility
            price_history_length: Number of price points to keep (3000 = ~5 minutes of 100ms data)
            config: Optional configuration dictionary with risk_management section
        """
        # Get risk config section (supports nested or flat config)
        risk_config = {}
        if config:
            risk_config = config.get('risk_management', config)
        
        self.initial_capital = risk_config.get('initial_capital', initial_capital)
        self.volatility_interval_seconds = risk_config.get('volatility_interval_seconds', volatility_interval_seconds)
        self.price_history_length = risk_config.get('price_history_length', price_history_length)
        
        # Risk limits - now configurable
        self.max_position_size_pct = risk_config.get('max_position_size_pct', 0.15)  # Max 15% per position
        self.max_total_exposure_pct = risk_config.get('max_total_exposure_pct', 0.6)  # Max 60% total exposure
        self.max_daily_loss_pct = risk_config.get('max_daily_loss_pct', 0.05)  # Max 5% daily loss
        self.max_drawdown_pct = risk_config.get('max_drawdown_pct', 
                                                 risk_config.get('max_drawdown_percentage', 0.10))  # Max 10% drawdown
        self.max_var_pct = risk_config.get('max_var_pct', 0.03)  # Max 3% VaR
        
        # Volatility-based sizing - now configurable
        self.target_volatility = risk_config.get('target_volatility', 0.15)  # Target 15% annual volatility
        self.min_volatility = risk_config.get('min_volatility', 0.05)  # Minimum vol for sizing
        self.max_volatility = risk_config.get('max_volatility', 0.50)  # Maximum vol threshold
        
        # Stop-loss settings - now configurable
        self.stop_loss_pct = risk_config.get('stop_loss_pct', 
                                              risk_config.get('stop_loss_percentage', 0.02))  # 2% stop loss
        self.trailing_stop_pct = risk_config.get('trailing_stop_pct', 0.015)  # 1.5% trailing stop
        self.profit_target_pct = risk_config.get('profit_target_pct',
                                                  risk_config.get('take_profit_percentage', 0.04))  # 4% profit target
        
        # Circuit breaker settings - now configurable
        self.circuit_breaker_loss_pct = risk_config.get('circuit_breaker_loss_pct', 0.08)  # 8% triggers circuit breaker
        self.circuit_breaker_duration = risk_config.get('circuit_breaker_duration', 300)  # 5 minutes cooldown
        self.max_orders_per_minute = risk_config.get('max_orders_per_minute', 20)  # Order rate limit
        
        # Tracking variables
        self.portfolio_history = deque(maxlen=1000)  # Track portfolio values
        self.returns_history = deque(maxlen=500)     # Track returns for metrics
        self.price_history = {}                      # Track price history per symbol
        self.volatility_cache = {}                   # Cache volatility calculations
        
        # Stop-loss tracking
        self.stop_losses = {}                        # Active stop-losses per symbol
        self.profit_targets = {}                     # Active profit targets
        self.high_water_marks: Dict[str, float] = {}  # Track highest price for long trailing stops
        self.low_water_marks: Dict[str, float] = {}   # Track lowest price for short trailing stops
        
        # Circuit breaker state
        self.circuit_breaker_active = False
        self.circuit_breaker_start_time = None
        self.order_timestamps = deque(maxlen=100)    # Track order timing
        
        # Risk level
        self.current_risk_level = RiskLevel.LOW
        
        # Log configuration
        logging.info(f"RiskManager initialized: max_position={self.max_position_size_pct:.0%}, "
                     f"max_exposure={self.max_total_exposure_pct:.0%}, "
                     f"stop_loss={self.stop_loss_pct:.1%}, circuit_breaker={self.circuit_breaker_loss_pct:.0%}")
        
    def add_price_data(self, symbol: str, price: float, timestamp: float = None):
        """Add price data for volatility calculation"""
        if timestamp is None:
            timestamp = time.time()
            
        if symbol not in self.price_history:
            self.price_history[symbol] = deque(maxlen=self.price_history_length)
            
        self.price_history[symbol].append((timestamp, price))
    
    def calculate_volatility(self, symbol: str, lookback_periods: int = 50) -> float:
        """Calculate historical volatility for a symbol"""
        if symbol not in self.price_history or len(self.price_history[symbol]) < 10:
            return self.target_volatility  # Default volatility
        
        # Check cache first
        cache_key = f"{symbol}_{lookback_periods}"
        current_time = time.time()
        
        if (cache_key in self.volatility_cache and 
            current_time - self.volatility_cache[cache_key]['timestamp'] < 30):
            return self.volatility_cache[cache_key]['value']
        
        # Calculate volatility from price history
        prices = [price for _, price in list(self.price_history[symbol])[-lookback_periods:]]
        
        if len(prices) < 2:
            return self.target_volatility
        
        # Calculate returns
        returns = [np.log(prices[i] / prices[i-1]) for i in range(1, len(prices))]
        
        if len(returns) < 2:
            return self.target_volatility
        
        # Annualized volatility (based on actual data interval)
        intervals_per_day = 86400 / self.volatility_interval_seconds  # 86400 seconds per day
        volatility = np.std(returns) * np.sqrt(intervals_per_day * 365)
        volatility = max(self.min_volatility, min(self.max_volatility, volatility))
        
        # Cache result
        self.volatility_cache[cache_key] = {
            'value': volatility,
            'timestamp': current_time
        }
        
        return volatility
    
    def calculate_var(self, confidence: float = 0.95) -> float:
        """Calculate Value at Risk"""
        if len(self.returns_history) < 10:
            return 0.0
        
        returns = list(self.returns_history)
        return -np.percentile(returns, (1 - confidence) * 100)
    
    def calculate_position_size(self, symbol: str, price: float, portfolio_value: float, 
                              signal_strength: float = 1.0) -> float:
        """Calculate optimal position size using volatility-based sizing"""
        try:
            # Get volatility
            volatility = self.calculate_volatility(symbol)
            
            # Base position size using volatility targeting
            vol_adjusted_size = (self.target_volatility / volatility) * signal_strength
            
            # Apply position limits
            max_position_value = portfolio_value * self.max_position_size_pct
            max_size_by_value = max_position_value / price
            
            # Apply risk level adjustments
            risk_multiplier = self.get_risk_multiplier()
            vol_adjusted_size *= risk_multiplier
            
            # Final position size
            position_size = min(vol_adjusted_size, max_size_by_value)
            
            return max(0, position_size)
            
        except Exception as e:
            logging.error(f"Error calculating position size: {e}")
            return 0.0
    
    def get_risk_multiplier(self) -> float:
        """Get risk multiplier based on current risk level"""
        multipliers = {
            RiskLevel.LOW: 1.0,
            RiskLevel.MEDIUM: 0.7,
            RiskLevel.HIGH: 0.4,
            RiskLevel.CRITICAL: 0.1
        }
        return multipliers.get(self.current_risk_level, 0.5)
    
    def update_stop_loss(self, symbol: str, side: str, entry_price: float,
                        current_price: float, quantity: float):
        """Update stop-loss orders with high-water mark trailing stop"""
        try:
            if side == 'long':
                # Track high-water mark for trailing stop
                hwm = max(self.high_water_marks.get(symbol, entry_price), current_price)
                self.high_water_marks[symbol] = hwm

                # Stop loss below entry price
                stop_price = entry_price * (1 - self.stop_loss_pct)
                # Trailing stop based on high-water mark (not current price)
                if symbol in self.stop_losses:
                    current_stop = self.stop_losses[symbol]['price']
                    trailing_stop = hwm * (1 - self.trailing_stop_pct)
                    stop_price = max(stop_price, current_stop, trailing_stop)

                # Profit target above entry price
                profit_target = entry_price * (1 + self.profit_target_pct)

            else:  # short
                # Track low-water mark for trailing stop
                lwm = min(self.low_water_marks.get(symbol, entry_price), current_price)
                self.low_water_marks[symbol] = lwm

                # Stop loss above entry price
                stop_price = entry_price * (1 + self.stop_loss_pct)
                # Trailing stop based on low-water mark (not current price)
                if symbol in self.stop_losses:
                    current_stop = self.stop_losses[symbol]['price']
                    trailing_stop = lwm * (1 + self.trailing_stop_pct)
                    stop_price = min(stop_price, current_stop, trailing_stop)

                # Profit target below entry price
                profit_target = entry_price * (1 - self.profit_target_pct)
            
            # Update stop loss
            self.stop_losses[symbol] = {
                'price': stop_price,
                'side': side,
                'quantity': quantity,
                'entry_price': entry_price,
                'timestamp': time.time()
            }
            
            # Update profit target
            self.profit_targets[symbol] = {
                'price': profit_target,
                'side': side,
                'quantity': quantity,
                'entry_price': entry_price
            }
            
        except Exception as e:
            logging.error(f"Error updating stop loss: {e}")
    
    def check_stop_loss(self, symbol: str, current_price: float) -> Optional[Dict]:
        """Check if stop loss should be triggered"""
        if symbol not in self.stop_losses:
            return None
        
        stop_info = self.stop_losses[symbol]
        
        # Check stop loss trigger
        if ((stop_info['side'] == 'long' and current_price <= stop_info['price']) or
            (stop_info['side'] == 'short' and current_price >= stop_info['price'])):
            
            # Remove stop loss and watermarks
            del self.stop_losses[symbol]
            if symbol in self.profit_targets:
                del self.profit_targets[symbol]
            if symbol in self.high_water_marks:
                del self.high_water_marks[symbol]
            if symbol in self.low_water_marks:
                del self.low_water_marks[symbol]

            return {
                'type': 'stop_loss',
                'side': 'sell' if stop_info['side'] == 'long' else 'buy',
                'quantity': stop_info['quantity'],
                'price': current_price,
                'reason': f"Stop loss triggered at {current_price} (stop: {stop_info['price']})"
            }
        
        # Check profit target
        if symbol in self.profit_targets:
            target_info = self.profit_targets[symbol]
            
            if ((target_info['side'] == 'long' and current_price >= target_info['price']) or
                (target_info['side'] == 'short' and current_price <= target_info['price'])):
                
                # Remove targets and watermarks
                del self.stop_losses[symbol]
                del self.profit_targets[symbol]
                if symbol in self.high_water_marks:
                    del self.high_water_marks[symbol]
                if symbol in self.low_water_marks:
                    del self.low_water_marks[symbol]

                return {
                    'type': 'profit_target',
                    'side': 'sell' if target_info['side'] == 'long' else 'buy',
                    'quantity': target_info['quantity'],
                    'price': current_price,
                    'reason': f"Profit target hit at {current_price} (target: {target_info['price']})"
                }
        
        return None
    
    def update_portfolio_metrics(self, portfolio_value: float):
        """Update portfolio tracking and metrics"""
        current_time = time.time()
        
        # Add to history
        self.portfolio_history.append((current_time, portfolio_value))
        
        # Calculate return if we have previous data
        if len(self.portfolio_history) > 1:
            prev_value = self.portfolio_history[-2][1]
            if prev_value > 0:
                return_pct = (portfolio_value - prev_value) / prev_value
                self.returns_history.append(return_pct)
        
        # Update risk level based on metrics
        self.update_risk_level(portfolio_value)
    
    def update_risk_level(self, portfolio_value: float):
        """Update current risk level based on portfolio metrics"""
        try:
            # Calculate current drawdown
            if self.portfolio_history:
                peak_value = max([value for _, value in self.portfolio_history])
                current_drawdown = (peak_value - portfolio_value) / peak_value
            else:
                current_drawdown = 0
            
            # Calculate total loss from initial capital
            total_loss = (self.initial_capital - portfolio_value) / self.initial_capital
            
            # Determine risk level
            if total_loss >= self.circuit_breaker_loss_pct or current_drawdown >= self.max_drawdown_pct:
                self.current_risk_level = RiskLevel.CRITICAL
            elif total_loss >= self.max_daily_loss_pct or current_drawdown >= 0.07:
                self.current_risk_level = RiskLevel.HIGH
            elif total_loss >= 0.03 or current_drawdown >= 0.05:
                self.current_risk_level = RiskLevel.MEDIUM
            else:
                self.current_risk_level = RiskLevel.LOW
                
        except Exception as e:
            logging.error(f"Error updating risk level: {e}")
            self.current_risk_level = RiskLevel.MEDIUM
    
    def check_circuit_breaker(self, portfolio_value: float) -> bool:
        """Check if circuit breaker should be triggered"""
        # Check if already active and cooldown period
        if self.circuit_breaker_active:
            if (time.time() - self.circuit_breaker_start_time) > self.circuit_breaker_duration:
                self.circuit_breaker_active = False
                self.circuit_breaker_start_time = None
                logging.info("Circuit breaker cooldown completed - resuming trading")
                return False
            else:
                return True  # Still in cooldown
        
        # Check for circuit breaker triggers
        total_loss = (self.initial_capital - portfolio_value) / self.initial_capital
        
        if total_loss >= self.circuit_breaker_loss_pct:
            self.circuit_breaker_active = True
            self.circuit_breaker_start_time = time.time()
            logging.warning(f"CIRCUIT BREAKER TRIGGERED: Total loss {total_loss:.2%} exceeds limit {self.circuit_breaker_loss_pct:.2%}")
            return True
        
        return False
    
    def check_order_rate_limit(self) -> bool:
        """Check if order rate limit is exceeded"""
        current_time = time.time()
        
        # Clean old timestamps
        while self.order_timestamps and current_time - self.order_timestamps[0] > 60:
            self.order_timestamps.popleft()
        
        # Check rate limit
        if len(self.order_timestamps) >= self.max_orders_per_minute:
            logging.warning(f"Order rate limit exceeded: {len(self.order_timestamps)} orders in last minute")
            return False
        
        # Add current timestamp
        self.order_timestamps.append(current_time)
        return True
    
    def validate_trade(self, symbol: str, side: str, quantity: float, price: float, 
                      portfolio_value: float, total_exposure: float) -> Tuple[bool, str]:
        """Comprehensive trade validation"""
        try:
            # Circuit breaker check
            if self.check_circuit_breaker(portfolio_value):
                return False, "Trading halted by circuit breaker"
            
            # Order rate limit check
            if not self.check_order_rate_limit():
                return False, "Order rate limit exceeded"
            
            # Position size validation
            trade_value = quantity * price
            max_position_value = portfolio_value * self.max_position_size_pct
            
            if trade_value > max_position_value:
                return False, f"Position size too large: {trade_value:.2f} > {max_position_value:.2f}"
            
            # Total exposure validation
            max_total_exposure = portfolio_value * self.max_total_exposure_pct
            
            if side == 'buy' and total_exposure + trade_value > max_total_exposure:
                return False, f"Total exposure too high: {total_exposure + trade_value:.2f} > {max_total_exposure:.2f}"
            
            # Volatility check
            volatility = self.calculate_volatility(symbol)
            if volatility > self.max_volatility:
                return False, f"Volatility too high: {volatility:.2%} > {self.max_volatility:.2%}"
            
            # Risk level check
            if self.current_risk_level == RiskLevel.CRITICAL:
                return False, "Critical risk level - trading restricted"
            
            return True, "Trade validated"
            
        except Exception as e:
            logging.error(f"Error in trade validation: {e}")
            return False, f"Validation error: {e}"
    
    def get_risk_summary(self, portfolio_value: float, total_exposure: float) -> Dict:
        """Get comprehensive risk summary"""
        try:
            # Calculate metrics
            total_return = (portfolio_value / self.initial_capital) - 1
            var_95 = self.calculate_var()
            
            # Current drawdown
            if self.portfolio_history:
                peak_value = max([value for _, value in self.portfolio_history])
                current_drawdown = (peak_value - portfolio_value) / peak_value
            else:
                current_drawdown = 0
            
            # Exposure ratios
            exposure_ratio = total_exposure / portfolio_value if portfolio_value > 0 else 0
            
            return {
                'portfolio_value': portfolio_value,
                'total_return': total_return,
                'current_drawdown': current_drawdown,
                'risk_level': self.current_risk_level.value,
                'var_95': var_95,
                'exposure_ratio': exposure_ratio,
                'circuit_breaker_active': self.circuit_breaker_active,
                'active_stop_losses': len(self.stop_losses),
                'active_profit_targets': len(self.profit_targets),
                'order_rate_current': len([t for t in self.order_timestamps if time.time() - t < 60])
            }
            
        except Exception as e:
            logging.error(f"Error generating risk summary: {e}")
            return {}


def create_risk_manager(initial_capital: float = 10000.0, config: Dict = None) -> AdvancedRiskManager:
    """Factory function to create risk manager with configurable settings
    
    Args:
        initial_capital: Starting capital (can be overridden by config)
        config: Optional configuration dictionary with risk_management section
    """
    return AdvancedRiskManager(initial_capital=initial_capital, config=config)


# Alias for backward compatibility
RiskManager = AdvancedRiskManager