"""
Historical Data Collection Script
Collects order book, trade, and market data for backtesting and research

This script runs continuously and collects historical data:
    - Order book snapshots (depth 20) -> HDF5 files
    - Trade data (aggregated trades via @aggTrade) -> HDF5 files
    - Market data (aggregated volume metrics) -> HDF5 files

Purpose:
    - Build historical datasets for backtesting strategies
    - Research and analysis of market microstructure
    - NOT used during live trading (live bots use real-time WebSocket directly)

IMPORTANT: Uses @aggTrade stream (not @trade) for consistency with:
    - Live trading system (composite_signal_bot.py)
    - REST API historical fetch (fetch_historical_trades.py)
    - This ensures backtesting data matches live trading data format

Data Storage:
    - Order book: data/{exchange}_{market}_order_book_{symbol}.h5
    - Trades: data/{exchange}_{market}_trades_{symbol}.h5
    - Market data: data/{exchange}_{market}_market_{symbol}.h5
    - Logs: logs/live_data_collection/historical_data_collection_YYYYMMDD_HH.log

Usage:
    # Using JSON configuration file (recommended for multiple symbols)
    python scripts/collect_historical_data.py --config config/data_collection_config.json
    
    # Single symbol (default: Binance spot)
    python scripts/collect_historical_data.py --symbol BTCUSDT
    
    # Multiple symbols
    python scripts/collect_historical_data.py --symbols BTCUSDT ETHUSDT SOLUSDT
    
    # Different exchange
    python scripts/collect_historical_data.py --symbol BTCUSDT --exchange bybit
    
    # Futures market
    python scripts/collect_historical_data.py --symbol BTCUSDT --market futures
    
    # With specific data types
    python scripts/collect_historical_data.py --symbol BTCUSDT --collect orderbook trades

JSON Configuration Format:
    Single configuration:
    {
        "exchange": "binance",
        "market": "spot",
        "symbols": ["BTCUSDT", "ETHUSDT", "SOLUSDT"],
        "collect": ["orderbook", "trades", "market"]
    }
    
    Multiple configurations:
    {
        "configurations": [
            {
                "exchange": "binance",
                "market": "spot",
                "symbols": ["BTCUSDT", "ETHUSDT"],
                "collect": ["orderbook", "trades", "market"]
            },
            {
                "exchange": "binance",
                "market": "futures",
                "symbols": ["BTCUSDT", "ETHUSDT"],
                "collect": ["orderbook", "trades"]
            }
        ]
    }
"""

import sys
from pathlib import Path

# Add project root to path
project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))

import asyncio
import logging
import signal
import time
from datetime import datetime
from typing import List, Set, Optional
from concurrent.futures import ThreadPoolExecutor

from src.data.order_book_collector import OrderBookCollector
from src.data.data_store import HighPerformanceDataStore
from src.data.trade_state_tracker import TradeStateTracker
from src.data.data_completeness_verifier import DataCompletenessVerifier
from src.utils.log_cleanup import cleanup_all_log_dirs


# Configure logging with file output
project_root = Path(__file__).parent.parent
log_dir = project_root / 'logs' / 'live_data_collection'
log_dir.mkdir(parents=True, exist_ok=True)

log_filename = f"historical_data_collection_{datetime.now().strftime('%Y%m%d_%H')}.log"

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


class HistoricalDataCollector:
    """Manages collection of historical data for backtesting"""
    
    def __init__(self, symbols: List[str], exchange: str = 'binance', 
                 market: str = 'spot', data_types: Optional[Set[str]] = None):
        """
        Initialize historical data collector
        
        Args:
            symbols: List of trading symbols (e.g., ['BTCUSDT', 'ETHUSDT'])
            exchange: Exchange name (e.g., 'binance', 'bybit', 'okx')
            market: 'spot' or 'futures'
            data_types: Set of data types to collect {'orderbook', 'trades', 'market'}
        """
        self.symbols = symbols
        self.exchange = exchange
        self.market = market
        self.data_types = data_types or {'orderbook', 'trades'}
        self.running = False
        
        # Data storage for historical data
        data_dir = project_root / 'data'
        data_dir.mkdir(exist_ok=True)
        self.data_store = HighPerformanceDataStore(
            data_dir=str(data_dir),
            buffer_size=1000,
            exchange=exchange,
            market=market
        )
        
        # Collectors
        self.orderbook_collectors = {}
        self.last_trade_time = {}  # Track last received trade time per symbol
        self.connection_health = {}  # Track connection health per symbol
        
        # State tracker for data loss prevention
        self.state_tracker = TradeStateTracker(market=market)
        
        # Data completeness verifier
        self.verifier = DataCompletenessVerifier()
        
        # Initialize tracking for all symbols
        for symbol in symbols:
            self.last_trade_time[symbol] = time.time()
            self.connection_health[symbol] = {'status': 'initializing', 'last_update': time.time()}
            
            # Log last known state
            last_state = self.state_tracker.get_last_state(symbol)
            if last_state:
                last_time = datetime.fromtimestamp(last_state['last_timestamp'])
                logger.info(f"{symbol}: Last known trade at {last_time} (ID: {last_state['last_trade_id']})")
        
        logger.info(f"HistoricalDataCollector initialized for {len(symbols)} symbols")
        logger.info(f"Exchange: {exchange}, Market: {market}, Data types: {', '.join(self.data_types)}")
        logger.info("Purpose: Historical data collection for backtesting (NOT for live trading)")
    
    def start_orderbook_collection(self):
        """Start order book data collection using OrderBookCollector"""
        if 'orderbook' not in self.data_types:
            return
        
        logger.info("Starting order book collection...")
        
        # Use ThreadPoolExecutor for order book collectors (they use websocket library)
        with ThreadPoolExecutor(max_workers=len(self.symbols)) as executor:
            for symbol in self.symbols:
                data_dir = project_root / 'data'
                collector = OrderBookCollector(
                    symbol=symbol,
                    data_dir=str(data_dir),
                    market=self.market
                )
                self.orderbook_collectors[symbol] = collector
                executor.submit(self._run_orderbook_collector, symbol, collector)
                logger.info(f"Started order book collector for {symbol}")
    
    def _run_orderbook_collector(self, symbol: str, collector: OrderBookCollector):
        """Run order book collector in thread"""
        try:
            collector.collect_order_book()
        except KeyboardInterrupt:
            logger.info(f"Order book collector for {symbol} stopped by user")
        except Exception as e:
            logger.error(f"Error in order book collector for {symbol}: {e}")
        finally:
            # Ensure buffer is flushed even on error
            try:
                collector._flush_buffer()
                logger.info(f"Flushed remaining data for {symbol}")
            except Exception as e:
                logger.error(f"Error flushing buffer for {symbol}: {e}")
    
    async def start_trade_collection(self):
        """Start trade data collection - stores directly to HDF5"""
        if 'trades' not in self.data_types:
            return
        
        logger.info("Starting trade data collection...")
        
        for symbol in self.symbols:
            # Start WebSocket connection for trades
            asyncio.create_task(self._collect_trades(symbol))
            logger.info(f"Started trade collector for {symbol}")
    
    async def _collect_trades(self, symbol: str):
        """Collect trade data via WebSocket and store to HDF5 with connection monitoring
        
        Uses @aggTrade stream for consistency with:
        - Live trading system (composite_signal_bot.py uses @aggTrade)
        - REST API historical fetch (fetch_historical_trades.py uses aggTrades)
        
        aggTrade message fields:
        - a: Aggregate trade ID
        - p: Price
        - q: Quantity (aggregated)
        - f: First trade ID in aggregate
        - l: Last trade ID in aggregate
        - T: Trade time (milliseconds)
        - m: Is buyer maker
        """
        import websockets
        import json
        
        # Format symbol for Binance WebSocket
        symbol_formatted = symbol.lower()
        
        # Use @aggTrade for consistency with live trading and REST API
        if self.market == 'spot':
            ws_url = f"wss://stream.binance.com:9443/ws/{symbol_formatted}@aggTrade"
        else:  # futures
            ws_url = f"wss://fstream.binance.com/ws/{symbol_formatted}@aggTrade"
        
        retry_count = 0
        max_retries = float('inf')  # Infinite retries for continuous collection
        backoff_delay = 2
        trade_count = 0
        
        while self.running:
            try:
                # Add ping_interval and ping_timeout to keep connection alive
                async with websockets.connect(
                    ws_url,
                    ping_interval=20,  # Send ping every 20 seconds
                    ping_timeout=10,   # Wait 10 seconds for pong
                    close_timeout=10
                ) as websocket:
                    logger.info(f"Trade WebSocket connected for {symbol} (using @aggTrade)")
                    self.connection_health[symbol] = {'status': 'connected', 'last_update': time.time()}
                    retry_count = 0  # Reset on successful connection
                    backoff_delay = 2  # Reset backoff
                    last_heartbeat_log = time.time()
                    
                    while self.running:
                        try:
                            message = await websocket.recv()
                            data = json.loads(message)
                            
                            # Use aggregate trade ID ('a') for consistency with REST API
                            trade_id = int(data['a'])
                            trade_timestamp = float(data['T']) / 1000
                            
                            # Check for gaps (data loss detection)
                            gap_info = self.state_tracker.get_gap_info(symbol, trade_id, trade_timestamp)
                            if gap_info:
                                logger.error(f"[GAP DETECTED] {symbol}:")
                                logger.error(f"   ID gap: {gap_info['id_gap']} trades")
                                logger.error(f"   Time gap: {gap_info['time_gap_seconds']:.0f}s")
                                logger.error(f"   From: {gap_info['last_timestamp']}")
                                logger.error(f"   To: {gap_info['current_timestamp']}")
                                logger.error(f"   [WARNING] BACKFILL REQUIRED - run:")
                                logger.error(f"   python scripts/fetch_historical_trades.py --symbol {symbol} --market {self.market} --start \"{gap_info['last_timestamp']}\" --end \"{gap_info['current_timestamp']}\"")
                            
                            # Store trade data directly to data_store (buffered, not yet written)
                            # Note: aggTrades are always from taker perspective
                            # side: 'sell' when m=True (buyer is maker, so taker is seller)
                            #       'buy' when m=False (seller is maker, so taker is buyer)
                            self.data_store.add_trade_data(
                                symbol=symbol,
                                timestamp=trade_timestamp,
                                side='buy' if not data['m'] else 'sell',
                                quantity=float(data['q']),
                                price=float(data['p']),
                                order_id=trade_id,  # Aggregate trade ID
                                metadata={
                                    'takerOrMaker': 'taker',  # aggTrades are always from taker perspective
                                    'first_trade_id': int(data['f']),  # First trade ID in aggregate
                                    'last_trade_id': int(data['l'])    # Last trade ID in aggregate
                                }
                            )
                            
                            # Mark as pending write (not yet confirmed to disk)
                            self.state_tracker.mark_pending_write(symbol, trade_id)
                            
                            # Update state tracker with latest trade (for gap detection)
                            # NOTE: This is updated immediately for gap detection, but persistence
                            # is only guaranteed after buffer flush confirmation
                            self.state_tracker.update(symbol, trade_id, trade_timestamp)
                            
                            # Update tracking
                            trade_count += 1
                            self.last_trade_time[symbol] = time.time()
                            self.connection_health[symbol]['last_update'] = time.time()
                            
                            # Periodic status logging with buffer health
                            if trade_count % 100 == 0:
                                pending = self.state_tracker.get_pending_count(symbol)
                                buffer_stats = self.data_store.get_buffer_stats()
                                logger.debug(f"{symbol}: {trade_count} trades collected, {pending} pending write, buffer: {buffer_stats['trades_capacity']}")
                                self.state_tracker.save()
                            
                            # Log warning if too many pending writes (indicates write lag)
                            pending_count = self.state_tracker.get_pending_count(symbol)
                            if pending_count > 1000:
                                logger.warning(f"[WARNING] {symbol}: {pending_count} trades pending write (write lag detected)")
                            
                            # Log heartbeat every 5 minutes
                            if time.time() - last_heartbeat_log > 300:
                                logger.info(f"{symbol}: Collected {trade_count} trades, connection healthy")
                                last_heartbeat_log = time.time()
                            
                        except json.JSONDecodeError:
                            logger.warning(f"Invalid JSON from trade WebSocket for {symbol}")
                            continue
                        except Exception as e:
                            logger.error(f"Error processing trade for {symbol}: {e}")
                            break
                            
            except websockets.exceptions.ConnectionClosed as e:
                retry_count += 1
                self.connection_health[symbol] = {'status': 'disconnected', 'last_update': time.time()}
                logger.warning(f"Trade WebSocket closed for {symbol}, reconnecting in {backoff_delay}s (collected {trade_count} trades)")
                await asyncio.sleep(backoff_delay)
                backoff_delay = min(backoff_delay * 2, 60)  # Exponential backoff, max 60s
            except Exception as e:
                retry_count += 1
                self.connection_health[symbol] = {'status': 'error', 'last_update': time.time()}
                logger.error(f"Trade WebSocket error for {symbol}: {type(e).__name__}: {e}")
                await asyncio.sleep(backoff_delay)
                backoff_delay = min(backoff_delay * 2, 60)
    
    async def monitor_connections(self):
        """Monitor WebSocket connections and detect stale connections"""
        logger.info("Starting connection monitoring...")
        
        while self.running:
            try:
                await asyncio.sleep(60)  # Check every minute
                
                current_time = time.time()
                for symbol in self.symbols:
                    time_since_last_trade = current_time - self.last_trade_time.get(symbol, current_time)
                    health = self.connection_health.get(symbol, {})
                    
                    # Alert if no trades received for 5 minutes (may be normal for low-volume pairs)
                    if time_since_last_trade > 300 and health.get('status') == 'connected':
                        logger.warning(f"{symbol}: No trades received for {time_since_last_trade:.0f}s (low volume or connection issue)")
                    
                    # Alert if connection unhealthy
                    if health.get('status') in ['disconnected', 'error']:
                        logger.error(f"{symbol}: Connection unhealthy - status: {health.get('status')}")
                
                # Check buffer health
                buffer_stats = self.data_store.get_buffer_stats()
                if float(buffer_stats['trades_capacity'].rstrip('%')) > 70:
                    logger.warning(f"[WARNING] System health: Trades buffer at {buffer_stats['trades_capacity']} (write lag: {buffer_stats['time_since_write']:.1f}s)")
                
                # Check for excessive pending writes
                for symbol in self.symbols:
                    pending = self.state_tracker.get_pending_count(symbol)
                    if pending > 5000:
                        logger.critical(f"[CRITICAL] {symbol}: {pending} trades pending write! Possible write failure!")
                        
            except Exception as e:
                logger.error(f"Error in connection monitoring: {e}")
                await asyncio.sleep(5)
    
    async def start_market_data_collection(self):
        """Start market data collection (aggregated metrics)"""
        if 'market' not in self.data_types:
            return
        
        logger.info("Starting market data collection...")
        
        while self.running:
            try:
                # Collect aggregated market data every minute
                for symbol in self.symbols:
                    # Store market metadata (can be expanded later)
                    self.data_store.add_market_data(
                        symbol=symbol,
                        timestamp=datetime.now().timestamp(),
                        data_type='collection_heartbeat',
                        data={'status': 'active', 'symbol': symbol}
                    )
                
                await asyncio.sleep(60)  # Update every minute
                
            except Exception as e:
                logger.error(f"Error collecting market data: {e}")
                await asyncio.sleep(5)
    
    def start(self):
        """Start all historical data collection"""
        self.running = True
        
        logger.info("=" * 60)
        logger.info("Starting Historical Data Collection")
        logger.info("Purpose: Building datasets for backtesting (NOT live trading)")
        logger.info(f"Exchange: {self.exchange}")
        logger.info(f"Symbols: {', '.join(self.symbols)}")
        logger.info(f"Market: {self.market}")
        logger.info(f"Data types: {', '.join(self.data_types)}")
        logger.info(f"Data directory: {project_root / 'data'}")
        logger.info("=" * 60)
        
        # Start order book collection in threads
        if 'orderbook' in self.data_types:
            import threading
            orderbook_thread = threading.Thread(
                target=self.start_orderbook_collection,
                daemon=True
            )
            orderbook_thread.start()
        
        # Start async collections
        async def run_async_collections():
            tasks = []
            
            if 'trades' in self.data_types:
                await self.start_trade_collection()
                # Add connection monitoring
                tasks.append(self.monitor_connections())
            
            if 'market' in self.data_types:
                tasks.append(self.start_market_data_collection())
            
            if tasks:
                await asyncio.gather(*tasks)
            else:
                # Keep running if only orderbook collection
                while self.running:
                    await asyncio.sleep(1)
        
        try:
            asyncio.run(run_async_collections())
        except KeyboardInterrupt:
            logger.info("Data collection stopped by user")
        finally:
            self.stop()
    
    def stop(self):
        """Stop all data collection and ensure no data loss"""
        logger.info("Stopping data collection...")
        self.running = False
        
        # Give WebSocket connections time to close gracefully
        time.sleep(1)
        
        # Log pending writes before flush
        logger.info("Checking pending writes...")
        for symbol in self.symbols:
            pending = self.state_tracker.get_pending_count(symbol)
            if pending > 0:
                logger.warning(f"{symbol}: {pending} trades pending write (will flush now)")
        
        # Flush order book collectors
        logger.info("Flushing order book collectors...")
        for symbol, collector in self.orderbook_collectors.items():
            try:
                collector._flush_buffer()
                logger.info(f"Flushed order book buffer for {symbol}")
            except Exception as e:
                logger.error(f"Error flushing order book buffer for {symbol}: {e}")
        
        # Emergency flush data store buffers with aggressive retry
        logger.info("Emergency flushing data store buffers...")
        buffer_stats = self.data_store.get_buffer_stats()
        logger.info(f"Buffer status: trades={buffer_stats['trades_count']}, orderbook={buffer_stats['orderbook_count']}, market={buffer_stats['market_count']}")
        
        try:
            self.data_store.flush_buffers(max_retries=10)  # Increased retries for shutdown
            logger.info("[OK] All buffers flushed successfully")
        except Exception as e:
            logger.critical(f"[CRITICAL] Error flushing data store buffers: {e}")
            logger.critical(f"Potential data loss: {buffer_stats['trades_count']} trades may be lost!")
        
        # Final state save
        logger.info("Saving final state...")
        try:
            self.state_tracker.save()
            logger.info("[OK] State saved successfully")
        except Exception as e:
            logger.error(f"Error saving final state: {e}")
        
        # Close data store
        try:
            self.data_store.close()
            logger.info("[OK] Data store closed successfully")
        except Exception as e:
            logger.error(f"Error closing data store: {e}")
        
        # Verify data completeness for all symbols
        logger.info("="*60)
        logger.info("VERIFYING DATA COMPLETENESS")
        logger.info("="*60)
        self._verify_all_data()
        
        logger.info("="*60)
        logger.info("Data collection stopped. All buffers flushed.")
        logger.info("="*60)
    
    def _verify_all_data(self):
        """Verify data completeness for all collected symbols"""
        data_dir = project_root / 'data'
        all_results = []
        
        for symbol in self.symbols:
            # Construct expected file path
            market_name = 'futures' if self.market == 'futures' else 'spot'
            filepath = data_dir / f'{self.exchange}_{market_name}_trades_{symbol}.h5'
            
            if not filepath.exists():
                logger.warning(f"{symbol}: No data file found at {filepath}")
                continue
            
            # Verify completeness
            result = self.verifier.verify_and_log(str(filepath), symbol)
            all_results.append(result)
        
        # Print summary
        if all_results:
            summary = self.verifier.get_summary(all_results)
            logger.info("-"*60)
            logger.info("VERIFICATION SUMMARY")
            logger.info("-"*60)
            logger.info(f"Total symbols verified: {summary['total_symbols']}")
            logger.info(f"Symbols complete: {summary['symbols_complete']}")
            logger.info(f"Symbols incomplete: {summary['symbols_incomplete']}")
            logger.info(f"Total unique trades: {summary['total_unique_trades']:,}")
            logger.info(f"Overall completeness: {summary['overall_completeness_pct']:.2f}%")
            
            if summary['all_complete']:
                logger.info("[OK] ALL DATA VERIFIED COMPLETE")
            else:
                logger.warning("[WARNING] SOME DATA IS INCOMPLETE - Review logs above")


def main():
    """Main entry point"""
    import argparse
    import json
    
    parser = argparse.ArgumentParser(
        description='Historical Data Collection for Backtesting',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__
    )
    
    # Config file or command line arguments
    parser.add_argument('--config', type=str,
                       help='Path to JSON configuration file')
    
    # Symbol arguments (mutually exclusive)
    symbol_group = parser.add_mutually_exclusive_group(required=False)
    symbol_group.add_argument('--symbol', type=str,
                             help='Single trading symbol (e.g., BTCUSDT)')
    symbol_group.add_argument('--symbols', nargs='+',
                             help='Multiple trading symbols (e.g., BTCUSDT ETHUSDT)')
    
    parser.add_argument('--exchange', type=str, default='binance',
                       help='Exchange name (default: binance)')
    
    parser.add_argument('--market', choices=['spot', 'futures'], default='spot',
                       help='Market type (default: spot)')
    
    parser.add_argument('--collect', nargs='+',
                       choices=['orderbook', 'trades', 'market'],
                       default=['orderbook', 'trades'],
                       help='Data types to collect (default: orderbook trades)')
    
    args = parser.parse_args()
    
    collectors = []
    
    # Load from config file if provided
    if args.config:
        config_path = Path(args.config)
        if not config_path.exists():
            logger.error(f"Config file not found: {args.config}")
            sys.exit(1)
        
        try:
            with open(config_path, 'r') as f:
                config = json.load(f)
            
            # Check if it's multiple configurations format
            if 'configurations' in config:
                logger.info(f"Loaded {len(config['configurations'])} configurations from {args.config}")
                
                for idx, cfg in enumerate(config['configurations']):
                    symbols = cfg.get('symbols', [])
                    exchange = cfg.get('exchange', 'binance')
                    market = cfg.get('market', 'spot')
                    data_types = set(cfg.get('collect', ['orderbook', 'trades']))
                    
                    if not symbols:
                        logger.error(f"Configuration {idx+1} must contain 'symbols' list")
                        sys.exit(1)
                    
                    collector = HistoricalDataCollector(
                        symbols=symbols,
                        exchange=exchange,
                        market=market,
                        data_types=data_types
                    )
                    collectors.append(collector)
                    
            else:
                # Single configuration format
                symbols = config.get('symbols', [])
                exchange = config.get('exchange', 'binance')
                market = config.get('market', 'spot')
                data_types = set(config.get('collect', ['orderbook', 'trades']))
                
                if not symbols:
                    logger.error("Config file must contain 'symbols' list")
                    sys.exit(1)
                
                logger.info(f"Loaded single configuration from {args.config}")
                
                collector = HistoricalDataCollector(
                    symbols=symbols,
                    exchange=exchange,
                    market=market,
                    data_types=data_types
                )
                collectors.append(collector)
            
        except json.JSONDecodeError as e:
            logger.error(f"Invalid JSON in config file: {e}")
            sys.exit(1)
        except Exception as e:
            logger.error(f"Error loading config file: {e}")
            sys.exit(1)
    else:
        # Use command line arguments
        if not args.symbol and not args.symbols:
            parser.error('Either --config, --symbol, or --symbols is required')
        
        symbols = [args.symbol] if args.symbol else args.symbols
        exchange = args.exchange
        market = args.market
        data_types = set(args.collect)
        
        collector = HistoricalDataCollector(
            symbols=symbols,
            exchange=exchange,
            market=market,
            data_types=data_types
        )
        collectors.append(collector)
    
    # Handle graceful shutdown
    def signal_handler(signum, frame):
        logger.info("Received shutdown signal")
        for collector in collectors:
            collector.stop()
        sys.exit(0)
    
    signal.signal(signal.SIGINT, signal_handler)
    if hasattr(signal, 'SIGTERM'):
        signal.signal(signal.SIGTERM, signal_handler)
    
    # Start all collectors
    if len(collectors) == 1:
        # Single collector - run directly
        collectors[0].start()
    else:
        # Multiple collectors - run in parallel threads
        import threading
        
        logger.info("="*60)
        logger.info(f"Starting {len(collectors)} parallel data collectors")
        logger.info("="*60)
        
        threads = []
        for idx, collector in enumerate(collectors):
            thread = threading.Thread(
                target=collector.start,
                name=f"Collector-{idx+1}",
                daemon=False
            )
            threads.append(thread)
            thread.start()
            logger.info(f"Started collector thread {idx+1}/{len(collectors)}")
        
        # Wait for all threads
        try:
            for thread in threads:
                thread.join()
        except KeyboardInterrupt:
            logger.info("Stopping all collectors...")
            for collector in collectors:
                collector.stop()


if __name__ == '__main__':
    # Fix Windows event loop policy for aiohttp
    if sys.platform == 'win32':
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    
    main()
