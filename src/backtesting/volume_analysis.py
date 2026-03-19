"""
Volume Analysis Module

Advanced volume analysis for detecting patterns, anomalies, and trading signals.
Includes institutional flow detection, volume profile analysis, and more.
"""

import numpy as np
import pandas as pd
import logging
from typing import Dict
from dataclasses import dataclass
from datetime import datetime
from enum import Enum


logger = logging.getLogger(__name__)


class VolumeSignal(Enum):
    """Volume-based trading signals"""
    BULLISH_SURGE = "bullish_surge"
    BEARISH_SURGE = "bearish_surge"
    ACCUMULATION = "accumulation"
    DISTRIBUTION = "distribution"
    CLIMAX_TOP = "climax_top"
    CLIMAX_BOTTOM = "climax_bottom"
    EXHAUSTION = "exhaustion"
    BREAKOUT = "breakout"
    INSTITUTIONAL_BUY = "institutional_buy"
    INSTITUTIONAL_SELL = "institutional_sell"
    NEUTRAL = "neutral"


@dataclass
class VolumeProfile:
    """Volume profile at price levels"""
    price_levels: np.ndarray
    volumes: np.ndarray
    buy_volumes: np.ndarray
    sell_volumes: np.ndarray
    poc: float  # Point of Control (highest volume price)
    value_area_high: float
    value_area_low: float
    
    @property
    def value_area_range(self) -> float:
        return self.value_area_high - self.value_area_low
    
    @property
    def imbalance_at_poc(self) -> float:
        poc_idx = np.argmax(self.volumes)
        total = self.buy_volumes[poc_idx] + self.sell_volumes[poc_idx]
        if total > 0:
            return (self.buy_volumes[poc_idx] - self.sell_volumes[poc_idx]) / total
        return 0.0


@dataclass
class VolumeBar:
    """Volume bar with detailed metrics"""
    timestamp: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float
    buy_volume: float
    sell_volume: float
    trade_count: int
    vwap: float
    
    @property
    def imbalance(self) -> float:
        total = self.buy_volume + self.sell_volume
        if total > 0:
            return (self.buy_volume - self.sell_volume) / total
        return 0.0
    
    @property
    def avg_trade_size(self) -> float:
        if self.trade_count > 0:
            return self.volume / self.trade_count
        return 0.0
    
    @property
    def range(self) -> float:
        return self.high - self.low
    
    @property
    def body(self) -> float:
        return abs(self.close - self.open)
    
    @property
    def is_bullish(self) -> bool:
        return self.close >= self.open


class VolumeAnalyzer:
    """
    Advanced volume analysis system.
    
    Features:
    - Volume profile analysis
    - Order flow imbalance detection
    - Institutional activity detection
    - Volume pattern recognition
    - Anomaly detection
    """
    
    def __init__(
        self,
        large_trade_threshold: float = 0.99,  # Percentile for large trades
        volume_surge_threshold: float = 2.0,  # Multiplier of average volume
        imbalance_threshold: float = 0.3,  # Threshold for significant imbalance
        lookback_periods: int = 20
    ):
        """
        Initialize volume analyzer.
        
        Args:
            large_trade_threshold: Percentile threshold for large trades
            volume_surge_threshold: Multiplier for volume surge detection
            imbalance_threshold: Threshold for significant imbalance
            lookback_periods: Number of periods for rolling calculations
        """
        self.large_trade_threshold = large_trade_threshold
        self.volume_surge_threshold = volume_surge_threshold
        self.imbalance_threshold = imbalance_threshold
        self.lookback_periods = lookback_periods
    
    def create_volume_bars(
        self,
        trades_df: pd.DataFrame,
        bar_size: float = None,
        bar_type: str = 'time',
        interval: str = '1min'
    ) -> pd.DataFrame:
        """
        Create volume bars from trade data.
        
        Args:
            trades_df: DataFrame with trade data (timestamp, price, quantity, side)
            bar_size: Size for volume/dollar bars
            bar_type: 'time', 'volume', 'dollar', or 'tick'
            interval: Time interval for time bars
            
        Returns:
            DataFrame with volume bars
        """
        df = trades_df.copy()
        
        if 'timestamp' in df.columns and not isinstance(df.index, pd.DatetimeIndex):
            df.set_index('timestamp', inplace=True)
        
        if bar_type == 'time':
            # Time-based bars
            grouped = df.groupby(pd.Grouper(freq=interval))
            
            bars = grouped.agg({
                'price': ['first', 'max', 'min', 'last', 'mean'],
                'quantity': 'sum'
            })
            bars.columns = ['open', 'high', 'low', 'close', 'avg_price', 'volume']
            
            # Buy/sell volume
            buy_vol = df[df['side'] == 'buy'].groupby(pd.Grouper(freq=interval))['quantity'].sum()
            sell_vol = df[df['side'] == 'sell'].groupby(pd.Grouper(freq=interval))['quantity'].sum()
            
            bars['buy_volume'] = buy_vol.reindex(bars.index).fillna(0)
            bars['sell_volume'] = sell_vol.reindex(bars.index).fillna(0)
            
            # Trade count
            bars['trade_count'] = grouped['price'].count()
            
            # VWAP
            df['notional'] = df['price'] * df['quantity']
            bars['vwap'] = grouped['notional'].sum() / grouped['quantity'].sum()
            
        elif bar_type == 'volume':
            # Volume bars (fixed volume per bar)
            if bar_size is None:
                bar_size = df['quantity'].sum() / 1000  # Default ~1000 bars
            
            df['cumvol'] = df['quantity'].cumsum()
            df['bar_idx'] = (df['cumvol'] / bar_size).astype(int)
            
            grouped = df.groupby('bar_idx')
            bars = grouped.agg({
                'price': ['first', 'max', 'min', 'last'],
                'quantity': 'sum'
            })
            bars.columns = ['open', 'high', 'low', 'close', 'volume']
            bars.index = grouped.apply(lambda x: x.index[0])
            
        elif bar_type == 'dollar':
            # Dollar bars (fixed notional per bar)
            df['notional'] = df['price'] * df['quantity']
            
            if bar_size is None:
                bar_size = df['notional'].sum() / 1000
            
            df['cum_notional'] = df['notional'].cumsum()
            df['bar_idx'] = (df['cum_notional'] / bar_size).astype(int)
            
            grouped = df.groupby('bar_idx')
            bars = grouped.agg({
                'price': ['first', 'max', 'min', 'last'],
                'quantity': 'sum',
                'notional': 'sum'
            })
            bars.columns = ['open', 'high', 'low', 'close', 'volume', 'notional']
            bars.index = grouped.apply(lambda x: x.index[0])
            
        elif bar_type == 'tick':
            # Tick bars (fixed number of trades per bar)
            if bar_size is None:
                bar_size = 100
            
            df['bar_idx'] = np.arange(len(df)) // int(bar_size)
            
            grouped = df.groupby('bar_idx')
            bars = grouped.agg({
                'price': ['first', 'max', 'min', 'last'],
                'quantity': 'sum'
            })
            bars.columns = ['open', 'high', 'low', 'close', 'volume']
            bars['trade_count'] = bar_size
            bars.index = grouped.apply(lambda x: x.index[0])
        
        else:
            raise ValueError(f"Unknown bar_type: {bar_type}")
        
        # Add derived metrics
        if 'buy_volume' in bars.columns and 'sell_volume' in bars.columns:
            bars['imbalance'] = (bars['buy_volume'] - bars['sell_volume']) / bars['volume'].replace(0, 1)
        
        if 'trade_count' in bars.columns:
            bars['avg_trade_size'] = bars['volume'] / bars['trade_count'].replace(0, 1)
        
        bars['range'] = bars['high'] - bars['low']
        bars['body'] = abs(bars['close'] - bars['open'])
        
        return bars.dropna()
    
    def calculate_volume_profile(
        self,
        trades_df: pd.DataFrame,
        num_levels: int = 50,
        value_area_pct: float = 0.7
    ) -> VolumeProfile:
        """
        Calculate volume profile (volume at price).
        
        Args:
            trades_df: DataFrame with trade data
            num_levels: Number of price levels
            value_area_pct: Percentage for value area (typically 70%)
            
        Returns:
            VolumeProfile object
        """
        df = trades_df.copy()
        
        # Define price levels
        price_min = df['price'].min()
        price_max = df['price'].max()
        price_levels = np.linspace(price_min, price_max, num_levels)
        level_width = (price_max - price_min) / num_levels
        
        # Assign trades to levels
        df['level'] = ((df['price'] - price_min) / level_width).astype(int)
        df['level'] = df['level'].clip(0, num_levels - 1)
        
        # Aggregate volume at each level
        volumes = np.zeros(num_levels)
        buy_volumes = np.zeros(num_levels)
        sell_volumes = np.zeros(num_levels)
        
        for level, group in df.groupby('level'):
            if 0 <= level < num_levels:
                volumes[int(level)] = group['quantity'].sum()
                buy_volumes[int(level)] = group[group['side'] == 'buy']['quantity'].sum()
                sell_volumes[int(level)] = group[group['side'] == 'sell']['quantity'].sum()
        
        # Point of Control
        poc_idx = np.argmax(volumes)
        poc = price_levels[poc_idx]
        
        # Value Area (70% of volume around POC)
        total_volume = volumes.sum()
        target_volume = total_volume * value_area_pct
        
        # Expand from POC until value area is reached
        va_volume = volumes[poc_idx]
        va_low_idx = poc_idx
        va_high_idx = poc_idx
        
        while va_volume < target_volume:
            # Check which side to expand
            low_vol = volumes[va_low_idx - 1] if va_low_idx > 0 else 0
            high_vol = volumes[va_high_idx + 1] if va_high_idx < num_levels - 1 else 0
            
            if low_vol >= high_vol and va_low_idx > 0:
                va_low_idx -= 1
                va_volume += volumes[va_low_idx]
            elif va_high_idx < num_levels - 1:
                va_high_idx += 1
                va_volume += volumes[va_high_idx]
            else:
                break
        
        return VolumeProfile(
            price_levels=price_levels,
            volumes=volumes,
            buy_volumes=buy_volumes,
            sell_volumes=sell_volumes,
            poc=poc,
            value_area_high=price_levels[va_high_idx],
            value_area_low=price_levels[va_low_idx]
        )
    
    def detect_large_trades(
        self,
        trades_df: pd.DataFrame,
        threshold_percentile: float = None
    ) -> pd.DataFrame:
        """
        Detect large (potentially institutional) trades.
        
        Args:
            trades_df: DataFrame with trade data
            threshold_percentile: Percentile threshold for large trades
            
        Returns:
            DataFrame with large trades and metadata
        """
        if threshold_percentile is None:
            threshold_percentile = self.large_trade_threshold * 100
        
        df = trades_df.copy()
        df['notional'] = df['price'] * df['quantity']
        
        threshold = np.percentile(df['notional'], threshold_percentile)
        
        large_trades = df[df['notional'] >= threshold].copy()
        large_trades['size_zscore'] = (
            (large_trades['notional'] - df['notional'].mean()) / df['notional'].std()
        )
        
        # Add context
        large_trades['pct_of_volume'] = large_trades['quantity'] / df['quantity'].sum() * 100
        
        return large_trades
    
    def calculate_vwap(
        self,
        trades_df: pd.DataFrame,
        anchor: str = 'session'
    ) -> pd.Series:
        """
        Calculate VWAP (Volume Weighted Average Price).
        
        Args:
            trades_df: DataFrame with trade data
            anchor: 'session' (daily), 'hour', or 'continuous'
            
        Returns:
            Series with VWAP values
        """
        df = trades_df.copy()
        df['notional'] = df['price'] * df['quantity']
        
        if anchor == 'session':
            # Daily VWAP
            if isinstance(df.index, pd.DatetimeIndex):
                df['date'] = df.index.date
            else:
                df['date'] = pd.to_datetime(df['timestamp']).dt.date
            
            grouped = df.groupby('date')
            vwap = grouped['notional'].cumsum() / grouped['quantity'].cumsum()
            
        elif anchor == 'hour':
            # Hourly VWAP
            if isinstance(df.index, pd.DatetimeIndex):
                df['hour_group'] = df.index.floor('H')
            else:
                df['hour_group'] = pd.to_datetime(df['timestamp']).dt.floor('H')
            
            grouped = df.groupby('hour_group')
            vwap = grouped['notional'].cumsum() / grouped['quantity'].cumsum()
            
        else:
            # Continuous (rolling) VWAP
            vwap = df['notional'].cumsum() / df['quantity'].cumsum()
        
        return vwap
    
    def detect_volume_anomalies(
        self,
        volume_bars: pd.DataFrame,
        window: int = None,
        zscore_threshold: float = 3.0
    ) -> pd.DataFrame:
        """
        Detect volume anomalies using statistical methods.
        
        Args:
            volume_bars: DataFrame with volume data
            window: Rolling window for baseline calculation
            zscore_threshold: Z-score threshold for anomaly detection
            
        Returns:
            DataFrame with anomaly flags and metadata
        """
        if window is None:
            window = self.lookback_periods
        
        df = volume_bars.copy()
        
        # Rolling statistics
        df['volume_mean'] = df['volume'].rolling(window).mean()
        df['volume_std'] = df['volume'].rolling(window).std()
        df['volume_zscore'] = (df['volume'] - df['volume_mean']) / df['volume_std']
        
        # Anomaly detection
        df['is_anomaly'] = abs(df['volume_zscore']) > zscore_threshold
        df['anomaly_direction'] = np.where(df['volume_zscore'] > 0, 'surge', 'drought')
        
        # Additional metrics for anomalies
        df['volume_percentile'] = df['volume'].rolling(window).apply(
            lambda x: (x.iloc[-1] > x).mean() * 100
        )
        
        return df[df['is_anomaly']].copy()
    
    def generate_volume_signals(
        self,
        volume_bars: pd.DataFrame,
        price_col: str = 'close'
    ) -> pd.DataFrame:
        """
        Generate trading signals based on volume analysis.
        
        Args:
            volume_bars: DataFrame with volume bars
            price_col: Column name for price
            
        Returns:
            DataFrame with signals
        """
        df = volume_bars.copy()
        n = self.lookback_periods
        
        # Calculate required metrics
        df['volume_ma'] = df['volume'].rolling(n).mean()
        df['volume_std'] = df['volume'].rolling(n).std()
        df['volume_ratio'] = df['volume'] / df['volume_ma']
        
        # Price direction
        df['price_change'] = df[price_col].diff()
        df['price_return'] = df[price_col].pct_change()
        
        # Imbalance if available
        has_imbalance = 'imbalance' in df.columns
        if not has_imbalance and 'buy_volume' in df.columns:
            df['imbalance'] = (df['buy_volume'] - df['sell_volume']) / df['volume'].replace(0, 1)
            has_imbalance = True
        
        # Initialize signals
        df['signal'] = VolumeSignal.NEUTRAL.value
        df['signal_strength'] = 0.0
        
        # Volume surge with direction
        surge_mask = df['volume_ratio'] > self.volume_surge_threshold
        bullish_mask = df['price_change'] > 0
        bearish_mask = df['price_change'] < 0
        
        df.loc[surge_mask & bullish_mask, 'signal'] = VolumeSignal.BULLISH_SURGE.value
        df.loc[surge_mask & bearish_mask, 'signal'] = VolumeSignal.BEARISH_SURGE.value
        df.loc[surge_mask, 'signal_strength'] = df.loc[surge_mask, 'volume_ratio'] / 5  # Normalize
        
        # Imbalance-based signals
        if has_imbalance:
            strong_buy_imbalance = df['imbalance'] > self.imbalance_threshold
            strong_sell_imbalance = df['imbalance'] < -self.imbalance_threshold
            
            # Accumulation (high volume + buy imbalance + stable/rising price)
            accumulation = (
                (df['volume_ratio'] > 1.5) & 
                strong_buy_imbalance & 
                (df['price_return'].rolling(3).mean() >= 0)
            )
            df.loc[accumulation, 'signal'] = VolumeSignal.ACCUMULATION.value
            
            # Distribution (high volume + sell imbalance + stable/falling price)
            distribution = (
                (df['volume_ratio'] > 1.5) & 
                strong_sell_imbalance & 
                (df['price_return'].rolling(3).mean() <= 0)
            )
            df.loc[distribution, 'signal'] = VolumeSignal.DISTRIBUTION.value
        
        # Climax detection (extreme volume + reversal)
        extreme_volume = df['volume_ratio'] > 3.0
        
        # Climax top: huge volume + bearish close after uptrend
        uptrend = df[price_col].rolling(5).mean() > df[price_col].rolling(10).mean()
        bearish_close = df[price_col] < df['open'] if 'open' in df.columns else bearish_mask
        
        climax_top = extreme_volume & uptrend & bearish_close
        df.loc[climax_top, 'signal'] = VolumeSignal.CLIMAX_TOP.value
        
        # Climax bottom: huge volume + bullish close after downtrend
        downtrend = df[price_col].rolling(5).mean() < df[price_col].rolling(10).mean()
        bullish_close = df[price_col] > df['open'] if 'open' in df.columns else bullish_mask
        
        climax_bottom = extreme_volume & downtrend & bullish_close
        df.loc[climax_bottom, 'signal'] = VolumeSignal.CLIMAX_BOTTOM.value
        
        # Exhaustion (declining volume in trend)
        volume_declining = df['volume'].diff().rolling(3).mean() < 0
        
        df.loc[uptrend & volume_declining, 'signal'] = VolumeSignal.EXHAUSTION.value
        df.loc[downtrend & volume_declining, 'signal'] = VolumeSignal.EXHAUSTION.value
        
        # Breakout (price at new high/low + volume surge)
        price_high = df[price_col] >= df[price_col].rolling(n).max()
        price_low = df[price_col] <= df[price_col].rolling(n).min()
        
        breakout = (price_high | price_low) & surge_mask
        df.loc[breakout, 'signal'] = VolumeSignal.BREAKOUT.value
        
        return df[['signal', 'signal_strength', 'volume_ratio', 'imbalance' if has_imbalance else 'volume']]
    
    def analyze_order_flow(
        self,
        trades_df: pd.DataFrame,
        interval: str = '1min'
    ) -> pd.DataFrame:
        """
        Analyze order flow dynamics.
        
        Args:
            trades_df: DataFrame with trade data
            interval: Aggregation interval
            
        Returns:
            DataFrame with order flow metrics
        """
        df = trades_df.copy()
        
        if 'timestamp' in df.columns:
            df['timestamp'] = pd.to_datetime(df['timestamp'])
            df.set_index('timestamp', inplace=True)
        
        df['notional'] = df['price'] * df['quantity']
        df['is_buy'] = df['side'] == 'buy'
        
        # Aggregate by interval
        agg = df.groupby(pd.Grouper(freq=interval)).agg({
            'quantity': 'sum',
            'notional': 'sum',
            'price': ['first', 'last', 'max', 'min', 'mean'],
            'is_buy': 'sum'  # Buy trade count
        })
        
        agg.columns = ['volume', 'notional', 'open', 'close', 'high', 'low', 'vwap', 'buy_count']
        
        # Trade count
        trade_count = df.groupby(pd.Grouper(freq=interval)).size()
        agg['trade_count'] = trade_count
        agg['sell_count'] = agg['trade_count'] - agg['buy_count']
        
        # Buy/sell volume
        buy_vol = df[df['is_buy']].groupby(pd.Grouper(freq=interval))['quantity'].sum()
        agg['buy_volume'] = buy_vol.reindex(agg.index).fillna(0)
        agg['sell_volume'] = agg['volume'] - agg['buy_volume']
        
        # Order flow metrics
        agg['volume_delta'] = agg['buy_volume'] - agg['sell_volume']
        agg['imbalance'] = agg['volume_delta'] / agg['volume'].replace(0, 1)
        agg['cumulative_delta'] = agg['volume_delta'].cumsum()
        
        # Trade size analysis
        agg['avg_buy_size'] = agg['buy_volume'] / agg['buy_count'].replace(0, 1)
        agg['avg_sell_size'] = agg['sell_volume'] / agg['sell_count'].replace(0, 1)
        agg['size_imbalance'] = (agg['avg_buy_size'] - agg['avg_sell_size']) / (
            (agg['avg_buy_size'] + agg['avg_sell_size']) / 2
        ).replace(0, 1)
        
        return agg.dropna()


def analyze_volume_correlation(
    volumes: Dict[str, pd.Series],
    window: int = 20
) -> pd.DataFrame:
    """
    Analyze volume correlation between multiple symbols.
    
    Args:
        volumes: Dictionary mapping symbol to volume series
        window: Rolling window for correlation
        
    Returns:
        DataFrame with correlation matrix
    """
    vol_df = pd.DataFrame(volumes)
    
    # Rolling correlation
    correlations = vol_df.rolling(window).corr()
    
    # Get latest correlation matrix
    latest = correlations.iloc[-len(volumes):]
    
    return latest


def calculate_volume_momentum(
    volume: pd.Series,
    fast_period: int = 5,
    slow_period: int = 20
) -> pd.Series:
    """
    Calculate volume momentum indicator.
    
    Args:
        volume: Volume series
        fast_period: Fast EMA period
        slow_period: Slow EMA period
        
    Returns:
        Volume momentum series
    """
    fast_ema = volume.ewm(span=fast_period).mean()
    slow_ema = volume.ewm(span=slow_period).mean()
    
    momentum = (fast_ema - slow_ema) / slow_ema
    
    return momentum
