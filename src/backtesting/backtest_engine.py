"""
Backtest Engine

Event-driven backtesting engine for trading strategies with realistic
simulation of order execution, slippage, and fees.
"""

import numpy as np
import pandas as pd
import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Callable, Any, Tuple
from datetime import datetime
from enum import Enum


logger = logging.getLogger(__name__)


class OrderType(Enum):
    MARKET = "market"
    LIMIT = "limit"
    STOP = "stop"
    STOP_LIMIT = "stop_limit"


class OrderSide(Enum):
    BUY = "buy"
    SELL = "sell"


class OrderStatus(Enum):
    PENDING = "pending"
    FILLED = "filled"
    PARTIALLY_FILLED = "partially_filled"
    CANCELLED = "cancelled"
    REJECTED = "rejected"


class PositionSide(Enum):
    LONG = "long"
    SHORT = "short"
    FLAT = "flat"


@dataclass
class Order:
    """Trading order"""
    order_id: str
    symbol: str
    side: OrderSide
    order_type: OrderType
    quantity: float
    price: Optional[float] = None  # For limit orders
    stop_price: Optional[float] = None  # For stop orders
    timestamp: float = 0.0
    status: OrderStatus = OrderStatus.PENDING
    filled_quantity: float = 0.0
    filled_price: float = 0.0
    commission: float = 0.0
    slippage: float = 0.0
    metadata: Dict = field(default_factory=dict)


@dataclass
class Position:
    """Trading position"""
    symbol: str
    side: PositionSide = PositionSide.FLAT
    quantity: float = 0.0
    entry_price: float = 0.0
    entry_time: float = 0.0
    unrealized_pnl: float = 0.0
    realized_pnl: float = 0.0
    commission_paid: float = 0.0
    
    def update_unrealized_pnl(self, current_price: float):
        """Update unrealized P&L based on current price"""
        if self.side == PositionSide.LONG:
            self.unrealized_pnl = (current_price - self.entry_price) * self.quantity
        elif self.side == PositionSide.SHORT:
            self.unrealized_pnl = (self.entry_price - current_price) * self.quantity
        else:
            self.unrealized_pnl = 0.0


@dataclass
class Trade:
    """Executed trade record"""
    trade_id: str
    order_id: str
    symbol: str
    side: OrderSide
    quantity: float
    price: float
    timestamp: float
    commission: float
    slippage: float
    pnl: float = 0.0  # Realized P&L for closing trades


@dataclass
class BacktestConfig:
    """Backtesting configuration"""
    initial_capital: float = 100000.0
    commission_rate: float = 0.001  # 0.1% (10 bps) - matches FeesConfig.taker_fee_rate
    slippage_rate: float = 0.0001  # 0.01% (1 bp)
    max_position_size: float = 1.0  # Maximum position as fraction of capital
    leverage: float = 1.0  # Leverage multiplier
    margin_call_threshold: float = 0.1  # 10% of capital
    
    # Execution settings
    fill_at_touch: bool = True  # Fill limit orders when price touches
    partial_fills: bool = False  # Allow partial fills
    market_impact: float = 0.0  # Market impact factor
    
    # Risk settings
    max_drawdown_pct: float = 0.20  # 20% max drawdown before stopping
    daily_loss_limit: float = 0.05  # 5% daily loss limit
    
    def to_dict(self) -> Dict:
        return {
            'initial_capital': self.initial_capital,
            'commission_rate': self.commission_rate,
            'slippage_rate': self.slippage_rate,
            'max_position_size': self.max_position_size,
            'leverage': self.leverage
        }


@dataclass
class BacktestResult:
    """Results from a backtest run"""
    config: BacktestConfig
    start_time: datetime
    end_time: datetime
    
    # Performance metrics
    total_return: float = 0.0
    total_return_pct: float = 0.0
    annualized_return: float = 0.0
    sharpe_ratio: float = 0.0
    sortino_ratio: float = 0.0
    max_drawdown: float = 0.0
    max_drawdown_pct: float = 0.0
    calmar_ratio: float = 0.0
    
    # Trade statistics
    total_trades: int = 0
    winning_trades: int = 0
    losing_trades: int = 0
    win_rate: float = 0.0
    avg_win: float = 0.0
    avg_loss: float = 0.0
    profit_factor: float = 0.0
    avg_trade_duration: float = 0.0
    
    # Cost analysis
    total_commission: float = 0.0
    total_slippage: float = 0.0
    
    # Equity curve
    equity_curve: pd.DataFrame = None
    trades: List[Trade] = field(default_factory=list)
    orders: List[Order] = field(default_factory=list)
    
    def to_dict(self) -> Dict:
        return {
            'config': self.config.to_dict(),
            'start_time': self.start_time.isoformat() if self.start_time else None,
            'end_time': self.end_time.isoformat() if self.end_time else None,
            'total_return': self.total_return,
            'total_return_pct': self.total_return_pct,
            'annualized_return': self.annualized_return,
            'sharpe_ratio': self.sharpe_ratio,
            'sortino_ratio': self.sortino_ratio,
            'max_drawdown': self.max_drawdown,
            'max_drawdown_pct': self.max_drawdown_pct,
            'calmar_ratio': self.calmar_ratio,
            'total_trades': self.total_trades,
            'winning_trades': self.winning_trades,
            'losing_trades': self.losing_trades,
            'win_rate': self.win_rate,
            'avg_win': self.avg_win,
            'avg_loss': self.avg_loss,
            'profit_factor': self.profit_factor,
            'total_commission': self.total_commission,
            'total_slippage': self.total_slippage
        }
    
    def summary(self) -> str:
        """Generate human-readable summary"""
        lines = [
            "=" * 60,
            "BACKTEST RESULTS",
            "=" * 60,
            f"Period: {self.start_time} to {self.end_time}",
            "",
            "PERFORMANCE:",
            f"  Total Return: ${self.total_return:,.2f} ({self.total_return_pct:.2f}%)",
            f"  Annualized Return: {self.annualized_return:.2f}%",
            f"  Sharpe Ratio: {self.sharpe_ratio:.3f}",
            f"  Sortino Ratio: {self.sortino_ratio:.3f}",
            f"  Max Drawdown: ${self.max_drawdown:,.2f} ({self.max_drawdown_pct:.2f}%)",
            f"  Calmar Ratio: {self.calmar_ratio:.3f}",
            "",
            "TRADES:",
            f"  Total Trades: {self.total_trades}",
            f"  Win Rate: {self.win_rate:.2f}%",
            f"  Avg Win: ${self.avg_win:,.2f}",
            f"  Avg Loss: ${self.avg_loss:,.2f}",
            f"  Profit Factor: {self.profit_factor:.3f}",
            "",
            "COSTS:",
            f"  Total Commission: ${self.total_commission:,.2f}",
            f"  Total Slippage: ${self.total_slippage:,.2f}",
            "=" * 60
        ]
        return "\n".join(lines)


class TradingStrategy(ABC):
    """
    Abstract base class for trading strategies.
    
    Subclass this to implement custom trading strategies for backtesting.
    """
    
    @abstractmethod
    def on_trade(
        self,
        timestamp: float,
        price: float,
        quantity: float,
        side: str,
        position: Optional['Position']
    ) -> Optional[Dict]:
        """
        Process a trade event and generate trading signals.
        
        Args:
            timestamp: Unix timestamp of the trade
            price: Trade price
            quantity: Trade quantity
            side: Trade side ('buy' or 'sell')
            position: Current position, if any
            
        Returns:
            Optional dict with trading signal:
            - {'action': 'open', 'side': 'long'/'short', 'size': float, 'reason': str}
            - {'action': 'close', 'reason': str}
            - None for no action
        """
        pass
    
    def on_orderbook(
        self,
        timestamp: float,
        bids: List[List[float]],
        asks: List[List[float]],
        position: Optional['Position']
    ) -> Optional[Dict]:
        """
        Process an orderbook update and generate trading signals.
        
        Override this method if your strategy uses orderbook data.
        
        Args:
            timestamp: Unix timestamp
            bids: List of [price, quantity] for bid levels
            asks: List of [price, quantity] for ask levels
            position: Current position, if any
            
        Returns:
            Optional dict with trading signal
        """
        return None
    
    def reset(self) -> None:
        """Reset strategy state. Override if needed."""
        pass


class BacktestEngine:
    """
    Event-driven backtesting engine.
    
    Simulates trading with realistic execution, fees, and slippage.
    Supports multiple strategies and symbols.
    """
    
    def __init__(self, config: BacktestConfig = None):
        """
        Initialize backtest engine.
        
        Args:
            config: Backtest configuration
        """
        self.config = config or BacktestConfig()
        
        # State
        self.cash = self.config.initial_capital
        self.positions: Dict[str, Position] = {}
        self.pending_orders: List[Order] = []
        self.filled_orders: List[Order] = []
        self.trades: List[Trade] = []
        
        # Tracking
        self.equity_history: List[Tuple[float, float]] = []  # (timestamp, equity)
        self.current_timestamp: float = 0.0
        self.order_id_counter: int = 0
        self.trade_id_counter: int = 0
        
        # Strategy callback
        self.strategy_fn: Optional[Callable] = None
        
        # Current market data
        self.current_prices: Dict[str, float] = {}
        self.current_data: Dict[str, Any] = {}
    
    def reset(self):
        """Reset engine state"""
        self.cash = self.config.initial_capital
        self.positions.clear()
        self.pending_orders.clear()
        self.filled_orders.clear()
        self.trades.clear()
        self.equity_history.clear()
        self.current_timestamp = 0.0
        self.order_id_counter = 0
        self.trade_id_counter = 0
        self.current_prices.clear()
        self.current_data.clear()
    
    def get_equity(self) -> float:
        """
        Calculate total equity (cash + positions).
        
        For LONG positions: equity = cash + position_value + unrealized_pnl
            - position_value = quantity * entry_price (capital tied up)
            - unrealized_pnl = (current_price - entry_price) * quantity
            
        For SHORT positions: equity = cash + unrealized_pnl
            - Cash was already increased when opening the short (received proceeds)
            - unrealized_pnl = (entry_price - current_price) * quantity
            - Note: In a real margin account, we'd also track margin requirements
        """
        equity = self.cash
        for symbol, pos in self.positions.items():
            if pos.side != PositionSide.FLAT:
                current_price = self.current_prices.get(symbol, pos.entry_price)
                pos.update_unrealized_pnl(current_price)
                equity += pos.unrealized_pnl
                if pos.side == PositionSide.LONG:
                    # Long position: capital is tied up in the position
                    equity += pos.quantity * pos.entry_price
                # For SHORT: cash already reflects the proceeds from short sale,
                # and unrealized_pnl is already added above
        return equity
    
    def get_position(self, symbol: str) -> Position:
        """Get position for a symbol"""
        if symbol not in self.positions:
            self.positions[symbol] = Position(symbol=symbol)
        return self.positions[symbol]
    
    def submit_order(
        self,
        symbol: str,
        side: OrderSide,
        quantity: float,
        order_type: OrderType = OrderType.MARKET,
        price: Optional[float] = None,
        stop_price: Optional[float] = None,
        metadata: Dict = None
    ) -> Order:
        """
        Submit a trading order.
        
        Args:
            symbol: Trading symbol
            side: Order side (buy/sell)
            quantity: Order quantity
            order_type: Order type
            price: Limit price (for limit orders)
            stop_price: Stop price (for stop orders)
            metadata: Additional order metadata
            
        Returns:
            Order object
        """
        self.order_id_counter += 1
        order = Order(
            order_id=f"order_{self.order_id_counter}",
            symbol=symbol,
            side=side,
            order_type=order_type,
            quantity=quantity,
            price=price,
            stop_price=stop_price,
            timestamp=self.current_timestamp,
            metadata=metadata or {}
        )
        
        self.pending_orders.append(order)
        return order
    
    def cancel_order(self, order_id: str) -> bool:
        """Cancel a pending order"""
        for order in self.pending_orders:
            if order.order_id == order_id and order.status == OrderStatus.PENDING:
                order.status = OrderStatus.CANCELLED
                self.pending_orders.remove(order)
                return True
        return False
    
    def cancel_all_orders(self, symbol: Optional[str] = None):
        """Cancel all pending orders, optionally for a specific symbol"""
        to_cancel = []
        for order in self.pending_orders:
            if symbol is None or order.symbol == symbol:
                if order.status == OrderStatus.PENDING:
                    to_cancel.append(order)
        
        for order in to_cancel:
            order.status = OrderStatus.CANCELLED
            self.pending_orders.remove(order)
    
    def _process_order(self, order: Order, current_price: float) -> bool:
        """
        Process and potentially fill an order.
        
        Returns True if order was filled.
        """
        fill_price = current_price
        should_fill = False
        
        if order.order_type == OrderType.MARKET:
            should_fill = True
            # Apply slippage to market orders
            slippage = current_price * self.config.slippage_rate
            if order.side == OrderSide.BUY:
                fill_price = current_price + slippage
            else:
                fill_price = current_price - slippage
            order.slippage = slippage * order.quantity
        
        elif order.order_type == OrderType.LIMIT:
            if order.side == OrderSide.BUY and current_price <= order.price:
                should_fill = True
                fill_price = order.price
            elif order.side == OrderSide.SELL and current_price >= order.price:
                should_fill = True
                fill_price = order.price
        
        elif order.order_type == OrderType.STOP:
            if order.side == OrderSide.BUY and current_price >= order.stop_price:
                should_fill = True
                fill_price = current_price
            elif order.side == OrderSide.SELL and current_price <= order.stop_price:
                should_fill = True
                fill_price = current_price
        
        if should_fill:
            self._fill_order(order, fill_price)
            return True
        
        return False
    
    def _fill_order(self, order: Order, fill_price: float):
        """Execute order fill"""
        # Calculate commission
        notional = fill_price * order.quantity
        commission = notional * self.config.commission_rate
        order.commission = commission
        order.filled_price = fill_price
        order.filled_quantity = order.quantity
        order.status = OrderStatus.FILLED
        
        # Update position
        position = self.get_position(order.symbol)
        pnl = 0.0
        
        if order.side == OrderSide.BUY:
            if position.side == PositionSide.SHORT:
                # Closing short position
                close_qty = min(order.quantity, position.quantity)
                pnl = (position.entry_price - fill_price) * close_qty
                position.quantity -= close_qty
                position.realized_pnl += pnl
                
                remaining = order.quantity - close_qty
                if remaining > 0:
                    # Open new long
                    position.side = PositionSide.LONG
                    position.quantity = remaining
                    position.entry_price = fill_price
                    position.entry_time = self.current_timestamp
                elif position.quantity == 0:
                    position.side = PositionSide.FLAT
            else:
                # Opening/adding to long
                if position.side == PositionSide.FLAT:
                    position.entry_price = fill_price
                    position.entry_time = self.current_timestamp
                else:
                    # Average entry price
                    total_qty = position.quantity + order.quantity
                    position.entry_price = (
                        (position.entry_price * position.quantity + fill_price * order.quantity)
                        / total_qty
                    )
                position.side = PositionSide.LONG
                position.quantity += order.quantity
        
        else:  # SELL
            if position.side == PositionSide.LONG:
                # Closing long position
                close_qty = min(order.quantity, position.quantity)
                pnl = (fill_price - position.entry_price) * close_qty
                position.quantity -= close_qty
                position.realized_pnl += pnl
                
                remaining = order.quantity - close_qty
                if remaining > 0:
                    # Open new short
                    position.side = PositionSide.SHORT
                    position.quantity = remaining
                    position.entry_price = fill_price
                    position.entry_time = self.current_timestamp
                elif position.quantity == 0:
                    position.side = PositionSide.FLAT
            else:
                # Opening/adding to short
                if position.side == PositionSide.FLAT:
                    position.entry_price = fill_price
                    position.entry_time = self.current_timestamp
                else:
                    total_qty = position.quantity + order.quantity
                    position.entry_price = (
                        (position.entry_price * position.quantity + fill_price * order.quantity)
                        / total_qty
                    )
                position.side = PositionSide.SHORT
                position.quantity += order.quantity
        
        # Update cash
        if order.side == OrderSide.BUY:
            self.cash -= notional + commission
        else:
            self.cash += notional - commission
        
        position.commission_paid += commission
        
        # Record trade
        self.trade_id_counter += 1
        trade = Trade(
            trade_id=f"trade_{self.trade_id_counter}",
            order_id=order.order_id,
            symbol=order.symbol,
            side=order.side,
            quantity=order.quantity,
            price=fill_price,
            timestamp=self.current_timestamp,
            commission=commission,
            slippage=order.slippage,
            pnl=pnl
        )
        self.trades.append(trade)
        
        # Move to filled orders
        self.pending_orders.remove(order)
        self.filled_orders.append(order)
        
        logger.debug(f"Filled {order.side.value} {order.quantity} {order.symbol} @ {fill_price:.2f}")
    
    def on_data(
        self,
        timestamp: float,
        prices: Dict[str, float],
        data: Dict[str, Any] = None
    ):
        """
        Process new market data.
        
        Args:
            timestamp: Current timestamp
            prices: Dictionary of symbol to price
            data: Additional market data (volume, order book, etc.)
        """
        self.current_timestamp = timestamp
        self.current_prices = prices
        self.current_data = data or {}
        
        # Process pending orders
        filled_orders = []
        for order in self.pending_orders[:]:  # Copy list to allow modification
            if order.symbol in prices:
                if self._process_order(order, prices[order.symbol]):
                    filled_orders.append(order)
        
        # Record equity
        equity = self.get_equity()
        self.equity_history.append((timestamp, equity))
        
        # Check risk limits
        if len(self.equity_history) > 1:
            peak_equity = max(e for _, e in self.equity_history)
            drawdown = (peak_equity - equity) / peak_equity
            if drawdown > self.config.max_drawdown_pct:
                logger.warning(f"Max drawdown exceeded: {drawdown:.2%}")
        
        # Call strategy
        if self.strategy_fn:
            self.strategy_fn(self, timestamp, prices, data)
    
    def run(
        self,
        data: pd.DataFrame,
        strategy: Callable,
        price_col: str = 'close',
        timestamp_col: str = 'timestamp'
    ) -> BacktestResult:
        """
        Run backtest on historical data.
        
        Args:
            data: DataFrame with historical data
            strategy: Strategy function(engine, timestamp, prices, data)
            price_col: Column name for prices
            timestamp_col: Column or index for timestamps
            
        Returns:
            BacktestResult with performance metrics
        """
        self.reset()
        self.strategy_fn = strategy

        # Pre-extract timestamps as numpy array
        if timestamp_col == 'index':
            ts_values = data.index
            if hasattr(ts_values, 'to_numpy'):
                ts_values = ts_values.to_numpy()
        else:
            ts_values = data[timestamp_col].to_numpy()

        # Pre-extract price columns as numpy arrays
        if isinstance(price_col, dict):
            price_arrays = {sym: data[col].to_numpy() for sym, col in price_col.items()}
        else:
            price_array = data[price_col].to_numpy()

        # Pre-extract all columns as dict of numpy arrays for row_dict
        col_arrays = {col: data[col].to_numpy() for col in data.columns}
        col_names = list(data.columns)

        # Run through data with integer indexing (avoids iterrows overhead)
        n_rows = len(data)
        for idx in range(n_rows):
            # Get timestamp
            ts_val = ts_values[idx]
            if hasattr(ts_val, 'timestamp'):
                ts = ts_val.timestamp()
            elif isinstance(ts_val, np.datetime64):
                ts = (ts_val - np.datetime64('1970-01-01T00:00:00')) / np.timedelta64(1, 's')
            else:
                ts = float(ts_val)

            # Build prices dict
            if isinstance(price_col, dict):
                prices = {sym: float(price_arrays[sym][idx]) for sym in price_arrays}
            else:
                prices = {'default': float(price_array[idx])}

            # Build row dict from pre-extracted arrays
            row_dict = {col: col_arrays[col][idx] for col in col_names}

            # Pass full row as data
            self.on_data(ts, prices, row_dict)

        return self._calculate_results()
    
    def run_on_trades(
        self,
        trades_data,  # TradeData or DataFrame
        strategy: Callable,
        resample: str = '1min'
    ) -> BacktestResult:
        """
        Run backtest on trade data.
        
        Args:
            trades_data: Trade data (TradeData object or DataFrame)
            strategy: Strategy function
            resample: Resample frequency for OHLCV bars
            
        Returns:
            BacktestResult
        """
        # Convert to DataFrame if needed
        if hasattr(trades_data, 'to_dataframe'):
            df = trades_data.to_dataframe()
        else:
            df = trades_data
        
        # Create OHLCV bars
        df.set_index('timestamp', inplace=True)
        
        ohlcv = df.groupby(pd.Grouper(freq=resample)).agg({
            'price': ['first', 'max', 'min', 'last'],
            'quantity': 'sum',
            'notional': 'sum'
        })
        ohlcv.columns = ['open', 'high', 'low', 'close', 'volume', 'notional']
        
        # Add volume imbalance
        buy_vol = df[df['side'] == 'buy'].groupby(pd.Grouper(freq=resample))['quantity'].sum()
        sell_vol = df[df['side'] == 'sell'].groupby(pd.Grouper(freq=resample))['quantity'].sum()
        ohlcv['buy_volume'] = buy_vol.reindex(ohlcv.index).fillna(0)
        ohlcv['sell_volume'] = sell_vol.reindex(ohlcv.index).fillna(0)
        ohlcv['volume_imbalance'] = (ohlcv['buy_volume'] - ohlcv['sell_volume']) / ohlcv['volume'].replace(0, 1)
        
        ohlcv = ohlcv.dropna()
        
        return self.run(ohlcv, strategy, price_col='close', timestamp_col='index')
    
    def _calculate_results(self) -> BacktestResult:
        """Calculate backtest results and metrics"""
        if not self.equity_history:
            return BacktestResult(
                config=self.config,
                start_time=None,
                end_time=None
            )
        
        # Create equity curve DataFrame
        equity_df = pd.DataFrame(
            self.equity_history,
            columns=['timestamp', 'equity']
        )
        equity_df['timestamp'] = pd.to_datetime(equity_df['timestamp'], unit='s')
        equity_df.set_index('timestamp', inplace=True)
        
        # Calculate returns
        equity_df['returns'] = equity_df['equity'].pct_change()
        equity_df['cumulative_returns'] = (1 + equity_df['returns']).cumprod()
        
        # Drawdown
        equity_df['peak'] = equity_df['equity'].cummax()
        equity_df['drawdown'] = equity_df['equity'] - equity_df['peak']
        equity_df['drawdown_pct'] = equity_df['drawdown'] / equity_df['peak']
        
        # Basic metrics
        start_equity = self.config.initial_capital
        end_equity = self.equity_history[-1][1]
        total_return = end_equity - start_equity
        total_return_pct = (total_return / start_equity) * 100
        
        # Time period
        start_time = datetime.fromtimestamp(self.equity_history[0][0])
        end_time = datetime.fromtimestamp(self.equity_history[-1][0])
        days = (end_time - start_time).total_seconds() / 86400
        years = days / 365.25
        
        # Annualized return
        if years > 0:
            annualized_return = ((end_equity / start_equity) ** (1 / years) - 1) * 100
        else:
            annualized_return = 0.0
        
        # Risk metrics
        returns = equity_df['returns'].dropna()
        
        if len(returns) > 0 and returns.std() > 0:
            # Calculate annualization factor based on actual data frequency
            # Determine the average time between observations
            if len(equity_df) > 1:
                time_diffs = equity_df.index.to_series().diff().dropna()
                avg_period_seconds = time_diffs.dt.total_seconds().median()
                
                # Calculate periods per year based on actual frequency
                # Seconds per year = 365.25 * 24 * 60 * 60 = 31,557,600
                seconds_per_year = 31557600
                periods_per_year = seconds_per_year / max(avg_period_seconds, 1)
                
                # Cap at reasonable values (tick data could produce very high values)
                periods_per_year = min(periods_per_year, 252 * 24 * 60 * 60)  # Max ~31M for second-level
            else:
                # Default to daily if we can't calculate
                periods_per_year = 252
            
            # Sharpe (assuming risk-free rate = 0)
            sharpe_ratio = (returns.mean() / returns.std()) * np.sqrt(periods_per_year)  # Annualized
            
            # Sortino (downside deviation)
            downside_returns = returns[returns < 0]
            if len(downside_returns) > 0 and downside_returns.std() > 0:
                sortino_ratio = (returns.mean() / downside_returns.std()) * np.sqrt(periods_per_year)
            else:
                sortino_ratio = 0.0
        else:
            sharpe_ratio = 0.0
            sortino_ratio = 0.0
        
        # Maximum drawdown
        max_drawdown = equity_df['drawdown'].min()
        max_drawdown_pct = equity_df['drawdown_pct'].min() * 100
        
        # Calmar ratio
        if max_drawdown_pct != 0:
            calmar_ratio = annualized_return / abs(max_drawdown_pct)
        else:
            calmar_ratio = 0.0
        
        # Trade statistics
        trade_pnls = [t.pnl for t in self.trades if t.pnl != 0]
        winning_trades = [p for p in trade_pnls if p > 0]
        losing_trades = [p for p in trade_pnls if p < 0]
        
        total_trades = len(self.trades)
        win_rate = (len(winning_trades) / len(trade_pnls) * 100) if trade_pnls else 0.0
        avg_win = np.mean(winning_trades) if winning_trades else 0.0
        avg_loss = np.mean(losing_trades) if losing_trades else 0.0
        
        gross_profit = sum(winning_trades) if winning_trades else 0.0
        gross_loss = abs(sum(losing_trades)) if losing_trades else 0.0
        profit_factor = gross_profit / gross_loss if gross_loss > 0 else 0.0
        
        # Costs
        total_commission = sum(t.commission for t in self.trades)
        total_slippage = sum(t.slippage for t in self.trades)
        
        return BacktestResult(
            config=self.config,
            start_time=start_time,
            end_time=end_time,
            total_return=total_return,
            total_return_pct=total_return_pct,
            annualized_return=annualized_return,
            sharpe_ratio=sharpe_ratio,
            sortino_ratio=sortino_ratio,
            max_drawdown=max_drawdown,
            max_drawdown_pct=max_drawdown_pct,
            calmar_ratio=calmar_ratio,
            total_trades=total_trades,
            winning_trades=len(winning_trades),
            losing_trades=len(losing_trades),
            win_rate=win_rate,
            avg_win=avg_win,
            avg_loss=avg_loss,
            profit_factor=profit_factor,
            total_commission=total_commission,
            total_slippage=total_slippage,
            equity_curve=equity_df,
            trades=self.trades.copy(),
            orders=self.filled_orders.copy()
        )


def simple_moving_average_strategy(
    engine: BacktestEngine,
    timestamp: float,
    prices: Dict[str, float],
    data: Dict
):
    """
    Example: Simple moving average crossover strategy.
    
    This is a template showing how to implement a strategy function.
    """
    symbol = 'default'
    price = prices.get(symbol, data.get('close', 0))
    
    if price == 0:
        return
    
    # Get historical data (would need to track this)
    # This is just a placeholder example
    position = engine.get_position(symbol)
    
    # Example logic (replace with actual strategy)
    if 'volume_imbalance' in data:
        imbalance = data['volume_imbalance']
        
        if imbalance > 0.3 and position.side != PositionSide.LONG:
            if position.side == PositionSide.SHORT:
                engine.submit_order(symbol, OrderSide.BUY, position.quantity)
            engine.submit_order(symbol, OrderSide.BUY, 0.1)
        
        elif imbalance < -0.3 and position.side != PositionSide.SHORT:
            if position.side == PositionSide.LONG:
                engine.submit_order(symbol, OrderSide.SELL, position.quantity)
            engine.submit_order(symbol, OrderSide.SELL, 0.1)
