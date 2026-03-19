"""
Dead Letter Queue for Failed Trading Events

Provides persistent storage for failed trades, signals, and orders that couldn't
be processed. Enables post-mortem analysis and potential retry of failed operations.

Features:
- Persistent storage to JSON file
- Automatic rotation when file gets too large
- Categorization by failure type
- Retry support with exponential backoff
- Statistics and reporting

Usage:
    from src.utils.dead_letter_queue import DeadLetterQueue
    
    dlq = DeadLetterQueue(storage_path="logs/dead_letter_queue")
    
    # Record a failed trade
    dlq.add_failed_trade(
        trade_data={'side': 'buy', 'price': 100.0, 'quantity': 0.1},
        error="Insufficient balance",
        error_type="execution_error"
    )
    
    # Record a failed signal
    dlq.add_failed_signal(
        signal_data={'signal_type': 'buy', 'strength': 0.8},
        error="Spread too wide",
        error_type="validation_error"
    )
    
    # Get statistics
    stats = dlq.get_statistics()
    
    # Process retryable items
    for item in dlq.get_retryable_items():
        # Try to process again
        pass
"""

import json
import logging
import os
import time
import threading
from collections import deque
from datetime import datetime
from pathlib import Path
from typing import Dict, Any, List, Optional, Callable
from dataclasses import dataclass, field, asdict
from enum import Enum


logger = logging.getLogger(__name__)


class FailureType(Enum):
    """Types of failures that can be recorded."""
    EXECUTION_ERROR = "execution_error"      # Order execution failed
    VALIDATION_ERROR = "validation_error"    # Signal/order validation failed
    NETWORK_ERROR = "network_error"          # Network/connectivity issue
    EXCHANGE_ERROR = "exchange_error"        # Exchange returned error
    TIMEOUT_ERROR = "timeout_error"          # Operation timed out
    RISK_REJECTION = "risk_rejection"        # Rejected by risk manager
    QUEUE_OVERFLOW = "queue_overflow"        # Message queue overflow
    DATA_ERROR = "data_error"                # Invalid/corrupt data
    UNKNOWN = "unknown"                      # Unknown error type


@dataclass
class DeadLetterItem:
    """A single item in the dead letter queue."""
    id: str
    timestamp: float
    category: str  # 'trade', 'signal', 'order', 'message'
    failure_type: str
    error_message: str
    data: Dict[str, Any]
    retry_count: int = 0
    max_retries: int = 3
    next_retry_time: Optional[float] = None
    is_retryable: bool = True
    metadata: Dict[str, Any] = field(default_factory=dict)
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for JSON serialization."""
        return {
            'id': self.id,
            'timestamp': self.timestamp,
            'timestamp_str': datetime.fromtimestamp(self.timestamp).isoformat(),
            'category': self.category,
            'failure_type': self.failure_type,
            'error_message': self.error_message,
            'data': self.data,
            'retry_count': self.retry_count,
            'max_retries': self.max_retries,
            'next_retry_time': self.next_retry_time,
            'is_retryable': self.is_retryable,
            'metadata': self.metadata
        }
    
    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> 'DeadLetterItem':
        """Create from dictionary."""
        return cls(
            id=d['id'],
            timestamp=d['timestamp'],
            category=d['category'],
            failure_type=d['failure_type'],
            error_message=d['error_message'],
            data=d['data'],
            retry_count=d.get('retry_count', 0),
            max_retries=d.get('max_retries', 3),
            next_retry_time=d.get('next_retry_time'),
            is_retryable=d.get('is_retryable', True),
            metadata=d.get('metadata', {})
        )


class DeadLetterQueue:
    """
    Persistent dead letter queue for failed trading events.
    
    Stores failed trades, signals, orders, and messages for later analysis
    and potential retry. Persists to disk for durability.
    """
    
    def __init__(
        self,
        storage_path: str = "logs/dead_letter_queue",
        max_items_in_memory: int = 1000,
        max_file_size_mb: float = 10.0,
        auto_persist: bool = True,
        persist_interval_seconds: float = 60.0
    ):
        """
        Initialize dead letter queue.
        
        Args:
            storage_path: Directory for DLQ files
            max_items_in_memory: Maximum items to keep in memory
            max_file_size_mb: Maximum file size before rotation
            auto_persist: Automatically persist to disk
            persist_interval_seconds: How often to persist
        """
        self.storage_path = Path(storage_path)
        self.storage_path.mkdir(parents=True, exist_ok=True)
        
        self.max_items = max_items_in_memory
        self.max_file_size = max_file_size_mb * 1024 * 1024  # Convert to bytes
        self.auto_persist = auto_persist
        self.persist_interval = persist_interval_seconds
        
        # In-memory queue
        self.items: deque = deque(maxlen=max_items_in_memory)
        self.item_counter = 0
        self.lock = threading.Lock()
        
        # Statistics
        self.stats = {
            'total_items': 0,
            'by_category': {},
            'by_failure_type': {},
            'retries_attempted': 0,
            'retries_successful': 0
        }
        
        # Current file path
        self.current_file = self._get_current_file_path()
        
        # Load existing items from disk
        self._load_from_disk()
        
        # Start background persistence thread if enabled
        self._persist_thread = None
        self._running = False
        if auto_persist:
            self._start_persistence_thread()
        
        logger.info(f"DeadLetterQueue initialized at {storage_path}, loaded {len(self.items)} items")
    
    def _get_current_file_path(self) -> Path:
        """Get the current DLQ file path."""
        date_str = datetime.now().strftime('%Y%m%d')
        return self.storage_path / f"dlq_{date_str}.json"
    
    def _load_from_disk(self):
        """Load existing items from the current DLQ file."""
        if self.current_file.exists():
            try:
                with open(self.current_file, 'r') as f:
                    data = json.load(f)
                    for item_dict in data.get('items', []):
                        item = DeadLetterItem.from_dict(item_dict)
                        self.items.append(item)
                    self.item_counter = data.get('counter', len(self.items))
                    self.stats = data.get('stats', self.stats)
                logger.info(f"Loaded {len(self.items)} items from {self.current_file}")
            except Exception as e:
                logger.error(f"Error loading DLQ from disk: {e}")
    
    def _save_to_disk(self):
        """Persist current items to disk."""
        try:
            # Check if we need to rotate
            if self.current_file.exists() and self.current_file.stat().st_size > self.max_file_size:
                self._rotate_file()
            
            # Update current file path (may change at midnight)
            new_file = self._get_current_file_path()
            if new_file != self.current_file:
                self.current_file = new_file
            
            # Save to disk
            with self.lock:
                data = {
                    'counter': self.item_counter,
                    'stats': self.stats,
                    'last_updated': datetime.now().isoformat(),
                    'items': [item.to_dict() for item in self.items]
                }
            
            with open(self.current_file, 'w') as f:
                json.dump(data, f, indent=2)
                
        except Exception as e:
            logger.error(f"Error saving DLQ to disk: {e}")
    
    def _rotate_file(self):
        """Rotate the current file when it gets too large."""
        try:
            timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
            archive_path = self.storage_path / f"dlq_archive_{timestamp}.json"
            self.current_file.rename(archive_path)
            logger.info(f"Rotated DLQ file to {archive_path}")
        except Exception as e:
            logger.error(f"Error rotating DLQ file: {e}")
    
    def _start_persistence_thread(self):
        """Start background thread for periodic persistence."""
        self._running = True
        self._persist_thread = threading.Thread(target=self._persistence_loop, daemon=True)
        self._persist_thread.start()
    
    def _persistence_loop(self):
        """Background loop for periodic persistence."""
        while self._running:
            time.sleep(self.persist_interval)
            if self._running:
                self._save_to_disk()
    
    def _generate_id(self) -> str:
        """Generate a unique item ID."""
        self.item_counter += 1
        return f"dlq_{int(time.time())}_{self.item_counter}"
    
    def _update_stats(self, category: str, failure_type: str):
        """Update statistics."""
        self.stats['total_items'] += 1
        self.stats['by_category'][category] = self.stats['by_category'].get(category, 0) + 1
        self.stats['by_failure_type'][failure_type] = self.stats['by_failure_type'].get(failure_type, 0) + 1
    
    def add_item(
        self,
        category: str,
        data: Dict[str, Any],
        error: str,
        failure_type: str = "unknown",
        is_retryable: bool = True,
        max_retries: int = 3,
        metadata: Dict[str, Any] = None
    ) -> str:
        """
        Add an item to the dead letter queue.
        
        Args:
            category: Item category (trade, signal, order, message)
            data: The data that failed to process
            error: Error message
            failure_type: Type of failure
            is_retryable: Whether this item can be retried
            max_retries: Maximum retry attempts
            metadata: Additional metadata
            
        Returns:
            Item ID
        """
        with self.lock:
            item = DeadLetterItem(
                id=self._generate_id(),
                timestamp=time.time(),
                category=category,
                failure_type=failure_type,
                error_message=error,
                data=data,
                is_retryable=is_retryable,
                max_retries=max_retries,
                metadata=metadata or {}
            )
            
            if is_retryable:
                # Set initial retry time with exponential backoff
                item.next_retry_time = time.time() + 60  # First retry after 1 minute
            
            self.items.append(item)
            self._update_stats(category, failure_type)
            
            logger.warning(
                f"DLQ: Added {category} item [{item.id}] - {failure_type}: {error[:100]}"
            )
            
            return item.id
    
    def add_failed_trade(
        self,
        trade_data: Dict[str, Any],
        error: str,
        error_type: str = "execution_error",
        is_retryable: bool = True
    ) -> str:
        """Add a failed trade to the queue."""
        return self.add_item(
            category="trade",
            data=trade_data,
            error=error,
            failure_type=error_type,
            is_retryable=is_retryable,
            metadata={'original_timestamp': trade_data.get('timestamp', time.time())}
        )
    
    def add_failed_signal(
        self,
        signal_data: Dict[str, Any],
        error: str,
        error_type: str = "validation_error"
    ) -> str:
        """Add a failed signal to the queue."""
        return self.add_item(
            category="signal",
            data=signal_data,
            error=error,
            failure_type=error_type,
            is_retryable=False  # Signals are time-sensitive, don't retry
        )
    
    def add_failed_order(
        self,
        order_data: Dict[str, Any],
        error: str,
        error_type: str = "exchange_error",
        is_retryable: bool = True
    ) -> str:
        """Add a failed order to the queue."""
        return self.add_item(
            category="order",
            data=order_data,
            error=error,
            failure_type=error_type,
            is_retryable=is_retryable
        )
    
    def add_dropped_message(
        self,
        message_data: Dict[str, Any],
        error: str = "Queue overflow"
    ) -> str:
        """Add a dropped message (from queue overflow) to the queue."""
        return self.add_item(
            category="message",
            data=message_data,
            error=error,
            failure_type="queue_overflow",
            is_retryable=False  # Messages are already stale
        )
    
    def get_retryable_items(self) -> List[DeadLetterItem]:
        """Get items that are ready for retry."""
        current_time = time.time()
        with self.lock:
            retryable = [
                item for item in self.items
                if item.is_retryable
                and item.retry_count < item.max_retries
                and (item.next_retry_time is None or item.next_retry_time <= current_time)
            ]
        return retryable
    
    def mark_retry_attempted(self, item_id: str, success: bool):
        """Mark that a retry was attempted for an item."""
        with self.lock:
            for item in self.items:
                if item.id == item_id:
                    item.retry_count += 1
                    self.stats['retries_attempted'] += 1
                    
                    if success:
                        self.stats['retries_successful'] += 1
                        item.is_retryable = False
                        item.metadata['retry_success'] = True
                        logger.info(f"DLQ: Retry successful for [{item_id}]")
                    else:
                        # Exponential backoff: 1min, 2min, 4min, 8min...
                        backoff = 60 * (2 ** item.retry_count)
                        item.next_retry_time = time.time() + backoff
                        
                        if item.retry_count >= item.max_retries:
                            item.is_retryable = False
                            item.metadata['max_retries_reached'] = True
                            logger.warning(f"DLQ: Max retries reached for [{item_id}]")
                    break
    
    def get_statistics(self) -> Dict[str, Any]:
        """Get queue statistics."""
        with self.lock:
            return {
                **self.stats,
                'items_in_memory': len(self.items),
                'retryable_items': sum(1 for i in self.items if i.is_retryable),
                'storage_path': str(self.storage_path),
                'current_file': str(self.current_file)
            }
    
    def get_recent_items(self, count: int = 20, category: str = None) -> List[Dict]:
        """Get recent items from the queue."""
        with self.lock:
            items = list(self.items)
            if category:
                items = [i for i in items if i.category == category]
            return [i.to_dict() for i in items[-count:]]
    
    def flush(self):
        """Force persist to disk."""
        self._save_to_disk()
    
    def close(self):
        """Shutdown the DLQ gracefully."""
        self._running = False
        if self._persist_thread:
            self._persist_thread.join(timeout=5)
        self._save_to_disk()
        logger.info("DeadLetterQueue closed")


# Global DLQ instance for easy access
_global_dlq: Optional[DeadLetterQueue] = None


def get_dead_letter_queue(storage_path: str = "logs/dead_letter_queue") -> DeadLetterQueue:
    """Get or create the global dead letter queue instance."""
    global _global_dlq
    if _global_dlq is None:
        _global_dlq = DeadLetterQueue(storage_path=storage_path)
    return _global_dlq
