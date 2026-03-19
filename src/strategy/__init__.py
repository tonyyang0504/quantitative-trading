"""
Strategy Layer Module

Contains the shared signal combination and trade decision logic used by both
the backtesting strategy and the live execution bot.
"""

from .composite_signal_engine import CompositeSignalEngine, CompositeSignal
from .config import CompositeStrategyConfig

__all__ = [
    'CompositeSignalEngine',
    'CompositeSignal',
    'CompositeStrategyConfig',
]
