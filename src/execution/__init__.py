"""
Execution Layer Module
Handles order execution, trading bots, and market interface
"""

from .composite_signal_bot import (
    CompositeSignalBot,
    create_composite_signal_bot
)
# Re-export CompositeSignal from strategy for backward compatibility
from ..strategy.composite_signal_engine import CompositeSignal

__all__ = [
    'CompositeSignalBot',
    'CompositeSignal',
    'create_composite_signal_bot',
]
