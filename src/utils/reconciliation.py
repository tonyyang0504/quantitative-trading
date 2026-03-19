"""
Periodic Position Reconciliation

Provides scheduled position reconciliation between local state and exchange.
Detects discrepancies and optionally auto-corrects them.

Usage:
    from src.utils.reconciliation import PeriodicReconciler
    
    # Create reconciler with trading bot reference
    reconciler = PeriodicReconciler(
        trading_bot=bot,
        interval_seconds=300,  # Every 5 minutes
        auto_correct=False     # Log only, don't auto-correct
    )
    
    # Start periodic reconciliation
    await reconciler.start()
    
    # Stop when done
    await reconciler.stop()
"""

import asyncio
import logging
import time
from typing import Dict, Any, Optional, Callable, List
from dataclasses import dataclass, field
from datetime import datetime


logger = logging.getLogger(__name__)


@dataclass
class DiscrepancyRecord:
    """Record of a position discrepancy."""
    timestamp: float
    symbol: str
    local_position: float
    exchange_position: float
    difference: float
    auto_corrected: bool = False
    correction_result: str = ""
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            'timestamp': self.timestamp,
            'timestamp_str': datetime.fromtimestamp(self.timestamp).isoformat(),
            'symbol': self.symbol,
            'local_position': self.local_position,
            'exchange_position': self.exchange_position,
            'difference': self.difference,
            'auto_corrected': self.auto_corrected,
            'correction_result': self.correction_result
        }


class PeriodicReconciler:
    """
    Runs periodic position reconciliation between local state and exchange.
    
    Features:
    - Configurable interval (default 5 minutes)
    - Optional auto-correction of discrepancies
    - Discrepancy history and statistics
    - Alerting on repeated discrepancies
    """
    
    def __init__(
        self,
        reconcile_fn: Callable[[], Dict[str, Any]],
        interval_seconds: float = 300.0,
        auto_correct: bool = False,
        correction_fn: Optional[Callable[[str, float], bool]] = None,
        alert_threshold: int = 3,
        tolerance: float = 0.00001
    ):
        """
        Initialize periodic reconciler.
        
        Args:
            reconcile_fn: Function that performs reconciliation and returns result dict
            interval_seconds: How often to run reconciliation
            auto_correct: Whether to automatically correct discrepancies
            correction_fn: Function to correct discrepancy: (symbol, target_qty) -> success
            alert_threshold: Alert if discrepancy persists for this many checks
            tolerance: Tolerance for position comparison
        """
        self.reconcile_fn = reconcile_fn
        self.interval = interval_seconds
        self.auto_correct = auto_correct
        self.correction_fn = correction_fn
        self.alert_threshold = alert_threshold
        self.tolerance = tolerance
        
        # State
        self._running = False
        self._task: Optional[asyncio.Task] = None
        
        # History and statistics
        self.discrepancy_history: List[DiscrepancyRecord] = []
        self.consecutive_discrepancies: Dict[str, int] = {}  # symbol -> count
        self.stats = {
            'total_reconciliations': 0,
            'successful_reconciliations': 0,
            'discrepancies_found': 0,
            'auto_corrections_attempted': 0,
            'auto_corrections_successful': 0,
            'last_reconciliation_time': None,
            'last_discrepancy_time': None
        }
        
        logger.info(
            f"PeriodicReconciler initialized: interval={interval_seconds}s, "
            f"auto_correct={auto_correct}"
        )
    
    async def start(self):
        """Start periodic reconciliation."""
        if self._running:
            logger.warning("Reconciler already running")
            return
        
        self._running = True
        self._task = asyncio.create_task(self._reconciliation_loop())
        logger.info("Periodic reconciliation started")
    
    async def stop(self):
        """Stop periodic reconciliation."""
        self._running = False
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        logger.info("Periodic reconciliation stopped")
    
    async def _reconciliation_loop(self):
        """Main reconciliation loop."""
        while self._running:
            try:
                await self._run_reconciliation()
            except Exception as e:
                logger.error(f"Error in reconciliation loop: {e}")
            
            await asyncio.sleep(self.interval)
    
    async def _run_reconciliation(self):
        """Run a single reconciliation check."""
        try:
            self.stats['total_reconciliations'] += 1
            self.stats['last_reconciliation_time'] = time.time()
            
            # Call the reconciliation function
            result = self.reconcile_fn()
            if asyncio.iscoroutine(result):
                result = await result
            
            if result.get('status') == 'failed':
                logger.error(f"Reconciliation failed: {result.get('error', 'unknown')}")
                return
            
            discrepancies = result.get('discrepancies', [])
            
            if not discrepancies:
                self.stats['successful_reconciliations'] += 1
                # Reset consecutive counts for all symbols
                self.consecutive_discrepancies.clear()
                logger.debug("Reconciliation complete: no discrepancies")
                return
            
            # Process discrepancies
            for disc in discrepancies:
                self._handle_discrepancy(disc)
            
        except Exception as e:
            logger.error(f"Reconciliation error: {e}")
            import traceback
            traceback.print_exc()
    
    def _handle_discrepancy(self, discrepancy: Dict[str, Any]):
        """Handle a single discrepancy."""
        symbol = discrepancy.get('symbol', 'unknown')
        local_qty = discrepancy.get('local_qty', 0)
        exchange_qty = discrepancy.get('exchange_qty', 0)
        difference = discrepancy.get('difference', exchange_qty - local_qty)
        
        # Skip if within tolerance
        if abs(difference) <= self.tolerance:
            return
        
        self.stats['discrepancies_found'] += 1
        self.stats['last_discrepancy_time'] = time.time()
        
        # Track consecutive discrepancies
        self.consecutive_discrepancies[symbol] = self.consecutive_discrepancies.get(symbol, 0) + 1
        count = self.consecutive_discrepancies[symbol]
        
        # Create record
        record = DiscrepancyRecord(
            timestamp=time.time(),
            symbol=symbol,
            local_position=local_qty,
            exchange_position=exchange_qty,
            difference=difference
        )
        
        # Alert if persistent
        if count >= self.alert_threshold:
            logger.critical(
                f"🚨 PERSISTENT DISCREPANCY ({count}x): {symbol} "
                f"local={local_qty}, exchange={exchange_qty}, diff={difference}"
            )
        else:
            logger.warning(
                f"Position discrepancy ({count}/{self.alert_threshold}): {symbol} "
                f"local={local_qty}, exchange={exchange_qty}, diff={difference}"
            )
        
        # Auto-correct if enabled
        if self.auto_correct and self.correction_fn:
            self._attempt_correction(record, exchange_qty)
        
        self.discrepancy_history.append(record)
        
        # Keep history bounded
        if len(self.discrepancy_history) > 1000:
            self.discrepancy_history = self.discrepancy_history[-500:]
    
    def _attempt_correction(self, record: DiscrepancyRecord, target_qty: float):
        """Attempt to auto-correct a discrepancy."""
        self.stats['auto_corrections_attempted'] += 1
        
        try:
            success = self.correction_fn(record.symbol, target_qty)
            record.auto_corrected = True
            
            if success:
                self.stats['auto_corrections_successful'] += 1
                record.correction_result = "success"
                self.consecutive_discrepancies[record.symbol] = 0
                logger.info(f"Auto-correction successful for {record.symbol}")
            else:
                record.correction_result = "failed"
                logger.error(f"Auto-correction failed for {record.symbol}")
                
        except Exception as e:
            record.correction_result = f"error: {e}"
            logger.error(f"Auto-correction error for {record.symbol}: {e}")
    
    async def run_once(self) -> Dict[str, Any]:
        """Run reconciliation once (manual trigger)."""
        await self._run_reconciliation()
        return self.get_statistics()
    
    def get_statistics(self) -> Dict[str, Any]:
        """Get reconciliation statistics."""
        return {
            **self.stats,
            'discrepancy_history_count': len(self.discrepancy_history),
            'symbols_with_consecutive_discrepancies': dict(self.consecutive_discrepancies),
            'recent_discrepancies': [d.to_dict() for d in self.discrepancy_history[-10:]]
        }
    
    def get_discrepancy_history(self, count: int = 50) -> List[Dict]:
        """Get recent discrepancy history."""
        return [d.to_dict() for d in self.discrepancy_history[-count:]]


def create_reconciler_for_bot(trading_bot, **kwargs) -> PeriodicReconciler:
    """
    Factory function to create a reconciler for a CompositeSignalBot.

    Args:
        trading_bot: CompositeSignalBot instance with reconcile_positions() method
        **kwargs: Additional arguments for PeriodicReconciler
        
    Returns:
        Configured PeriodicReconciler
    """
    return PeriodicReconciler(
        reconcile_fn=trading_bot.reconcile_positions,
        **kwargs
    )
