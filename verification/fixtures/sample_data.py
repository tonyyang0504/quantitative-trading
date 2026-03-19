"""
Sample data fixtures for verification scripts.

Contains real sample data extracted from backtest results for validation.
"""

import numpy as np
from typing import List, Dict, Any

# ============================================================================
# ORDERBOOK SAMPLE DATA
# ============================================================================

def get_sample_orderbook() -> Dict[str, Any]:
    """
    Sample orderbook data for verification.
    
    Returns:
        Dict with 'bids', 'asks', 'best_bid', 'best_ask', 'mid_price'
    """
    # Sample bid depths: [[price, quantity], ...]
    bids = [
        [99500.00, 1.5],
        [99490.00, 2.0],
        [99480.00, 0.8],
        [99470.00, 3.2],
        [99460.00, 1.1],
        [99450.00, 4.5],
        [99440.00, 2.3],
        [99430.00, 1.7],
        [99420.00, 0.9],
        [99410.00, 2.6],
    ]
    
    # Sample ask depths: [[price, quantity], ...]
    asks = [
        [99510.00, 1.2],
        [99520.00, 1.8],
        [99530.00, 2.5],
        [99540.00, 0.7],
        [99550.00, 3.1],
        [99560.00, 1.9],
        [99570.00, 2.2],
        [99580.00, 1.4],
        [99590.00, 3.0],
        [99600.00, 2.1],
    ]
    
    best_bid = bids[0][0]
    best_ask = asks[0][0]
    mid_price = (best_bid + best_ask) / 2
    
    return {
        'bids': bids,
        'asks': asks,
        'best_bid': best_bid,
        'best_ask': best_ask,
        'mid_price': mid_price,
        'spread': best_ask - best_bid,
        'spread_pct': (best_ask - best_bid) / mid_price
    }


def get_sample_orderbook_imbalanced_buy() -> Dict[str, Any]:
    """
    Sample orderbook with strong buy-side imbalance.
    More volume on bids than asks.
    """
    bids = [
        [99500.00, 5.0],  # Heavy buying
        [99490.00, 4.5],
        [99480.00, 3.8],
        [99470.00, 4.2],
        [99460.00, 3.5],
    ]
    
    asks = [
        [99510.00, 1.0],  # Light selling
        [99520.00, 0.8],
        [99530.00, 1.2],
        [99540.00, 0.9],
        [99550.00, 1.1],
    ]
    
    best_bid = bids[0][0]
    best_ask = asks[0][0]
    
    return {
        'bids': bids,
        'asks': asks,
        'best_bid': best_bid,
        'best_ask': best_ask,
        'mid_price': (best_bid + best_ask) / 2,
        'expected_imbalance_direction': 'bullish'
    }


def get_sample_orderbook_imbalanced_sell() -> Dict[str, Any]:
    """
    Sample orderbook with strong sell-side imbalance.
    More volume on asks than bids.
    """
    bids = [
        [99500.00, 1.0],  # Light buying
        [99490.00, 0.8],
        [99480.00, 1.2],
        [99470.00, 0.9],
        [99460.00, 1.1],
    ]
    
    asks = [
        [99510.00, 5.0],  # Heavy selling
        [99520.00, 4.5],
        [99530.00, 3.8],
        [99540.00, 4.2],
        [99550.00, 3.5],
    ]
    
    best_bid = bids[0][0]
    best_ask = asks[0][0]
    
    return {
        'bids': bids,
        'asks': asks,
        'best_bid': best_bid,
        'best_ask': best_ask,
        'mid_price': (best_bid + best_ask) / 2,
        'expected_imbalance_direction': 'bearish'
    }


# ============================================================================
# VOLUME BAR SAMPLE DATA
# ============================================================================

def get_sample_volume_bars() -> List[Dict[str, Any]]:
    """
    Sample 1-minute volume bars for verification.
    """
    return [
        {
            'timestamp': 1000,
            'open': 99500.0, 'high': 99520.0, 'low': 99490.0, 'close': 99510.0,
            'total_volume': 100.0, 'buy_volume': 55.0, 'sell_volume': 45.0,
            'trade_count': 50
        },
        {
            'timestamp': 1060,
            'open': 99510.0, 'high': 99540.0, 'low': 99505.0, 'close': 99530.0,
            'total_volume': 120.0, 'buy_volume': 80.0, 'sell_volume': 40.0,
            'trade_count': 60
        },
        {
            'timestamp': 1120,
            'open': 99530.0, 'high': 99560.0, 'low': 99525.0, 'close': 99555.0,
            'total_volume': 150.0, 'buy_volume': 100.0, 'sell_volume': 50.0,
            'trade_count': 75
        },
        {
            'timestamp': 1180,
            'open': 99555.0, 'high': 99580.0, 'low': 99550.0, 'close': 99570.0,
            'total_volume': 200.0, 'buy_volume': 140.0, 'sell_volume': 60.0,  # Surge!
            'trade_count': 100
        },
    ]


def get_sample_volume_bars_surge() -> Dict[str, Any]:
    """
    Sample data for volume surge detection verification.
    """
    # Historical average volume
    historical_volumes = [100.0, 110.0, 95.0, 105.0, 100.0, 108.0, 102.0, 97.0, 103.0, 100.0]
    avg_volume = np.mean(historical_volumes)
    
    # Current bar with surge
    current_volume = 250.0  # 2.5x average
    volume_ratio = current_volume / avg_volume
    
    return {
        'historical_volumes': historical_volumes,
        'avg_volume': avg_volume,
        'current_volume': current_volume,
        'volume_ratio': volume_ratio,
        'surge_threshold': 2.0,
        'expected_is_surge': volume_ratio > 2.0
    }


# ============================================================================
# PNL CALCULATION SAMPLE DATA
# ============================================================================

def get_sample_trade_scenarios() -> List[Dict[str, Any]]:
    """
    Sample trade scenarios for PnL verification.
    All values in decimal format.
    """
    return [
        {
            'name': 'Long TP Hit',
            'side': 'long',
            'entry_price': 100.0,
            'exit_price': 100.5,
            'position_size': 1.0,
            'expected_pnl_pct': 0.005,  # (100.5 - 100) / 100
            'expected_outcome': 'win'
        },
        {
            'name': 'Long SL Hit',
            'side': 'long',
            'entry_price': 100.0,
            'exit_price': 99.7,
            'position_size': 1.0,
            'expected_pnl_pct': -0.003,  # (99.7 - 100) / 100
            'expected_outcome': 'loss'
        },
        {
            'name': 'Short TP Hit',
            'side': 'short',
            'entry_price': 100.0,
            'exit_price': 99.5,
            'position_size': 1.0,
            'expected_pnl_pct': 0.005,  # (100 - 99.5) / 100
            'expected_outcome': 'win'
        },
        {
            'name': 'Short SL Hit',
            'side': 'short',
            'entry_price': 100.0,
            'exit_price': 100.3,
            'position_size': 1.0,
            'expected_pnl_pct': -0.003,  # (100 - 100.3) / 100
            'expected_outcome': 'loss'
        },
    ]


# ============================================================================
# SIGNAL COMBINATION SAMPLE DATA
# ============================================================================

def get_sample_signal_components() -> Dict[str, Any]:
    """
    Sample signal components for combined signal verification.
    """
    components = {
        'orderbook_imbalance': {'value': 0.35, 'weight': 0.30},
        'volume_surge': {'value': 0.60, 'weight': 0.25},
        'volume_imbalance': {'value': 0.45, 'weight': 0.25},
        'momentum': {'value': 0.40, 'weight': 0.20},
    }
    
    # Calculate expected combined signal
    total_weighted = sum(c['value'] * c['weight'] for c in components.values())
    total_weight = sum(c['weight'] for c in components.values())
    expected_combined = total_weighted / total_weight
    
    return {
        'components': components,
        'expected_combined': expected_combined,
        # Legacy format for backward compatibility
        'order_book_signal': 0.3,
        'volume_signal': 0.5,
        'volume_confirmation': 0.7,
        'volume_signal_weight': 0.3,
        'volume_confirmation_weight': 0.4,
        'order_book_weight': 0.3,
    }


def get_sample_trades() -> List[Dict[str, Any]]:
    """
    Sample trade data for institutional detection verification.
    """
    return [
        {'timestamp': 1000.0, 'price': 99500.0, 'quantity': 0.5, 'side': 'buy'},
        {'timestamp': 1001.0, 'price': 99502.0, 'quantity': 0.3, 'side': 'buy'},
        {'timestamp': 1002.0, 'price': 99498.0, 'quantity': 0.8, 'side': 'sell'},
        {'timestamp': 1003.0, 'price': 99505.0, 'quantity': 1.2, 'side': 'buy'},
        {'timestamp': 1004.0, 'price': 99510.0, 'quantity': 0.4, 'side': 'buy'},
        {'timestamp': 1005.0, 'price': 99508.0, 'quantity': 0.6, 'side': 'sell'},
        {'timestamp': 1006.0, 'price': 99515.0, 'quantity': 5.0, 'side': 'buy'},  # Large institutional trade
        {'timestamp': 1007.0, 'price': 99512.0, 'quantity': 0.3, 'side': 'sell'},
        {'timestamp': 1008.0, 'price': 99520.0, 'quantity': 0.5, 'side': 'buy'},
        {'timestamp': 1009.0, 'price': 99518.0, 'quantity': 0.4, 'side': 'sell'},
    ]
