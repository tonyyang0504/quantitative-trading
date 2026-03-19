"""
Configuration Manager
Centralized configuration management for the trading system
"""

import json
import os
from typing import Dict, Any, Optional


class ConfigManager:
    """Manages system configuration with validation and defaults"""
    
    def __init__(self, config_path: Optional[str] = None):
        self.config_path = config_path or os.path.join('config', 'default_config.json')
        self.config: Dict[str, Any] = {}
        self.load()
    
    def load(self) -> Dict[str, Any]:
        """Load configuration from file or create default"""
        try:
            with open(self.config_path, 'r') as f:
                self.config = json.load(f)
        except FileNotFoundError:
            self.config = self.get_default_config()
            self.save()
        return self.config
    
    def save(self, config: Optional[Dict[str, Any]] = None):
        """Save configuration to file"""
        if config:
            self.config = config
        
        os.makedirs(os.path.dirname(self.config_path), exist_ok=True)
        with open(self.config_path, 'w') as f:
            json.dump(self.config, f, indent=2)
    
    def get(self, key: str, default: Any = None) -> Any:
        """Get configuration value with dot notation support"""
        keys = key.split('.')
        value = self.config
        for k in keys:
            if isinstance(value, dict):
                value = value.get(k, default)
            else:
                return default
        return value
    
    def set(self, key: str, value: Any):
        """Set configuration value with dot notation support"""
        keys = key.split('.')
        config = self.config
        for k in keys[:-1]:
            if k not in config:
                config[k] = {}
            config = config[k]
        config[keys[-1]] = value
    
    @staticmethod
    def get_default_config() -> Dict[str, Any]:
        """Get default configuration"""
        return {
            "system": {
                "name": "HFT Trading System",
                "version": "1.0.0",
                "environment": "testnet"
            },
            "trading": {
                "symbol": "BTC/USDT",
                "exchange": "binance",
                "testnet": True,
                "base_order_size": 0.001,
                "max_position_size": 0.01,
                "min_order_size": 0.0001
            },
            "volume_analysis": {
                "lookback_periods": 200,
                "volume_signal_weight": 0.3,
                "volume_confirmation_weight": 0.4,
                "min_volume_confidence": 0.2,
                "volume_breakout_multiplier": 1.5,
                "signal_combination_method": "weighted_average",
                "large_trade_threshold": 0.1,
                "volume_surge_threshold": 2.0,
                "imbalance_threshold": 0.3,
                "institutional_threshold": 5.0
            },
            "risk_management": {
                "initial_capital": 10000.0,
                "max_daily_loss": 100.0,
                "max_position_value": 1000.0,
                "stop_loss_percentage": 0.02,
                "take_profit_percentage": 0.04,
                "max_drawdown_percentage": 0.1,
                "position_sizing_method": "volatility_adjusted",
                "target_volatility": 0.15,
                "max_leverage": 1.0,
                "volatility_interval_seconds": 0.1,
                "price_history_length": 3000,
                "max_position_size_pct": 0.15,
                "max_total_exposure_pct": 0.6,
                "max_daily_loss_pct": 0.05,
                "max_var_pct": 0.03,
                "min_volatility": 0.05,
                "max_volatility": 0.50,
                "trailing_stop_pct": 0.015,
                "circuit_breaker_loss_pct": 0.08,
                "circuit_breaker_duration": 300,
                "max_orders_per_minute": 20
            },
            "data_storage": {
                "hdf5_file": "data/trading_data.h5",
                "buffer_size": 1000,
                "compression": "zstd",
                "store_raw_trades": True,
                "store_volume_bars": True,
                "store_signals": True
            },
            "logging": {
                "level": "INFO",
                "log_file": "logs/trading_system.log",
                "log_trades": True,
                "log_signals": True,
                "log_performance": True
            }
        }


def load_config(config_path: Optional[str] = None) -> Dict[str, Any]:
    """Load configuration from file"""
    manager = ConfigManager(config_path)
    return manager.config


def save_config(config: Dict[str, Any], config_path: Optional[str] = None):
    """Save configuration to file"""
    manager = ConfigManager(config_path)
    manager.save(config)
