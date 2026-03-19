"""
Log Cleanup Utility
Automatically clean up old log files to prevent unbounded growth.

Features:
- Delete log files older than a specified age (default: 7 days)
- Keep at most N log files per folder (default: 20)
- Delete empty log files older than 1 day
- Can be called on startup or via scheduled task
"""

import logging
from pathlib import Path
from datetime import datetime, timedelta
from typing import Optional, List, Tuple

logger = logging.getLogger(__name__)


def cleanup_old_logs(
    log_dir: Path,
    max_age_days: int = 7,
    max_files: int = 20,
    delete_empty_after_days: int = 1,
    dry_run: bool = False
) -> Tuple[int, int, int]:
    """
    Clean up old log files in a directory.
    
    Args:
        log_dir: Directory containing log files
        max_age_days: Delete files older than this many days
        max_files: Keep at most this many files (after age-based deletion)
        delete_empty_after_days: Delete empty (0-byte) files older than this many days
        dry_run: If True, only report what would be deleted without actually deleting
        
    Returns:
        Tuple of (deleted_by_age, deleted_by_count, deleted_empty)
    """
    if not log_dir.exists():
        return (0, 0, 0)
    
    now = datetime.now()
    age_cutoff = now - timedelta(days=max_age_days)
    empty_cutoff = now - timedelta(days=delete_empty_after_days)
    
    deleted_by_age = 0
    deleted_by_count = 0
    deleted_empty = 0
    
    # Get all log files sorted by modification time (newest first)
    log_files = sorted(
        log_dir.glob('*.log'),
        key=lambda f: f.stat().st_mtime,
        reverse=True
    )
    
    remaining_files: List[Path] = []
    
    for log_file in log_files:
        try:
            stat = log_file.stat()
            mtime = datetime.fromtimestamp(stat.st_mtime)
            file_size = stat.st_size
            
            # Check if file is empty and old enough to delete
            if file_size == 0 and mtime < empty_cutoff:
                if dry_run:
                    logger.info(f"[DRY RUN] Would delete empty file: {log_file.name}")
                else:
                    log_file.unlink()
                    logger.debug(f"Deleted empty log file: {log_file.name}")
                deleted_empty += 1
                continue
            
            # Check if file is too old
            if mtime < age_cutoff:
                if dry_run:
                    logger.info(f"[DRY RUN] Would delete old file ({max_age_days}+ days): {log_file.name}")
                else:
                    log_file.unlink()
                    logger.debug(f"Deleted old log file ({max_age_days}+ days): {log_file.name}")
                deleted_by_age += 1
                continue
            
            # File passes age check, keep it for now
            remaining_files.append(log_file)
            
        except OSError as e:
            logger.warning(f"Error processing {log_file}: {e}")
            continue
    
    # Enforce max_files limit (delete oldest files beyond limit)
    if len(remaining_files) > max_files:
        # remaining_files is sorted newest-first, so slice off the oldest
        files_to_delete = remaining_files[max_files:]
        for log_file in files_to_delete:
            try:
                if dry_run:
                    logger.info(f"[DRY RUN] Would delete excess file (>{max_files} files): {log_file.name}")
                else:
                    log_file.unlink()
                    logger.debug(f"Deleted excess log file (>{max_files} files): {log_file.name}")
                deleted_by_count += 1
            except OSError as e:
                logger.warning(f"Error deleting {log_file}: {e}")
    
    return (deleted_by_age, deleted_by_count, deleted_empty)


def cleanup_all_log_dirs(
    base_log_dir: Path,
    max_age_days: int = 7,
    max_files: int = 20,
    delete_empty_after_days: int = 1,
    dry_run: bool = False
) -> dict:
    """
    Clean up log files in all subdirectories of the base log directory.
    
    Args:
        base_log_dir: Base logs directory (e.g., project_root / 'logs')
        max_age_days: Delete files older than this many days
        max_files: Keep at most this many files per subfolder
        delete_empty_after_days: Delete empty files older than this many days
        dry_run: If True, only report what would be deleted
        
    Returns:
        Dict mapping subfolder names to (deleted_by_age, deleted_by_count, deleted_empty)
    """
    results = {}
    
    if not base_log_dir.exists():
        logger.info(f"Log directory does not exist: {base_log_dir}")
        return results
    
    # Process each subdirectory
    for subdir in base_log_dir.iterdir():
        if subdir.is_dir():
            deleted_age, deleted_count, deleted_empty = cleanup_old_logs(
                log_dir=subdir,
                max_age_days=max_age_days,
                max_files=max_files,
                delete_empty_after_days=delete_empty_after_days,
                dry_run=dry_run
            )
            results[subdir.name] = (deleted_age, deleted_count, deleted_empty)
            
            total = deleted_age + deleted_count + deleted_empty
            if total > 0:
                action = "Would delete" if dry_run else "Deleted"
                logger.info(
                    f"{action} {total} files from {subdir.name}/ "
                    f"(age: {deleted_age}, excess: {deleted_count}, empty: {deleted_empty})"
                )
    
    return results


def get_log_stats(base_log_dir: Path) -> dict:
    """
    Get statistics about log files in all subdirectories.
    
    Returns:
        Dict with stats for each subfolder
    """
    stats = {}
    
    if not base_log_dir.exists():
        return stats
    
    for subdir in base_log_dir.iterdir():
        if subdir.is_dir():
            log_files = list(subdir.glob('*.log'))
            if log_files:
                total_size = sum(f.stat().st_size for f in log_files)
                oldest = min(f.stat().st_mtime for f in log_files)
                newest = max(f.stat().st_mtime for f in log_files)
                empty_count = sum(1 for f in log_files if f.stat().st_size == 0)
                
                stats[subdir.name] = {
                    'file_count': len(log_files),
                    'total_size_mb': total_size / (1024 * 1024),
                    'empty_files': empty_count,
                    'oldest_file': datetime.fromtimestamp(oldest),
                    'newest_file': datetime.fromtimestamp(newest),
                }
    
    return stats
