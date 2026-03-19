#!/usr/bin/env python3
"""
Unified Data Collection Launcher

Start any combination of data collectors:
- Realtime trades (WebSocket)
- Historical trades (REST API backfill)
- Realtime orderbook (WebSocket)

Usage:
    # Start all collectors
    python scripts/collect_data.py --all --config config/collect_config.json

    # Start specific collectors
    python scripts/collect_data.py --realtime-trades --realtime-orderbook --config config/collect_config.json

    # Start only trade collectors
    python scripts/collect_data.py --realtime-trades --historical-trades --config config/collect_config.json

    # Quick start with symbols (no config file needed)
    python scripts/collect_data.py --realtime-trades --symbols BTCUSDT,ETHUSDT --hours 24

    # List available collectors
    python scripts/collect_data.py --list
"""

import argparse
import json
import logging
import signal
import subprocess
import sys
import threading
import time
import traceback
from datetime import datetime
from pathlib import Path
from typing import List, Dict, Optional

# Project root
project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))

from src.utils.log_cleanup import cleanup_all_log_dirs

# Configure logging with file output
log_dir = project_root / 'logs' / 'data_collection'
log_dir.mkdir(parents=True, exist_ok=True)

log_filename = f"data_collection_{datetime.now().strftime('%Y%m%d_%H')}.log"

# Create logger for this module
logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

# Remove any existing handlers to avoid duplicates
logger.handlers.clear()

# Create formatters and handlers
formatter = logging.Formatter('%(asctime)s - %(levelname)s - %(message)s')

# File handler
file_handler = logging.FileHandler(log_dir / log_filename)
file_handler.setLevel(logging.INFO)
file_handler.setFormatter(formatter)

# Console handler
console_handler = logging.StreamHandler()
console_handler.setLevel(logging.INFO)
console_handler.setFormatter(formatter)

# Add handlers to logger
logger.addHandler(file_handler)
logger.addHandler(console_handler)

# Prevent propagation to root logger (avoids duplicate logs)
logger.propagate = False

# Clean up old log files on startup (max 7 days, max 20 files per folder)
cleanup_all_log_dirs(project_root / 'logs', max_age_days=7, max_files=20)


# Collector configurations
COLLECTORS = {
    'realtime-trades': {
        'script': 'collect_realtime_trades.py',
        'description': 'Real-time trade collection via WebSocket',
        'default_config': 'collect_realtime_trades_config.json'
    },
    'historical-trades': {
        'script': 'collect_historical_trades.py',
        'description': 'Historical trade collection via REST API',
        'default_config': 'collect_historical_trades_config.json'
    },
    'realtime-orderbook': {
        'script': 'collect_realtime_orderbook.py',
        'description': 'Real-time orderbook collection via WebSocket',
        'default_config': 'collect_realtime_orderbook_config.json'
    }
}


def list_collectors():
    """Display available collectors"""
    print("\n" + "=" * 60)
    print("AVAILABLE DATA COLLECTORS")
    print("=" * 60)
    for name, info in COLLECTORS.items():
        print(f"\n  --{name}")
        print(f"      Script: {info['script']}")
        print(f"      Description: {info['description']}")
    print("\n" + "=" * 60)
    print("\nUsage Examples:")
    print("  python scripts/collect_data.py --all --config config/collect_config.json")
    print("  python scripts/collect_data.py --realtime-trades --realtime-orderbook --symbols BTCUSDT,ETHUSDT")
    print("  python scripts/collect_data.py --realtime-trades --hours 24 --symbols BTCUSDT")
    print("=" * 60 + "\n")


def generate_quick_config(symbols: List[str], hours: float, market: str = 'futures') -> Dict:
    """Generate a quick config for ad-hoc collection"""
    tasks = []
    for symbol in symbols:
        task = {
            'symbol': symbol.upper(),
            'market': market,
            'continuous': hours <= 0,
        }
        if hours > 0:
            task['hours'] = hours
        tasks.append(task)
    
    return {
        'settings': {
            'rotation': 'daily',
            'parallel': True
        },
        'tasks': tasks
    }


def run_collector_process(collector_name: str, config_file: Optional[str], extra_args: List[str]):
    """Run a single collector in a subprocess"""
    collector_info = COLLECTORS[collector_name]
    script_path = project_root / 'scripts' / collector_info['script']
    
    cmd = [sys.executable, str(script_path)]
    
    if config_file:
        cmd.extend(['--config', config_file])
    
    cmd.extend(extra_args)
    
    logger.info(f"[{collector_name}] Starting: {' '.join(cmd)}")
    
    try:
        process = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1
        )
        
        # Stream output
        stdout = process.stdout
        if stdout is not None:
            for line in stdout:
                print(f"[{collector_name}] {line}", end='')
        
        process.wait()
        logger.info(f"[{collector_name}] Finished with code {process.returncode}")
        return process.returncode
        
    except Exception as e:
        logger.error(f"[{collector_name}] Error: {e}")
        return 1


class CollectorManager:
    """Manages multiple data collectors running in parallel"""
    
    def __init__(self):
        self.processes: Dict[str, subprocess.Popen] = {}
        
    def start_collector(self, collector_name: str, config_file: Optional[str] = None, 
                       extra_args: Optional[List[str]] = None) -> subprocess.Popen:
        """Start a collector subprocess"""
        collector_info = COLLECTORS[collector_name]
        script_path = project_root / 'scripts' / collector_info['script']
        
        cmd = [sys.executable, str(script_path)]
        
        if config_file:
            cmd.extend(['--config', config_file])
        
        if extra_args:
            cmd.extend(extra_args)
        
        logger.info(f"[{collector_name}] Starting: {' '.join(cmd)}")
        
        process = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1
        )
        
        self.processes[collector_name] = process
        return process
    
    def stop_all(self):
        """Stop all running collectors"""
        logger.info("Stopping all collectors...")
        
        for name, process in self.processes.items():
            if process.poll() is None:  # Still running
                logger.info(f"[{name}] Sending SIGTERM...")
                process.terminate()
        
        # Wait for graceful shutdown
        time.sleep(2)
        
        for name, process in self.processes.items():
            if process.poll() is None:  # Still running
                logger.warning(f"[{name}] Force killing...")
                process.kill()
        
        logger.info("All collectors stopped")
    
    def monitor_output(self):
        """Monitor and print output from all collectors"""
        def read_output(name: str, process: subprocess.Popen):
            try:
                stdout = process.stdout
                if stdout is not None:
                    for line in stdout:
                        print(f"[{name}] {line}", end='')
            except:
                pass
        
        threads = []
        for name, process in self.processes.items():
            t = threading.Thread(target=read_output, args=(name, process), daemon=True)
            t.start()
            threads.append(t)
        
        return threads
    
    def wait_all(self):
        """Wait for all collectors to finish"""
        for name, process in self.processes.items():
            process.wait()
            logger.info(f"[{name}] Finished with code {process.returncode}")


def create_temp_config(symbols: List[str], hours: float, market: str) -> str:
    """Create a temporary config file for quick start"""
    config = generate_quick_config(symbols, hours, market)
    
    temp_config_path = project_root / 'config' / '.temp_collect_config.json'
    temp_config_path.parent.mkdir(exist_ok=True)
    
    with open(temp_config_path, 'w') as f:
        json.dump(config, f, indent=2)
    
    return str(temp_config_path)


def main():
    parser = argparse.ArgumentParser(
        description='Unified Data Collection Launcher',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Start all collectors with config
  python scripts/collect_data.py --all --config config/collect_config.json

  # Start specific collectors
  python scripts/collect_data.py --realtime-trades --realtime-orderbook -c config/my_config.json

  # Quick start without config file
  python scripts/collect_data.py --realtime-trades --symbols BTCUSDT,ETHUSDT --hours 24

  # Continuous collection
  python scripts/collect_data.py --realtime-trades --realtime-orderbook --symbols BTCUSDT --continuous

  # List available collectors
  python scripts/collect_data.py --list
        """
    )
    
    # Collector selection
    parser.add_argument('--all', action='store_true', help='Start all collectors')
    parser.add_argument('--realtime-trades', '-rt', action='store_true', help='Start realtime trade collector')
    parser.add_argument('--historical-trades', '-ht', action='store_true', help='Start historical trade collector')
    parser.add_argument('--realtime-orderbook', '-ro', action='store_true', help='Start realtime orderbook collector')
    
    # Config options
    parser.add_argument('--config', '-c', help='Path to unified config file')
    parser.add_argument('--config-dir', help='Directory containing individual collector configs')
    
    # Quick start options (no config file needed)
    parser.add_argument('--symbols', '-s', help='Comma-separated symbols (e.g., BTCUSDT,ETHUSDT)')
    parser.add_argument('--hours', type=float, default=0, help='Collection duration in hours (0 = continuous)')
    parser.add_argument('--continuous', action='store_true', help='Run continuously')
    parser.add_argument('--market', default='futures', choices=['spot', 'futures'], help='Market type')
    
    # Execution options
    parser.add_argument('--sequential', action='store_true', help='Run collectors sequentially instead of parallel')
    parser.add_argument('--list', action='store_true', help='List available collectors')
    
    # Pass-through arguments for individual collectors
    parser.add_argument('--resume', action='store_true', help='Resume from existing data files')
    parser.add_argument('--verify', action='store_true', help='Verify data completeness')
    parser.add_argument('--parallel', action='store_true', help='Run symbols in parallel within each collector')
    
    # Proxy arguments (passed through to individual collectors)
    parser.add_argument('--proxy-enabled', action='store_true',
                       help='Enable proxy for connections')
    parser.add_argument('--http-proxy', type=str, default='',
                       help='HTTP/HTTPS proxy URL (e.g., http://user:pass@host:port)')
    parser.add_argument('--socks-proxy', type=str, default='',
                       help='SOCKS5 proxy URL for WebSocket (e.g., socks5://user:pass@host:port)')
    
    args = parser.parse_args()
    
    # List collectors
    if args.list:
        list_collectors()
        return 0
    
    # Determine which collectors to start
    selected_collectors = []
    if args.all:
        selected_collectors = list(COLLECTORS.keys())
    else:
        if args.realtime_trades:
            selected_collectors.append('realtime-trades')
        if args.historical_trades:
            selected_collectors.append('historical-trades')
        if args.realtime_orderbook:
            selected_collectors.append('realtime-orderbook')
    
    if not selected_collectors:
        parser.print_help()
        print("\n❌ Error: No collectors selected. Use --all or specify collectors.")
        return 1
    
    # Determine config source
    config_file = args.config
    
    # If quick start options provided, create temp config
    if args.symbols and not config_file:
        symbols = [s.strip() for s in args.symbols.split(',')]
        hours = 0 if args.continuous else args.hours
        config_file = create_temp_config(symbols, hours, args.market)
        logger.info(f"Created temporary config: {config_file}")
    
    if not config_file and not args.config_dir:
        print("\n❌ Error: No config provided. Use --config, --config-dir, or --symbols")
        return 1
    
    # Read parallel setting from config file if not specified via CLI
    parallel_symbols = args.parallel
    if config_file and not args.parallel:
        try:
            with open(config_file, 'r') as f:
                config_data = json.load(f)
                settings = config_data.get('settings', {})
                parallel_symbols = settings.get('parallel', False)
                if parallel_symbols:
                    logger.info("Parallel mode enabled from config file")
        except Exception as e:
            logger.warning(f"Could not read parallel setting from config: {e}")
    
    # Build extra args to pass to collectors
    extra_args = []
    if args.resume:
        extra_args.append('--resume')
    if args.verify:
        extra_args.append('--verify')
    if parallel_symbols:
        extra_args.append('--parallel')
    
    # Add proxy arguments if specified
    if args.proxy_enabled:
        extra_args.append('--proxy-enabled')
    if args.http_proxy:
        extra_args.extend(['--http-proxy', args.http_proxy])
    if args.socks_proxy:
        extra_args.extend(['--socks-proxy', args.socks_proxy])
    
    # Display startup info
    print("\n" + "=" * 60)
    print("DATA COLLECTION LAUNCHER")
    print("=" * 60)
    print(f"  Collectors: {', '.join(selected_collectors)}")
    print(f"  Config: {config_file or args.config_dir}")
    print(f"  Collector mode: {'Sequential' if args.sequential else 'Parallel'}")
    print(f"  Symbol mode: {'Parallel' if parallel_symbols else 'Sequential'}")
    print(f"  Extra args: {extra_args or 'None'}")
    print("=" * 60 + "\n")
    
    # Create manager
    manager = CollectorManager()
    
    # Setup signal handlers
    def signal_handler(signum, frame):
        print("\n")
        logger.warning("Shutdown signal received...")
        manager.stop_all()
        sys.exit(0)
    
    signal.signal(signal.SIGINT, signal_handler)
    if hasattr(signal, 'SIGTERM'):
        signal.signal(signal.SIGTERM, signal_handler)
    
    try:
        if args.sequential:
            # Run collectors one by one
            for collector_name in selected_collectors:
                logger.info(f"\n{'='*40}")
                logger.info(f"Starting {collector_name}...")
                logger.info(f"{'='*40}")
                
                collector_config = config_file
                if args.config_dir:
                    collector_config = str(Path(args.config_dir) / COLLECTORS[collector_name]['default_config'])
                
                return_code = run_collector_process(collector_name, collector_config, extra_args)
                
                if return_code != 0:
                    logger.error(f"{collector_name} failed with code {return_code}")
        else:
            # Run collectors in parallel
            for collector_name in selected_collectors:
                collector_config = config_file
                if args.config_dir:
                    collector_config = str(Path(args.config_dir) / COLLECTORS[collector_name]['default_config'])
                
                manager.start_collector(collector_name, collector_config, extra_args)
            
            # Monitor output from all collectors (daemon threads, no need to track)
            manager.monitor_output()
            
            # Wait for all to finish
            manager.wait_all()
    
    except KeyboardInterrupt:
        logger.warning("Interrupted by user")
        manager.stop_all()
    
    except Exception as e:
        logger.error(f"Error: {e}")
        traceback.print_exc()
        manager.stop_all()
        return 1
    
    logger.info("Data collection completed")
    return 0


if __name__ == '__main__':
    sys.exit(main())
