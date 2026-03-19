"""
Backtest Configuration Manager

Loads and manages configuration for the backtesting system.
Provides a centralized way to access all tunable parameters.
"""

import json
import os
from pathlib import Path
from typing import Dict, Any, Optional
from dataclasses import dataclass, field


@dataclass
class VolumeAnalyzerConfig:
    """Volume analyzer configuration"""
    lookback_periods: int = 200
    volume_surge_threshold: float = 2.0
    imbalance_threshold: float = 0.3
    institutional_threshold: float = 5.0
    large_trade_threshold: float = 0.1
    
    # Detection method parameters
    volume_surge_max_confidence_ratio: float = 5.0
    institutional_large_trade_ratio: float = 0.5
    institutional_buy_sell_ratio: float = 1.5
    institutional_max_confidence_trades: int = 10
    institutional_recent_trades_lookback: int = 20
    accumulation_min_bars: int = 10
    accumulation_imbalance_threshold: float = 0.2
    accumulation_consistency_threshold: float = 0.7
    accumulation_strength_multiplier: float = 5.0
    breakout_min_bars: int = 20
    breakout_recent_bars_exclude: int = 5
    breakout_volume_ratio: float = 1.5
    breakout_price_threshold: float = 0.002
    exhaustion_lookback_bars: int = 30
    exhaustion_recent_bars: int = 10
    exhaustion_volume_trend_threshold: float = 0.1
    exhaustion_price_move_threshold: float = 0.01


@dataclass
class SignalGenerationConfig:
    """Signal generation configuration - 4-component weighted average"""
    signal_combination_method: str = "weighted_average"
    
    # 4-component signal weights (must sum to 1.0, normalized if not)
    ob_weight: float = 0.25  # Order book signal weight
    volume_signal_weight: float = 0.25  # Volume signal weight
    volume_confirmation_weight: float = 0.25  # Volume confirmation weight
    velocity_weight: float = 0.25  # Velocity direction weight
    
    base_threshold: float = 0.3
    min_volume_confidence: float = 0.2
    volume_veto_threshold: float = -0.7
    volume_breakout_multiplier: float = 1.5
    min_volume_confirmation_threshold: float = 0.3
    confidence_threshold: float = 0.2


@dataclass
class SignalTypeWeightsConfig:
    """Signal type weights configuration"""
    bullish_volume_surge: float = 0.8
    bearish_volume_surge: float = -0.8
    volume_imbalance_buy: float = 0.6
    volume_imbalance_sell: float = -0.6
    institutional_buying: float = 0.9
    institutional_selling: float = -0.9
    accumulation_pattern: float = 0.7
    distribution_pattern: float = -0.7
    volume_breakout: float = 0.5
    volume_exhaustion: float = 0.3
    
    def to_dict(self) -> Dict[str, float]:
        """Convert to dictionary format for strategy"""
        return {
            "bullish_volume_surge": self.bullish_volume_surge,
            "bearish_volume_surge": self.bearish_volume_surge,
            "volume_imbalance_buy": self.volume_imbalance_buy,
            "volume_imbalance_sell": self.volume_imbalance_sell,
            "institutional_buying": self.institutional_buying,
            "institutional_selling": self.institutional_selling,
            "accumulation_pattern": self.accumulation_pattern,
            "distribution_pattern": self.distribution_pattern,
            "volume_breakout": self.volume_breakout,
            "volume_exhaustion": self.volume_exhaustion
        }


@dataclass
class DynamicThresholdConfig:
    """Dynamic threshold configuration"""
    use_dynamic_orderbook_threshold: bool = True
    use_dynamic_volume_threshold: bool = True
    target_volatility: float = 0.15
    min_vol_adjustment: float = 0.5
    max_vol_adjustment: float = 2.0
    volatility_lookback: int = 50


@dataclass
class TpSlConfig:
    """Take Profit / Stop Loss configuration"""
    use_dynamic_tp_sl: bool = True
    use_dynamic_rr_ratio: bool = True
    target_rr_ratio: float = 1.5
    enable_trailing_stop: bool = False  # Trailing stop disabled by default
    trailing_stop_ratio: float = 0.5
    min_edge_pct: float = 0.0005
    
    # Static fallbacks
    static_stop_loss_pct: float = 0.002
    static_take_profit_pct: float = 0.005
    static_trailing_stop_pct: float = 0.0025
    
    # Bounds
    min_stop_loss_pct: float = 0.0005
    max_stop_loss_pct: float = 0.01
    min_take_profit_pct: float = 0.001
    max_take_profit_pct: float = 0.02


@dataclass
class OrderbookDynamicsConfig:
    """Order book dynamics configuration"""
    lookback_seconds: float = 300.0
    num_levels: int = 20
    min_observations: int = 10
    time_window_seconds: float = 60.0
    confidence_factor: float = 0.8
    
    # Market regime detection
    trending_velocity_threshold: float = 0.7
    ranging_velocity_threshold: float = 0.3
    trending_volatility_threshold: float = 0.001
    ranging_volatility_threshold: float = 0.0005
    
    # R:R ratios by market regime
    trending_rr_ratio: float = 1.5
    normal_rr_ratio: float = 1.5
    ranging_rr_ratio: float = 1.5


@dataclass
class RiskManagementConfig:
    """Risk management configuration"""
    circuit_breaker_loss_pct: float = 0.08
    circuit_breaker_duration: int = 300
    max_position_size_pct: float = 0.15
    max_total_exposure_pct: float = 0.60
    max_daily_loss_pct: float = 0.05
    max_drawdown_pct: float = 0.10
    min_volatility: float = 0.05
    max_volatility: float = 0.50
    max_hold_periods: int = 100


@dataclass
class FeesConfig:
    """Trading fees configuration"""
    maker_fee_rate: float = 0.0
    taker_fee_rate: float = 0.001
    max_spread_pct: float = 0.001

    @property
    def commission_rate(self) -> float:
        """Backward-compatible commission rate (defaults to taker fee)."""
        return self.taker_fee_rate


@dataclass
class LatencySimulationConfig:
    """Latency simulation configuration"""
    enabled: bool = True
    execution_latency_ms: int = 100
    latency_jitter_ms: int = 50


@dataclass
class WarmupConfig:
    """Warmup configuration"""
    min_1m_bars: int = 10
    min_5m_bars: int = 3
    min_trades_for_signal: int = 50
    min_volume_multiplier: float = 0.3


@dataclass
class CapitalConfig:
    """Capital configuration"""
    initial_capital: float = 10000.0


@dataclass
class ExpectedValueConfig:
    """Expected value calculation configuration"""
    ev_base_probability: float = 0.48
    ev_strength_multiplier: float = 0.15
    ev_confidence_multiplier: float = 0.10
    ev_confirmation_multiplier: float = 0.05
    min_expected_value: float = 0.002


@dataclass
class BacktestConfig:
    """
    Master configuration class containing all backtest parameters.
    
    Usage:
        config = BacktestConfig.from_file("config/backtest_config.json")
        # or
        config = BacktestConfig()  # Use defaults
        
        # Override specific parameters
        config.signal_generation.base_threshold = 0.35
    """
    volume_analyzer: VolumeAnalyzerConfig = field(default_factory=VolumeAnalyzerConfig)
    signal_generation: SignalGenerationConfig = field(default_factory=SignalGenerationConfig)
    signal_type_weights: SignalTypeWeightsConfig = field(default_factory=SignalTypeWeightsConfig)
    dynamic_threshold: DynamicThresholdConfig = field(default_factory=DynamicThresholdConfig)
    tp_sl: TpSlConfig = field(default_factory=TpSlConfig)
    orderbook_dynamics: OrderbookDynamicsConfig = field(default_factory=OrderbookDynamicsConfig)
    risk_management: RiskManagementConfig = field(default_factory=RiskManagementConfig)
    fees: FeesConfig = field(default_factory=FeesConfig)
    latency_simulation: LatencySimulationConfig = field(default_factory=LatencySimulationConfig)
    warmup: WarmupConfig = field(default_factory=WarmupConfig)
    capital: CapitalConfig = field(default_factory=CapitalConfig)
    expected_value: ExpectedValueConfig = field(default_factory=ExpectedValueConfig)
    
    @classmethod
    def from_file(cls, config_path: str) -> 'BacktestConfig':
        """
        Load configuration from a JSON file.
        
        Args:
            config_path: Path to the JSON configuration file
            
        Returns:
            BacktestConfig instance with loaded values
        """
        config = cls()
        
        if not os.path.exists(config_path):
            print(f"Warning: Config file not found: {config_path}. Using defaults.")
            return config
        
        with open(config_path, 'r') as f:
            data = json.load(f)
        
        # Load each section
        config._load_section(data, 'volume_analyzer', config.volume_analyzer)
        config._load_section(data, 'signal_generation', config.signal_generation)
        config._load_section(data, 'signal_type_weights', config.signal_type_weights)
        config._load_section(data, 'dynamic_threshold', config.dynamic_threshold)
        config._load_section(data, 'tp_sl', config.tp_sl)
        config._load_section(data, 'orderbook_dynamics', config.orderbook_dynamics)
        config._load_section(data, 'risk_management', config.risk_management)
        config._load_section(data, 'fees', config.fees)
        config._load_section(data, 'latency_simulation', config.latency_simulation)
        config._load_section(data, 'warmup', config.warmup)
        config._load_section(data, 'capital', config.capital)
        config._load_section(data, 'expected_value', config.expected_value)
        
        return config
    
    def _load_section(self, data: Dict, section_name: str, section_obj: Any):
        """Load a configuration section from data"""
        if section_name not in data:
            return
        
        section_data = data[section_name]
        for key, value in section_data.items():
            # Skip description fields
            if key.startswith('_'):
                continue
            if hasattr(section_obj, key):
                setattr(section_obj, key, value)
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert configuration to dictionary"""
        return {
            'volume_analyzer': self._section_to_dict(self.volume_analyzer),
            'signal_generation': self._section_to_dict(self.signal_generation),
            'signal_type_weights': self._section_to_dict(self.signal_type_weights),
            'dynamic_threshold': self._section_to_dict(self.dynamic_threshold),
            'tp_sl': self._section_to_dict(self.tp_sl),
            'orderbook_dynamics': self._section_to_dict(self.orderbook_dynamics),
            'risk_management': self._section_to_dict(self.risk_management),
            'fees': self._section_to_dict(self.fees),
            'latency_simulation': self._section_to_dict(self.latency_simulation),
            'warmup': self._section_to_dict(self.warmup),
            'capital': self._section_to_dict(self.capital),
            'expected_value': self._section_to_dict(self.expected_value)
        }
    
    def _section_to_dict(self, section: Any) -> Dict[str, Any]:
        """Convert a section dataclass to dictionary"""
        result = {}
        for key in dir(section):
            if not key.startswith('_') and not callable(getattr(section, key)):
                result[key] = getattr(section, key)
        return result
    
    def save(self, config_path: str):
        """Save configuration to a JSON file"""
        with open(config_path, 'w') as f:
            json.dump(self.to_dict(), f, indent=4)
    
    def print_summary(self):
        """Print a summary of key configuration parameters"""
        print("\n" + "=" * 70)
        print("BACKTEST CONFIGURATION SUMMARY")
        print("=" * 70)
        
        print("\n--- Volume Analyzer ---")
        print(f"  volume_surge_threshold: {self.volume_analyzer.volume_surge_threshold}")
        print(f"  imbalance_threshold: {self.volume_analyzer.imbalance_threshold}")
        print(f"  institutional_threshold: {self.volume_analyzer.institutional_threshold}")
        
        print("\n--- Signal Generation ---")
        print(f"  base_threshold: {self.signal_generation.base_threshold}")
        print(f"  confidence_threshold: {self.signal_generation.confidence_threshold}")
        print(f"  min_volume_confirmation_threshold: {self.signal_generation.min_volume_confirmation_threshold}")
        print(f"  volume_veto_threshold: {self.signal_generation.volume_veto_threshold}")
        
        print("\n--- Signal Weights ---")
        weights = self.signal_type_weights.to_dict()
        for name, weight in weights.items():
            print(f"  {name}: {weight:+.1f}")
        
        print("\n--- TP/SL ---")
        print(f"  use_dynamic_tp_sl: {self.tp_sl.use_dynamic_tp_sl}")
        print(f"  target_rr_ratio: {self.tp_sl.target_rr_ratio}")
        print(f"  static_stop_loss_pct: {self.tp_sl.static_stop_loss_pct:.4%}")
        print(f"  static_take_profit_pct: {self.tp_sl.static_take_profit_pct:.4%}")
        
        print("\n--- Market Regime R:R ---")
        print(f"  trending_rr_ratio: {self.orderbook_dynamics.trending_rr_ratio}")
        print(f"  normal_rr_ratio: {self.orderbook_dynamics.normal_rr_ratio}")
        print(f"  ranging_rr_ratio: {self.orderbook_dynamics.ranging_rr_ratio}")
        
        print("\n--- Fees ---")
        print(f"  maker_fee_rate: {self.fees.maker_fee_rate:.4%}")
        print(f"  taker_fee_rate: {self.fees.taker_fee_rate:.4%}")
        
        print("\n--- Latency Simulation ---")
        print(f"  enabled: {self.latency_simulation.enabled}")
        print(f"  execution_latency_ms: {self.latency_simulation.execution_latency_ms}")
        print(f"  latency_jitter_ms: {self.latency_simulation.latency_jitter_ms}")
        
        print("\n--- Capital ---")
        print(f"  initial_capital: ${self.capital.initial_capital:,.2f}")
        
        print("=" * 70)


def get_default_config_path() -> str:
    """Get the default configuration file path"""
    # Try to find config relative to this file
    current_dir = Path(__file__).parent
    
    # Check common locations
    paths = [
        current_dir / "backtest_config.json",
        current_dir.parent / "config" / "backtest_config.json",
        Path("config") / "backtest_config.json",
    ]
    
    for path in paths:
        if path.exists():
            return str(path)
    
    # Return default path even if it doesn't exist
    return str(Path("config") / "backtest_config.json")


def load_config(config_path: Optional[str] = None) -> BacktestConfig:
    """
    Load configuration from file or use defaults.
    
    Args:
        config_path: Optional path to config file. If None, uses default location.
        
    Returns:
        BacktestConfig instance
    """
    if config_path is None:
        config_path = get_default_config_path()
    
    return BacktestConfig.from_file(config_path)


# Convenience function for quick access
def get_config(config_path: Optional[str] = None) -> BacktestConfig:
    """Alias for load_config"""
    return load_config(config_path)
