"""
Market Data Analysis Module

Comprehensive market data analysis including cross-symbol correlation,
regime detection, volatility analysis, and market microstructure metrics.
"""

import numpy as np
import pandas as pd
import logging
from datetime import datetime
from typing import Dict, List, Tuple
from dataclasses import dataclass
from enum import Enum


logger = logging.getLogger(__name__)


class MarketRegime(Enum):
    """Market regime classification"""
    TRENDING_UP = "trending_up"
    TRENDING_DOWN = "trending_down"
    RANGING = "ranging"
    HIGH_VOLATILITY = "high_volatility"
    LOW_VOLATILITY = "low_volatility"
    BREAKOUT = "breakout"


class VolatilityState(Enum):
    """Volatility state classification"""
    VERY_LOW = "very_low"
    LOW = "low"
    NORMAL = "normal"
    HIGH = "high"
    EXTREME = "extreme"


@dataclass
class MarketConditions:
    """Current market conditions snapshot"""
    timestamp: float
    regime: MarketRegime
    volatility_state: VolatilityState
    trend_strength: float  # -1 to 1
    volatility_percentile: float  # 0 to 100
    momentum: float
    mean_reversion_score: float
    
    def to_dict(self) -> Dict:
        return {
            'timestamp': self.timestamp,
            'regime': self.regime.value,
            'volatility_state': self.volatility_state.value,
            'trend_strength': self.trend_strength,
            'volatility_percentile': self.volatility_percentile,
            'momentum': self.momentum,
            'mean_reversion_score': self.mean_reversion_score
        }


@dataclass
class CorrelationAnalysis:
    """Cross-symbol correlation analysis results"""
    symbol_pair: Tuple[str, str]
    correlation: float
    rolling_correlation: pd.Series
    correlation_regime: str  # 'high', 'normal', 'low', 'negative'
    lead_lag: int  # Positive = first symbol leads
    beta: float  # Beta coefficient


@dataclass
class VolatilityMetrics:
    """Comprehensive volatility metrics"""
    timestamp: float
    realized_volatility: float
    parkinson_volatility: float
    garman_klass_volatility: float
    yang_zhang_volatility: float
    volatility_of_volatility: float
    volatility_regime: VolatilityState


class MarketAnalyzer:
    """
    Comprehensive market data analyzer.
    
    Features:
    - Regime detection
    - Volatility analysis
    - Cross-symbol correlation
    - Lead-lag analysis
    - Market microstructure metrics
    """
    
    def __init__(
        self,
        lookback_periods: int = 100,
        volatility_window: int = 20,
        regime_threshold: float = 0.6
    ):
        """
        Initialize market analyzer.
        
        Args:
            lookback_periods: Number of periods for analysis
            volatility_window: Window for volatility calculation
            regime_threshold: Threshold for regime classification
        """
        self.lookback_periods = lookback_periods
        self.volatility_window = volatility_window
        self.regime_threshold = regime_threshold
        
        # Historical data storage
        self.price_history: Dict[str, List[float]] = {}
        self.volatility_history: List[float] = []
    
    def calculate_returns(
        self,
        prices: np.ndarray,
        method: str = 'log'
    ) -> np.ndarray:
        """
        Calculate returns from price series.
        
        Args:
            prices: Price series
            method: 'log' or 'simple'
            
        Returns:
            Returns array
        """
        if method == 'log':
            return np.diff(np.log(prices))
        else:
            return np.diff(prices) / prices[:-1]
    
    def calculate_realized_volatility(
        self,
        returns: np.ndarray,
        annualize: bool = True,
        trading_periods: int = 365 * 24
    ) -> float:
        """
        Calculate realized volatility.
        
        Args:
            returns: Return series
            annualize: Whether to annualize
            trading_periods: Number of trading periods per year
            
        Returns:
            Realized volatility
        """
        vol = np.std(returns)
        
        if annualize:
            vol *= np.sqrt(trading_periods)
        
        return vol
    
    def calculate_parkinson_volatility(
        self,
        high: np.ndarray,
        low: np.ndarray,
        annualize: bool = True,
        trading_periods: int = 365 * 24
    ) -> float:
        """
        Calculate Parkinson volatility estimator using high-low range.
        
        Args:
            high: High prices
            low: Low prices
            annualize: Whether to annualize
            trading_periods: Number of trading periods per year
            
        Returns:
            Parkinson volatility
        """
        n = len(high)
        log_hl = np.log(high / low)
        
        vol = np.sqrt(np.sum(log_hl ** 2) / (4 * n * np.log(2)))
        
        if annualize:
            vol *= np.sqrt(trading_periods)
        
        return vol
    
    def calculate_garman_klass_volatility(
        self,
        open_prices: np.ndarray,
        high: np.ndarray,
        low: np.ndarray,
        close: np.ndarray,
        annualize: bool = True,
        trading_periods: int = 365 * 24
    ) -> float:
        """
        Calculate Garman-Klass volatility estimator.
        
        Args:
            open_prices: Open prices
            high: High prices
            low: Low prices
            close: Close prices
            annualize: Whether to annualize
            trading_periods: Number of trading periods per year
            
        Returns:
            Garman-Klass volatility
        """
        n = len(close)
        
        log_hl = np.log(high / low)
        log_co = np.log(close / open_prices)
        
        vol = np.sqrt(
            np.mean(0.5 * log_hl ** 2 - (2 * np.log(2) - 1) * log_co ** 2)
        )
        
        if annualize:
            vol *= np.sqrt(trading_periods)
        
        return vol
    
    def calculate_yang_zhang_volatility(
        self,
        open_prices: np.ndarray,
        high: np.ndarray,
        low: np.ndarray,
        close: np.ndarray,
        annualize: bool = True,
        trading_periods: int = 365 * 24
    ) -> float:
        """
        Calculate Yang-Zhang volatility estimator.
        
        Args:
            open_prices: Open prices
            high: High prices
            low: Low prices
            close: Close prices
            annualize: Whether to annualize
            trading_periods: Number of trading periods per year
            
        Returns:
            Yang-Zhang volatility
        """
        n = len(close)
        k = 0.34 / (1.34 + (n + 1) / (n - 1))
        
        # Overnight volatility
        log_oc = np.log(open_prices[1:] / close[:-1])
        overnight_vol = np.var(log_oc)
        
        # Open-to-close volatility
        log_co = np.log(close / open_prices)
        oc_vol = np.var(log_co)
        
        # Rogers-Satchell volatility
        log_ho = np.log(high / open_prices)
        log_lo = np.log(low / open_prices)
        log_hc = np.log(high / close)
        log_lc = np.log(low / close)
        
        rs_vol = np.mean(log_ho * log_hc + log_lo * log_lc)
        
        vol = np.sqrt(overnight_vol + k * oc_vol + (1 - k) * rs_vol)
        
        if annualize:
            vol *= np.sqrt(trading_periods)
        
        return vol
    
    def detect_regime(
        self,
        prices: np.ndarray,
        volumes: np.ndarray = None
    ) -> MarketConditions:
        """
        Detect current market regime.
        
        Args:
            prices: Price series
            volumes: Volume series (optional)
            
        Returns:
            MarketConditions object
        """
        timestamp = datetime.now().timestamp()
        
        if len(prices) < self.lookback_periods:
            logger.warning("Insufficient data for regime detection")
            return MarketConditions(
                timestamp=timestamp,
                regime=MarketRegime.RANGING,
                volatility_state=VolatilityState.NORMAL,
                trend_strength=0.0,
                volatility_percentile=50.0,
                momentum=0.0,
                mean_reversion_score=0.5
            )
        
        returns = self.calculate_returns(prices)
        
        # Trend analysis
        sma_short = np.mean(prices[-20:])
        sma_long = np.mean(prices[-50:])
        trend_direction = (sma_short - sma_long) / sma_long
        
        # Trend strength using linear regression
        x = np.arange(len(prices[-self.lookback_periods:]))
        y = prices[-self.lookback_periods:]
        slope, intercept = np.polyfit(x, y, 1)
        y_pred = slope * x + intercept
        ss_res = np.sum((y - y_pred) ** 2)
        ss_tot = np.sum((y - np.mean(y)) ** 2)
        r_squared = 1 - (ss_res / ss_tot) if ss_tot > 0 else 0
        
        trend_strength = np.sign(slope) * np.sqrt(r_squared)
        
        # Volatility analysis
        volatility = self.calculate_realized_volatility(
            returns[-self.volatility_window:],
            annualize=False
        )
        
        # Update volatility history
        self.volatility_history.append(volatility)
        if len(self.volatility_history) > 1000:
            self.volatility_history.pop(0)
        
        # Volatility percentile
        if len(self.volatility_history) > 20:
            volatility_percentile = (
                sum(v <= volatility for v in self.volatility_history) /
                len(self.volatility_history) * 100
            )
        else:
            volatility_percentile = 50.0
        
        # Volatility state
        if volatility_percentile < 10:
            volatility_state = VolatilityState.VERY_LOW
        elif volatility_percentile < 30:
            volatility_state = VolatilityState.LOW
        elif volatility_percentile < 70:
            volatility_state = VolatilityState.NORMAL
        elif volatility_percentile < 90:
            volatility_state = VolatilityState.HIGH
        else:
            volatility_state = VolatilityState.EXTREME
        
        # Momentum
        momentum = np.sum(returns[-10:])
        
        # Mean reversion score
        std_prices = np.std(prices)
        if std_prices > 1e-10:  # Guard against division by zero
            z_score = (prices[-1] - np.mean(prices)) / std_prices
        else:
            z_score = 0.0  # No deviation when prices are constant
        mean_reversion_score = 1 / (1 + np.exp(-z_score))  # Sigmoid
        
        # Determine regime
        if abs(trend_strength) > self.regime_threshold:
            if trend_strength > 0:
                regime = MarketRegime.TRENDING_UP
            else:
                regime = MarketRegime.TRENDING_DOWN
        elif volatility_state in [VolatilityState.HIGH, VolatilityState.EXTREME]:
            regime = MarketRegime.HIGH_VOLATILITY
        elif volatility_state in [VolatilityState.VERY_LOW, VolatilityState.LOW]:
            regime = MarketRegime.LOW_VOLATILITY
        else:
            regime = MarketRegime.RANGING
        
        return MarketConditions(
            timestamp=timestamp,
            regime=regime,
            volatility_state=volatility_state,
            trend_strength=trend_strength,
            volatility_percentile=volatility_percentile,
            momentum=momentum,
            mean_reversion_score=mean_reversion_score
        )
    
    def analyze_correlation(
        self,
        prices1: np.ndarray,
        prices2: np.ndarray,
        symbol1: str = "Symbol1",
        symbol2: str = "Symbol2",
        window: int = 50
    ) -> CorrelationAnalysis:
        """
        Analyze correlation between two price series.
        
        Args:
            prices1: First price series
            prices2: Second price series
            symbol1: First symbol name
            symbol2: Second symbol name
            window: Rolling window size
            
        Returns:
            CorrelationAnalysis object
        """
        returns1 = self.calculate_returns(prices1)
        returns2 = self.calculate_returns(prices2)
        
        # Ensure same length
        min_len = min(len(returns1), len(returns2))
        returns1 = returns1[-min_len:]
        returns2 = returns2[-min_len:]
        
        # Overall correlation
        correlation = np.corrcoef(returns1, returns2)[0, 1]
        
        # Rolling correlation
        df = pd.DataFrame({
            'r1': returns1,
            'r2': returns2
        })
        rolling_corr = df['r1'].rolling(window=window).corr(df['r2'])
        
        # Correlation regime
        if correlation > 0.7:
            corr_regime = 'high'
        elif correlation > 0.3:
            corr_regime = 'normal'
        elif correlation > -0.3:
            corr_regime = 'low'
        else:
            corr_regime = 'negative'
        
        # Lead-lag analysis using cross-correlation
        max_lag = 10
        cross_corr = []
        for lag in range(-max_lag, max_lag + 1):
            if lag < 0:
                corr = np.corrcoef(returns1[:lag], returns2[-lag:])[0, 1]
            elif lag > 0:
                corr = np.corrcoef(returns1[lag:], returns2[:-lag])[0, 1]
            else:
                corr = np.corrcoef(returns1, returns2)[0, 1]
            cross_corr.append((lag, corr))
        
        best_lag = max(cross_corr, key=lambda x: abs(x[1]))[0]
        
        # Beta calculation
        cov = np.cov(returns1, returns2)[0, 1]
        var = np.var(returns2)
        beta = cov / var if var > 0 else 0.0
        
        return CorrelationAnalysis(
            symbol_pair=(symbol1, symbol2),
            correlation=correlation,
            rolling_correlation=rolling_corr,
            correlation_regime=corr_regime,
            lead_lag=best_lag,
            beta=beta
        )
    
    def calculate_microstructure_metrics(
        self,
        prices: np.ndarray,
        volumes: np.ndarray,
        timestamps: np.ndarray = None
    ) -> Dict:
        """
        Calculate market microstructure metrics.
        
        Args:
            prices: Price series
            volumes: Volume series
            timestamps: Timestamp series
            
        Returns:
            Dictionary of microstructure metrics
        """
        returns = self.calculate_returns(prices)
        
        # Kyle's Lambda (price impact)
        # Lambda = Cov(price_change, signed_volume) / Var(signed_volume)
        price_changes = np.diff(prices)
        signed_volume = volumes[1:] * np.sign(returns)
        
        cov = np.cov(price_changes, signed_volume)[0, 1]
        var = np.var(signed_volume)
        kyles_lambda = cov / var if var > 0 else 0.0
        
        # Amihud illiquidity
        # Average of |return| / volume
        amihud = np.mean(np.abs(returns) / volumes[1:])
        
        # Roll's spread estimator
        # Based on negative autocovariance of price changes
        autocov = np.cov(price_changes[:-1], price_changes[1:])[0, 1]
        roll_spread = 2 * np.sqrt(max(-autocov, 0))
        
        # Price efficiency (variance ratio)
        # Compare variance of long vs short period returns
        short_var = np.var(returns)
        n = 5
        long_returns = prices[n::n] / prices[:-n:n] - 1 if len(prices) > n else returns
        long_var = np.var(long_returns)
        variance_ratio = long_var / (n * short_var) if short_var > 0 else 1.0
        
        # Volume clock (volume-weighted time)
        total_volume = np.sum(volumes)
        volume_fractions = volumes / total_volume
        
        mean_vol = np.mean(volumes)
        return {
            'kyles_lambda': kyles_lambda,
            'amihud_illiquidity': amihud,
            'roll_spread': roll_spread,
            'variance_ratio': variance_ratio,
            'average_volume': mean_vol,
            'volume_volatility': np.std(volumes) / mean_vol if mean_vol > 1e-10 else 0.0,
            'price_volatility': np.std(returns)
        }
    
    def calculate_volatility_metrics(
        self,
        open_prices: np.ndarray,
        high: np.ndarray,
        low: np.ndarray,
        close: np.ndarray
    ) -> VolatilityMetrics:
        """
        Calculate comprehensive volatility metrics.
        
        Args:
            open_prices: Open prices
            high: High prices
            low: Low prices
            close: Close prices
            
        Returns:
            VolatilityMetrics object
        """
        returns = self.calculate_returns(close)
        
        realized_vol = self.calculate_realized_volatility(returns)
        parkinson_vol = self.calculate_parkinson_volatility(high, low)
        gk_vol = self.calculate_garman_klass_volatility(
            open_prices, high, low, close
        )
        yz_vol = self.calculate_yang_zhang_volatility(
            open_prices, high, low, close
        )
        
        # Volatility of volatility
        rolling_vol = pd.Series(returns).rolling(window=20).std()
        vol_of_vol = rolling_vol.std() if len(rolling_vol.dropna()) > 0 else 0.0
        
        # Determine volatility regime
        avg_vol = np.mean([realized_vol, parkinson_vol, gk_vol, yz_vol])
        
        if len(self.volatility_history) > 20:
            vol_percentile = sum(
                v <= avg_vol for v in self.volatility_history
            ) / len(self.volatility_history) * 100
        else:
            vol_percentile = 50.0
        
        if vol_percentile < 10:
            regime = VolatilityState.VERY_LOW
        elif vol_percentile < 30:
            regime = VolatilityState.LOW
        elif vol_percentile < 70:
            regime = VolatilityState.NORMAL
        elif vol_percentile < 90:
            regime = VolatilityState.HIGH
        else:
            regime = VolatilityState.EXTREME
        
        return VolatilityMetrics(
            timestamp=datetime.now().timestamp(),
            realized_volatility=realized_vol,
            parkinson_volatility=parkinson_vol,
            garman_klass_volatility=gk_vol,
            yang_zhang_volatility=yz_vol,
            volatility_of_volatility=vol_of_vol,
            volatility_regime=regime
        )


def calculate_vwap(
    prices: np.ndarray,
    volumes: np.ndarray,
    window: int = None
) -> np.ndarray:
    """
    Calculate Volume Weighted Average Price.
    
    Args:
        prices: Price series
        volumes: Volume series
        window: Rolling window (None for cumulative)
        
    Returns:
        VWAP series
    """
    price_volume = prices * volumes
    
    if window is None:
        cum_pv = np.cumsum(price_volume)
        cum_v = np.cumsum(volumes)
        return cum_pv / cum_v
    else:
        df = pd.DataFrame({
            'pv': price_volume,
            'v': volumes
        })
        rolling_pv = df['pv'].rolling(window=window).sum()
        rolling_v = df['v'].rolling(window=window).sum()
        return (rolling_pv / rolling_v).values


def calculate_twap(
    prices: np.ndarray,
    window: int = None
) -> np.ndarray:
    """
    Calculate Time Weighted Average Price.
    
    Args:
        prices: Price series
        window: Rolling window (None for cumulative)
        
    Returns:
        TWAP series
    """
    if window is None:
        return np.cumsum(prices) / np.arange(1, len(prices) + 1)
    else:
        return pd.Series(prices).rolling(window=window).mean().values


def calculate_bollinger_bands(
    prices: np.ndarray,
    window: int = 20,
    num_std: float = 2.0
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """
    Calculate Bollinger Bands.
    
    Args:
        prices: Price series
        window: Moving average window
        num_std: Number of standard deviations
        
    Returns:
        Tuple of (middle_band, upper_band, lower_band)
    """
    df = pd.Series(prices)
    middle = df.rolling(window=window).mean()
    std = df.rolling(window=window).std()
    
    upper = middle + num_std * std
    lower = middle - num_std * std
    
    return middle.values, upper.values, lower.values


def calculate_atr(
    high: np.ndarray,
    low: np.ndarray,
    close: np.ndarray,
    window: int = 14
) -> np.ndarray:
    """
    Calculate Average True Range.
    
    Args:
        high: High prices
        low: Low prices
        close: Close prices
        window: ATR window
        
    Returns:
        ATR series
    """
    high_low = high - low
    high_close = np.abs(high - np.roll(close, 1))
    low_close = np.abs(low - np.roll(close, 1))
    
    # First element doesn't have previous close
    high_close[0] = 0
    low_close[0] = 0
    
    tr = np.maximum(high_low, np.maximum(high_close, low_close))
    
    atr = pd.Series(tr).rolling(window=window).mean().values
    
    return atr


def calculate_rsi(
    prices: np.ndarray,
    window: int = 14
) -> np.ndarray:
    """
    Calculate Relative Strength Index.
    
    Args:
        prices: Price series
        window: RSI window
        
    Returns:
        RSI series
    """
    delta = np.diff(prices)
    
    gain = np.where(delta > 0, delta, 0)
    loss = np.where(delta < 0, -delta, 0)
    
    avg_gain = pd.Series(gain).rolling(window=window).mean()
    avg_loss = pd.Series(loss).rolling(window=window).mean()
    
    rs = avg_gain / avg_loss
    rsi = 100 - (100 / (1 + rs))
    
    # Prepend NaN to match original length
    return np.concatenate([[np.nan], rsi.values])


def calculate_macd(
    prices: np.ndarray,
    fast_period: int = 12,
    slow_period: int = 26,
    signal_period: int = 9
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """
    Calculate MACD indicator.
    
    Args:
        prices: Price series
        fast_period: Fast EMA period
        slow_period: Slow EMA period
        signal_period: Signal EMA period
        
    Returns:
        Tuple of (macd_line, signal_line, histogram)
    """
    df = pd.Series(prices)
    
    fast_ema = df.ewm(span=fast_period, adjust=False).mean()
    slow_ema = df.ewm(span=slow_period, adjust=False).mean()
    
    macd_line = fast_ema - slow_ema
    signal_line = macd_line.ewm(span=signal_period, adjust=False).mean()
    histogram = macd_line - signal_line
    
    return macd_line.values, signal_line.values, histogram.values


def detect_support_resistance(
    prices: np.ndarray,
    window: int = 20,
    num_levels: int = 5
) -> Dict[str, List[float]]:
    """
    Detect support and resistance levels.
    
    Args:
        prices: Price series
        window: Window for local extrema
        num_levels: Number of levels to return
        
    Returns:
        Dictionary with support and resistance levels
    """
    from scipy import signal as sp_signal
    
    # Find local maxima and minima
    maxima_idx = sp_signal.argrelmax(prices, order=window)[0]
    minima_idx = sp_signal.argrelmin(prices, order=window)[0]
    
    maxima = prices[maxima_idx] if len(maxima_idx) > 0 else np.array([])
    minima = prices[minima_idx] if len(minima_idx) > 0 else np.array([])
    
    # Cluster similar levels
    def cluster_levels(levels, tolerance=0.005):
        if len(levels) == 0:
            return []
        
        sorted_levels = np.sort(levels)
        clusters = []
        current_cluster = [sorted_levels[0]]
        
        for level in sorted_levels[1:]:
            if (level - current_cluster[-1]) / current_cluster[-1] < tolerance:
                current_cluster.append(level)
            else:
                clusters.append(np.mean(current_cluster))
                current_cluster = [level]
        
        clusters.append(np.mean(current_cluster))
        return clusters
    
    resistance_levels = cluster_levels(maxima)[:num_levels]
    support_levels = cluster_levels(minima)[:num_levels]
    
    return {
        'resistance': resistance_levels,
        'support': support_levels
    }
