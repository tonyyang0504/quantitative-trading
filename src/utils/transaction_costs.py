"""
Transaction Cost Modeling

Provides differentiated cost models for market vs limit orders,
including spread, slippage, market impact, and fill probability estimation.
"""

import numpy as np
import logging
from dataclasses import dataclass, field
from typing import Dict, Optional, Tuple
from enum import Enum


logger = logging.getLogger(__name__)


class OrderType(Enum):
    MARKET = "market"
    LIMIT = "limit"
    STOP = "stop"


@dataclass
class TransactionCostConfig:
    """Configuration for transaction cost modeling"""
    # Market order costs
    market_spread_bps: float = 1.0  # Spread cost in basis points
    market_slippage_bps: float = 1.0  # Slippage in basis points
    market_impact_coefficient: float = 0.1  # Price impact as sqrt(size) coefficient
    
    # Limit order costs/benefits
    limit_maker_rebate_bps: float = 0.25  # Maker rebate in basis points
    limit_base_fill_probability: float = 0.7  # Base probability of fill
    limit_adverse_selection_bps: float = 0.5  # Cost when filled due to adverse selection
    
    # Fee structure
    taker_fee_bps: float = 4.0  # 0.04% taker fee
    maker_fee_bps: float = 2.0  # 0.02% maker fee (or negative for rebate)
    
    # Volume/size parameters
    avg_daily_volume: float = 1_000_000  # Average daily volume for impact calc
    
    def to_dict(self) -> Dict:
        return {
            'market_spread_bps': self.market_spread_bps,
            'market_slippage_bps': self.market_slippage_bps,
            'market_impact_coefficient': self.market_impact_coefficient,
            'limit_maker_rebate_bps': self.limit_maker_rebate_bps,
            'limit_base_fill_probability': self.limit_base_fill_probability,
            'taker_fee_bps': self.taker_fee_bps,
            'maker_fee_bps': self.maker_fee_bps,
        }


@dataclass
class TransactionCostResult:
    """Result of transaction cost calculation"""
    total_cost_bps: float  # Total cost in basis points
    total_cost_absolute: float  # Total cost in currency
    
    # Component breakdown
    spread_cost: float = 0.0
    slippage_cost: float = 0.0
    market_impact_cost: float = 0.0
    fee_cost: float = 0.0
    
    # For limit orders
    fill_probability: float = 1.0
    expected_cost: float = 0.0  # Expected cost considering fill probability
    
    # Execution price
    effective_price: float = 0.0


class TransactionCostModel:
    """
    Transaction cost model with differentiated costs for order types.
    
    Features:
    - Market order costs: spread + slippage + market impact
    - Limit order costs: maker fees/rebates with fill probability
    - Market impact modeling using sqrt(size) model
    - Fill probability estimation based on order aggressiveness
    """
    
    def __init__(self, config: TransactionCostConfig = None):
        self.config = config or TransactionCostConfig()
        logger.info("TransactionCostModel initialized")
    
    def calculate_market_order_cost(
        self,
        price: float,
        quantity: float,
        side: str,  # 'buy' or 'sell'
        current_spread: Optional[float] = None,
        order_book_depth: Optional[float] = None
    ) -> TransactionCostResult:
        """
        Calculate total cost for a market order.
        
        Market orders pay:
        1. Half the spread (crossing to fill)
        2. Slippage (price movement during execution)
        3. Market impact (price movement caused by the order)
        4. Taker fees
        
        Args:
            price: Current mid price
            quantity: Order quantity
            side: 'buy' or 'sell'
            current_spread: Current bid-ask spread (optional, uses default if not provided)
            order_book_depth: Available liquidity at best price (for impact calc)
            
        Returns:
            TransactionCostResult with breakdown
        """
        notional = price * quantity
        
        # 1. Spread cost (half spread to cross)
        spread_bps = current_spread / price * 10000 / 2 if current_spread else self.config.market_spread_bps
        spread_cost = notional * spread_bps / 10000
        
        # 2. Slippage cost
        slippage_cost = notional * self.config.market_slippage_bps / 10000
        
        # 3. Market impact using square-root model
        # Impact = coefficient * sqrt(order_size / daily_volume) * price
        participation_rate = quantity / self.config.avg_daily_volume if self.config.avg_daily_volume > 0 else 0
        impact_bps = self.config.market_impact_coefficient * np.sqrt(participation_rate) * 10000
        market_impact_cost = notional * impact_bps / 10000
        
        # 4. Taker fees
        fee_cost = notional * self.config.taker_fee_bps / 10000
        
        # Total cost
        total_cost = spread_cost + slippage_cost + market_impact_cost + fee_cost
        total_cost_bps = total_cost / notional * 10000 if notional > 0 else 0
        
        # Calculate effective execution price
        price_impact = total_cost / quantity if quantity > 0 else 0
        if side.lower() == 'buy':
            effective_price = price + price_impact
        else:
            effective_price = price - price_impact
        
        return TransactionCostResult(
            total_cost_bps=total_cost_bps,
            total_cost_absolute=total_cost,
            spread_cost=spread_cost,
            slippage_cost=slippage_cost,
            market_impact_cost=market_impact_cost,
            fee_cost=fee_cost,
            fill_probability=1.0,  # Market orders always fill
            expected_cost=total_cost,
            effective_price=effective_price
        )
    
    def calculate_limit_order_cost(
        self,
        price: float,
        limit_price: float,
        quantity: float,
        side: str,
        time_in_force: str = 'GTC',
        volatility: Optional[float] = None,
        order_book_imbalance: Optional[float] = None
    ) -> TransactionCostResult:
        """
        Calculate expected cost for a limit order.
        
        Limit orders:
        - May receive maker rebates
        - Have fill probability < 100%
        - May experience adverse selection (filled because price moved against)
        
        Args:
            price: Current mid price
            limit_price: Limit price for the order
            quantity: Order quantity
            side: 'buy' or 'sell'
            time_in_force: 'GTC', 'IOC', 'FOK'
            volatility: Current market volatility (for fill probability)
            order_book_imbalance: Order book imbalance ratio
            
        Returns:
            TransactionCostResult with breakdown
        """
        notional = limit_price * quantity
        
        # Calculate price aggressiveness (distance from mid)
        if side.lower() == 'buy':
            aggressiveness = (price - limit_price) / price  # Positive = passive
        else:
            aggressiveness = (limit_price - price) / price  # Positive = passive
        
        # Estimate fill probability based on aggressiveness
        # More passive = lower fill probability
        fill_prob = self._estimate_fill_probability(
            aggressiveness, volatility, order_book_imbalance
        )
        
        # Cost components
        # Maker fee (often negative = rebate)
        fee_cost = notional * self.config.maker_fee_bps / 10000
        
        # Adverse selection cost (when filled, often because price moved against us)
        adverse_selection_cost = notional * self.config.limit_adverse_selection_bps / 10000
        
        # Total direct cost (can be negative with rebates)
        direct_cost = fee_cost + adverse_selection_cost
        
        # Expected cost accounting for fill probability
        # Non-fill cost: opportunity cost of not executing (approximated as spread)
        opportunity_cost = notional * self.config.market_spread_bps / 10000
        expected_cost = fill_prob * direct_cost + (1 - fill_prob) * opportunity_cost
        
        total_cost_bps = expected_cost / notional * 10000 if notional > 0 else 0
        
        return TransactionCostResult(
            total_cost_bps=total_cost_bps,
            total_cost_absolute=direct_cost,
            spread_cost=0.0,
            slippage_cost=0.0,
            market_impact_cost=0.0,
            fee_cost=fee_cost,
            fill_probability=fill_prob,
            expected_cost=expected_cost,
            effective_price=limit_price
        )
    
    def _estimate_fill_probability(
        self,
        aggressiveness: float,
        volatility: Optional[float] = None,
        order_book_imbalance: Optional[float] = None
    ) -> float:
        """
        Estimate probability of limit order fill.
        
        Factors:
        - Aggressiveness: more passive = lower fill probability
        - Volatility: higher volatility = higher fill probability
        - Order book imbalance: favorable imbalance = higher fill
        """
        base_prob = self.config.limit_base_fill_probability
        
        # Aggressiveness adjustment
        # 0 = at mid, positive = passive, negative = crossing
        if aggressiveness <= 0:
            # Crossing or at mid - high fill probability
            prob = min(1.0, base_prob + 0.2)
        else:
            # Passive - reduce probability based on distance
            # Every 0.1% away from mid reduces fill prob by ~10%
            prob = base_prob * np.exp(-aggressiveness * 100)
        
        # Volatility adjustment
        if volatility is not None:
            # Higher volatility = higher fill probability
            vol_factor = 1 + volatility * 2  # e.g., 10% vol -> 1.2x
            prob *= min(vol_factor, 1.5)
        
        # Order book imbalance adjustment
        if order_book_imbalance is not None:
            # Positive imbalance = more bids, good for sells
            # Negative imbalance = more asks, good for buys
            prob *= (1 + order_book_imbalance * 0.1)
        
        return max(0.0, min(1.0, prob))
    
    def calculate_order_cost(
        self,
        order_type: str,
        price: float,
        quantity: float,
        side: str,
        limit_price: Optional[float] = None,
        **kwargs
    ) -> TransactionCostResult:
        """
        Universal cost calculation dispatcher.
        
        Args:
            order_type: 'market', 'limit', or 'stop'
            price: Current price
            quantity: Order quantity
            side: 'buy' or 'sell'
            limit_price: Limit price (for limit orders)
            **kwargs: Additional parameters
        """
        order_type_lower = order_type.lower()
        
        if order_type_lower == 'market':
            return self.calculate_market_order_cost(price, quantity, side, **kwargs)
        elif order_type_lower == 'limit':
            if limit_price is None:
                limit_price = price
            return self.calculate_limit_order_cost(price, limit_price, quantity, side, **kwargs)
        elif order_type_lower == 'stop':
            # Stop orders become market orders when triggered
            return self.calculate_market_order_cost(price, quantity, side, **kwargs)
        else:
            logger.warning(f"Unknown order type: {order_type}, using market order costs")
            return self.calculate_market_order_cost(price, quantity, side, **kwargs)
    
    def get_effective_execution_price(
        self,
        order_type: str,
        price: float,
        quantity: float,
        side: str,
        limit_price: Optional[float] = None,
        **kwargs
    ) -> float:
        """
        Get the effective execution price after all costs.
        
        This is the price to use in backtesting for realistic P&L calculation.
        """
        result = self.calculate_order_cost(
            order_type, price, quantity, side, limit_price, **kwargs
        )
        return result.effective_price


# Factory function
def create_transaction_cost_model(
    exchange: str = 'binance',
    market_type: str = 'spot',
    custom_config: Optional[Dict] = None
) -> TransactionCostModel:
    """
    Create a transaction cost model with exchange-specific defaults.
    
    Args:
        exchange: Exchange name ('binance', 'coinbase', etc.)
        market_type: 'spot' or 'futures'
        custom_config: Override default config
    """
    # Default configs per exchange
    exchange_configs = {
        'binance': {
            'spot': TransactionCostConfig(
                taker_fee_bps=4.0,
                maker_fee_bps=2.0,
                market_spread_bps=1.0,
                market_slippage_bps=0.5,
            ),
            'futures': TransactionCostConfig(
                taker_fee_bps=4.0,
                maker_fee_bps=2.0,
                market_spread_bps=0.5,
                market_slippage_bps=0.3,
            )
        },
        'default': TransactionCostConfig()
    }
    
    config = exchange_configs.get(exchange, {}).get(market_type, TransactionCostConfig())
    
    # Apply custom overrides
    if custom_config:
        for key, value in custom_config.items():
            if hasattr(config, key):
                setattr(config, key, value)
    
    return TransactionCostModel(config)
