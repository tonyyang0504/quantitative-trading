"""
HDF5 File Locking

Provides process-level file locking for safe concurrent access
to HDF5 files across multiple processes.
"""

import os
import time
import logging
import threading
from typing import Optional
from contextlib import contextmanager


logger = logging.getLogger(__name__)


# Platform-specific file locking
try:
    import msvcrt  # Windows
    PLATFORM = 'windows'
except ImportError:
    try:
        import fcntl  # Unix/Linux/Mac
        PLATFORM = 'unix'
    except ImportError:
        PLATFORM = 'none'
        logger.warning("No file locking available on this platform")


class FileLockError(Exception):
    """Exception raised when file lock cannot be acquired"""
    pass


class HDF5FileLock:
    """
    Cross-platform file locking for HDF5 files.
    
    Features:
    - Process-level locking (prevents corruption from multiple processes)
    - Read locks (shared) and write locks (exclusive)
    - Timeout support with retry logic
    - Automatic lock release on context exit
    - Thread-safe within process
    
    Usage:
        with HDF5FileLock(filepath, mode='write') as lock:
            with h5py.File(filepath, 'a') as f:
                # Safe to write
                f.create_dataset(...)
    """
    
    def __init__(
        self,
        filepath: str,
        mode: str = 'read',
        timeout: float = 30.0,
        retry_interval: float = 0.1
    ):
        """
        Initialize file lock.
        
        Args:
            filepath: Path to file to lock
            mode: 'read' for shared lock, 'write' for exclusive lock
            timeout: Maximum time to wait for lock (seconds)
            retry_interval: Time between lock attempts (seconds)
        """
        self.filepath = filepath
        self.lock_filepath = filepath + '.lock'
        self.mode = mode
        self.timeout = timeout
        self.retry_interval = retry_interval
        
        self._lock_file = None
        self._thread_lock = threading.Lock()
        self._locked = False
    
    def acquire(self) -> bool:
        """
        Acquire the file lock.
        
        Returns:
            True if lock acquired successfully
            
        Raises:
            FileLockError if lock cannot be acquired within timeout
        """
        start_time = time.time()
        
        while time.time() - start_time < self.timeout:
            try:
                with self._thread_lock:
                    if self._locked:
                        return True  # Already locked by this instance
                    
                    # Create lock file if it doesn't exist
                    if not os.path.exists(self.lock_filepath):
                        open(self.lock_filepath, 'w').close()
                    
                    # Open lock file
                    if PLATFORM == 'windows':
                        self._lock_file = open(self.lock_filepath, 'r+')
                        try:
                            if self.mode == 'write':
                                # Exclusive lock
                                msvcrt.locking(self._lock_file.fileno(), msvcrt.LK_NBLCK, 1)
                            else:
                                # Shared lock (Windows doesn't have true shared locks)
                                # Use non-blocking exclusive lock
                                msvcrt.locking(self._lock_file.fileno(), msvcrt.LK_NBLCK, 1)
                            self._locked = True
                            return True
                        except IOError:
                            self._lock_file.close()
                            self._lock_file = None
                    
                    elif PLATFORM == 'unix':
                        self._lock_file = open(self.lock_filepath, 'r+')
                        try:
                            if self.mode == 'write':
                                # Exclusive lock
                                fcntl.flock(self._lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                            else:
                                # Shared lock
                                fcntl.flock(self._lock_file.fileno(), fcntl.LOCK_SH | fcntl.LOCK_NB)
                            self._locked = True
                            return True
                        except IOError:
                            self._lock_file.close()
                            self._lock_file = None
                    
                    else:
                        # No locking available - just return True
                        self._locked = True
                        return True
                
            except Exception as e:
                logger.debug(f"Lock attempt failed: {e}")
            
            # Wait before retry
            time.sleep(self.retry_interval)
        
        raise FileLockError(
            f"Could not acquire {self.mode} lock on {self.filepath} "
            f"within {self.timeout}s timeout"
        )
    
    def release(self):
        """Release the file lock"""
        with self._thread_lock:
            if not self._locked:
                return
            
            try:
                if self._lock_file:
                    if PLATFORM == 'windows':
                        try:
                            msvcrt.locking(self._lock_file.fileno(), msvcrt.LK_UNLCK, 1)
                        except Exception:
                            pass
                    elif PLATFORM == 'unix':
                        try:
                            fcntl.flock(self._lock_file.fileno(), fcntl.LOCK_UN)
                        except Exception:
                            pass
                    
                    self._lock_file.close()
                    self._lock_file = None
                
                self._locked = False
                
            except Exception as e:
                logger.error(f"Error releasing lock: {e}")
                self._locked = False
    
    def __enter__(self):
        self.acquire()
        return self
    
    def __exit__(self, exc_type, exc_val, exc_tb):
        self.release()
        return False


class HDF5LockManager:
    """
    Manager for multiple HDF5 file locks.
    
    Provides centralized lock management with:
    - Lock caching to prevent redundant lock files
    - Automatic cleanup of stale locks
    - Statistics tracking
    """
    
    def __init__(self):
        self._locks: dict = {}
        self._lock = threading.Lock()
        self._stats = {
            'locks_acquired': 0,
            'locks_released': 0,
            'lock_timeouts': 0,
            'lock_errors': 0
        }
    
    @contextmanager
    def lock(self, filepath: str, mode: str = 'read', timeout: float = 30.0):
        """
        Context manager for file locking.
        
        Args:
            filepath: Path to HDF5 file
            mode: 'read' or 'write'
            timeout: Lock timeout in seconds
            
        Usage:
            with lock_manager.lock('data.h5', 'write'):
                with h5py.File('data.h5', 'a') as f:
                    f.create_dataset(...)
        """
        file_lock = HDF5FileLock(filepath, mode, timeout)
        
        try:
            file_lock.acquire()
            with self._lock:
                self._stats['locks_acquired'] += 1
            
            yield file_lock
            
        except FileLockError:
            with self._lock:
                self._stats['lock_timeouts'] += 1
            raise
            
        except Exception:
            with self._lock:
                self._stats['lock_errors'] += 1
            raise
            
        finally:
            file_lock.release()
            with self._lock:
                self._stats['locks_released'] += 1
    
    @contextmanager
    def read_lock(self, filepath: str, timeout: float = 30.0):
        """Acquire a read (shared) lock"""
        with self.lock(filepath, 'read', timeout) as lock:
            yield lock
    
    @contextmanager
    def write_lock(self, filepath: str, timeout: float = 30.0):
        """Acquire a write (exclusive) lock"""
        with self.lock(filepath, 'write', timeout) as lock:
            yield lock
    
    def get_stats(self) -> dict:
        """Get lock statistics"""
        with self._lock:
            return self._stats.copy()
    
    def cleanup_stale_locks(self, data_dir: str, max_age_hours: float = 24):
        """
        Remove stale lock files.
        
        Args:
            data_dir: Directory to scan
            max_age_hours: Maximum age of lock files to keep
        """
        try:
            cutoff_time = time.time() - (max_age_hours * 3600)
            removed = 0
            
            for filename in os.listdir(data_dir):
                if filename.endswith('.lock'):
                    lock_path = os.path.join(data_dir, filename)
                    try:
                        if os.path.getmtime(lock_path) < cutoff_time:
                            os.remove(lock_path)
                            removed += 1
                    except Exception:
                        pass
            
            if removed > 0:
                logger.info(f"Cleaned up {removed} stale lock files")
            
            return removed
            
        except Exception as e:
            logger.error(f"Error cleaning up stale locks: {e}")
            return 0


# Global lock manager instance
_lock_manager: Optional[HDF5LockManager] = None


def get_lock_manager() -> HDF5LockManager:
    """Get the global lock manager instance"""
    global _lock_manager
    if _lock_manager is None:
        _lock_manager = HDF5LockManager()
    return _lock_manager


@contextmanager
def hdf5_read_lock(filepath: str, timeout: float = 30.0):
    """
    Convenience function for read locking an HDF5 file.
    
    Usage:
        with hdf5_read_lock('data.h5'):
            with h5py.File('data.h5', 'r') as f:
                data = f['dataset'][:]
    """
    with get_lock_manager().read_lock(filepath, timeout):
        yield


@contextmanager
def hdf5_write_lock(filepath: str, timeout: float = 30.0):
    """
    Convenience function for write locking an HDF5 file.
    
    Usage:
        with hdf5_write_lock('data.h5'):
            with h5py.File('data.h5', 'a') as f:
                f.create_dataset('new_data', data=data)
    """
    with get_lock_manager().write_lock(filepath, timeout):
        yield


# Safe HDF5 file operations
@contextmanager
def safe_hdf5_read(filepath: str, timeout: float = 30.0):
    """
    Safe HDF5 file reading with automatic locking.
    
    Usage:
        with safe_hdf5_read('data.h5') as f:
            data = f['dataset'][:]
    """
    import h5py
    
    with hdf5_read_lock(filepath, timeout):
        with h5py.File(filepath, 'r') as f:
            yield f


@contextmanager
def safe_hdf5_write(filepath: str, timeout: float = 30.0):
    """
    Safe HDF5 file writing with automatic locking.
    
    Usage:
        with safe_hdf5_write('data.h5') as f:
            f.create_dataset('data', data=array)
    """
    import h5py
    
    with hdf5_write_lock(filepath, timeout):
        with h5py.File(filepath, 'a') as f:
            yield f
