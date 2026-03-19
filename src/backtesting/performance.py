"""
Performance Analysis Module

Comprehensive performance metrics, analysis, and visualization for backtesting results.
"""

import numpy as np
import pandas as pd
import logging
from typing import Dict, List, Optional
from dataclasses import dataclass
from datetime import datetime, timedelta


logger = logging.getLogger(__name__)


@dataclass
class RiskMetrics:
    """Risk-adjusted performance metrics"""
    volatility: float = 0.0
    volatility_annualized: float = 0.0
    downside_deviation: float = 0.0
    var_95: float = 0.0  # Value at Risk 95%
    var_99: float = 0.0  # Value at Risk 99%
    cvar_95: float = 0.0  # Conditional VaR 95%
    beta: float = 0.0
    alpha: float = 0.0
    information_ratio: float = 0.0
    tracking_error: float = 0.0


@dataclass
class DrawdownAnalysis:
    """Drawdown analysis results"""
    max_drawdown: float = 0.0
    max_drawdown_pct: float = 0.0
    max_drawdown_duration: Optional[timedelta] = None
    avg_drawdown: float = 0.0
    avg_drawdown_duration: Optional[timedelta] = None
    recovery_time: Optional[timedelta] = None
    underwater_time_pct: float = 0.0
    drawdown_periods: Optional[List[Dict]] = None


@dataclass
class TradeAnalysis:
    """Trade-level analysis"""
    total_trades: int = 0
    winning_trades: int = 0
    losing_trades: int = 0
    win_rate: float = 0.0
    
    avg_win: float = 0.0
    avg_loss: float = 0.0
    largest_win: float = 0.0
    largest_loss: float = 0.0
    
    avg_trade: float = 0.0
    avg_trade_duration: Optional[timedelta] = None
    avg_bars_in_trade: float = 0.0
    
    profit_factor: float = 0.0
    payoff_ratio: float = 0.0
    expectancy: float = 0.0
    
    consecutive_wins: int = 0
    consecutive_losses: int = 0
    
    long_trades: int = 0
    short_trades: int = 0
    long_win_rate: float = 0.0
    short_win_rate: float = 0.0


class PerformanceAnalyzer:
    """
    Comprehensive performance analysis for trading strategies.
    
    Provides:
    - Risk-adjusted return metrics
    - Drawdown analysis
    - Trade statistics
    - Time-based analysis
    - Comparison tools
    """
    
    def __init__(self, risk_free_rate: float = 0.0, benchmark_returns: Optional[pd.Series] = None,
                 data_frequency: Optional[str] = None):
        """
        Initialize performance analyzer.
        
        Args:
            risk_free_rate: Annual risk-free rate (default 0)
            benchmark_returns: Benchmark returns series for comparison
            data_frequency: Data frequency hint ('tick', 'second', 'minute', 'hour', 'daily')
                           If not provided, will be auto-detected from data
        """
        self.risk_free_rate = risk_free_rate
        self.benchmark_returns = benchmark_returns
        self.data_frequency = data_frequency
        self.daily_rf = (1 + risk_free_rate) ** (1/365) - 1
    
    def _infer_periods_per_year(self, returns: pd.Series) -> float:
        """
        Infer the number of periods per year from return series.
        
        CRITICAL: Using wrong periods_per_year will grossly misstate Sharpe ratio.
        
        Examples:
        - Daily data: 252 trading days
        - Hourly data: 252 * 6.5 = 1,638 (6.5 trading hours)
        - Minute data: 252 * 6.5 * 60 = 98,280
        - Second data: 252 * 6.5 * 3600 = 5,896,800
        - Tick data: Depends on tick frequency
        
        Returns:
            Estimated periods per year
        """
        # If user specified frequency, use it
        frequency_map = {
            'tick': None,  # Will estimate from data
            'second': 252 * 6.5 * 3600,
            'minute': 252 * 6.5 * 60,
            '5min': 252 * 6.5 * 12,
            '15min': 252 * 6.5 * 4,
            'hour': 252 * 6.5,
            'daily': 252,
            'weekly': 52,
            'monthly': 12,
        }
        
        if self.data_frequency and self.data_frequency in frequency_map:
            specified = frequency_map[self.data_frequency]
            if specified is not None:
                return specified
        
        # Auto-detect from data
        if len(returns) < 2:
            return 252  # Default to daily
        
        try:
            # Try to infer from index
            if hasattr(returns.index, 'freq') and returns.index.freq is not None:
                freq = str(returns.index.freq)
                if freq == 'D' or freq == 'B':  # Daily or business daily
                    return 252
                elif freq == 'H':
                    return 252 * 6.5
                elif freq in ('T', 'min'):
                    return 252 * 6.5 * 60
                elif freq == 'S':
                    return 252 * 6.5 * 3600
            
            # Estimate from actual timestamps
            if hasattr(returns.index, 'to_pydatetime') or hasattr(returns.index[0], 'timestamp'):
                # Calculate average interval
                if hasattr(returns.index, 'to_pydatetime'):
                    times = returns.index.to_pydatetime()
                    total_seconds = (times[-1] - times[0]).total_seconds()
                else:
                    # Numeric timestamps
                    total_seconds = float(returns.index[-1] - returns.index[0])
                
                if total_seconds > 0:
                    avg_interval_seconds = total_seconds / (len(returns) - 1)
                    
                    # Convert to periods per year (252 trading days, 6.5 hours/day)
                    trading_seconds_per_year = 252 * 6.5 * 3600
                    periods_per_year = trading_seconds_per_year / avg_interval_seconds
                    
                    # Log the detected frequency for transparency
                    if avg_interval_seconds < 1:
                        logger.info(f"Detected sub-second tick data: {1/avg_interval_seconds:.1f} ticks/sec, "
                                   f"periods_per_year={periods_per_year:.0f}")
                    elif avg_interval_seconds < 60:
                        logger.info(f"Detected second-level data: {avg_interval_seconds:.1f}s interval, "
                                   f"periods_per_year={periods_per_year:.0f}")
                    elif avg_interval_seconds < 3600:
                        logger.info(f"Detected minute-level data: {avg_interval_seconds/60:.1f}min interval, "
                                   f"periods_per_year={periods_per_year:.0f}")
                    
                    return periods_per_year
                    
        except Exception as e:
            logger.warning(f"Could not auto-detect data frequency: {e}, defaulting to daily (252)")
        
        return 252  # Default to daily if detection fails
    
    def analyze_returns(self, returns: pd.Series, periods_per_year: Optional[float] = None) -> Dict:
        """
        Analyze return series with proper annualization.
        
        Args:
            returns: Series of returns
            periods_per_year: Number of periods per year. Auto-detected if not provided.
                             IMPORTANT: For tick data, this can be millions!
            
        Returns:
            Dictionary of metrics
        """
        if len(returns) == 0:
            return {}
        
        returns = returns.dropna()
        
        # Basic statistics
        total_return = float((1 + returns).prod() - 1)  # type: ignore[operator, arg-type]
        mean_return = float(returns.mean())
        std_return = float(returns.std())
        
        # Use provided periods_per_year or auto-detect
        if periods_per_year is None:
            periods_per_year = self._infer_periods_per_year(returns)
        
        # Annualized metrics
        annualized_return = (1 + mean_return) ** periods_per_year - 1
        annualized_vol = std_return * np.sqrt(periods_per_year)
        
        # Sharpe ratio with proper annualization
        # Sharpe = (mean_return - rf_per_period) / std_return * sqrt(periods_per_year)
        rf_per_period = (1 + self.risk_free_rate) ** (1 / periods_per_year) - 1
        excess_return = mean_return - rf_per_period
        sharpe = (excess_return / std_return * np.sqrt(periods_per_year)) if std_return > 0 else 0.0
        
        # Sortino ratio
        downside_returns = returns[returns < 0]
        downside_std = downside_returns.std() if len(downside_returns) > 0 else 0.0
        sortino = (excess_return / downside_std * np.sqrt(periods_per_year)) if downside_std > 0 else 0.0
        
        # Skewness and kurtosis
        skewness = returns.skew()
        kurtosis = returns.kurtosis()
        
        # Win rate
        positive_returns = returns[returns > 0]
        negative_returns = returns[returns < 0]
        win_rate = len(positive_returns) / len(returns) * 100 if len(returns) > 0 else 0.0
        
        return {
            'total_return': total_return,
            'total_return_pct': float(total_return * 100),
            'mean_return': mean_return,
            'std_return': std_return,
            'annualized_return': float(annualized_return * 100),
            'annualized_volatility': float(annualized_vol * 100),
            'sharpe_ratio': float(sharpe),
            'sortino_ratio': float(sortino),
            'skewness': float(skewness),  # type: ignore[arg-type]
            'kurtosis': float(kurtosis),  # type: ignore[arg-type]
            'win_rate': win_rate,
            'best_return': float(returns.max()),
            'worst_return': float(returns.min()),
            'periods': len(returns)
        }
    
    def calculate_risk_metrics(self, returns: pd.Series, periods_per_year: Optional[float] = None) -> RiskMetrics:
        """
        Calculate comprehensive risk metrics.
        
        Args:
            returns: Series of returns
            periods_per_year: Number of periods per year for annualization.
                             Auto-detected from data if not provided.
            
        Returns:
            RiskMetrics object
        """
        returns = returns.dropna()
        
        if len(returns) == 0:
            return RiskMetrics()
        
        # Auto-detect periods_per_year if not provided
        if periods_per_year is None:
            periods_per_year = self._infer_periods_per_year(returns)
        
        # Volatility
        volatility = returns.std()
        volatility_annualized = volatility * np.sqrt(periods_per_year)
        
        # Downside deviation
        downside_returns = returns[returns < 0]
        downside_deviation = downside_returns.std() if len(downside_returns) > 0 else 0.0
        
        # Value at Risk
        var_95 = float(np.percentile(returns, 5))
        var_99 = float(np.percentile(returns, 1))
        
        # Conditional VaR (Expected Shortfall)
        cvar_95 = float(returns[returns <= var_95].mean()) if len(returns[returns <= var_95]) > 0 else var_95
        
        # Beta and Alpha (if benchmark provided)
        beta = 0.0
        alpha = 0.0
        information_ratio = 0.0
        tracking_error = 0.0
        
        if self.benchmark_returns is not None:
            # Align returns with benchmark
            aligned = pd.concat([returns, self.benchmark_returns], axis=1).dropna()
            if len(aligned) > 1:
                aligned.columns = ['strategy', 'benchmark']
                
                covariance = float(aligned.cov().iloc[0, 1])  # type: ignore[arg-type]
                benchmark_var = float(aligned['benchmark'].var())  # type: ignore[arg-type]
                
                if benchmark_var > 0:
                    beta = float(covariance / benchmark_var)
                    alpha = float(aligned['strategy'].mean() - beta * aligned['benchmark'].mean())
                
                # Tracking error and Information ratio
                tracking = aligned['strategy'] - aligned['benchmark']
                tracking_error = float(tracking.std() * np.sqrt(252))
                
                if tracking_error > 0:
                    information_ratio = float((tracking.mean() * 252) / tracking_error)
        
        return RiskMetrics(
            volatility=float(volatility),
            volatility_annualized=float(volatility_annualized),
            downside_deviation=float(downside_deviation),
            var_95=var_95,
            var_99=var_99,
            cvar_95=cvar_95,
            beta=beta,
            alpha=alpha,
            information_ratio=information_ratio,
            tracking_error=tracking_error
        )
    
    def analyze_drawdowns(self, equity_curve: pd.Series) -> DrawdownAnalysis:
        """
        Analyze drawdown characteristics.
        
        Args:
            equity_curve: Series of equity values
            
        Returns:
            DrawdownAnalysis object
        """
        if len(equity_curve) == 0:
            return DrawdownAnalysis()
        
        # Calculate drawdown series
        peak = equity_curve.cummax()
        drawdown = equity_curve - peak
        drawdown_pct = drawdown / peak
        
        # Maximum drawdown
        max_dd_idx = drawdown.idxmin()
        max_drawdown = drawdown.min()
        max_drawdown_pct = drawdown_pct.min() * 100
        
        # Find drawdown periods
        is_underwater = drawdown < 0
        drawdown_periods = []
        
        in_drawdown = False
        dd_start = None
        dd_peak = None
        
        for i, (idx, underwater) in enumerate(is_underwater.items()):
            if underwater and not in_drawdown:
                # Start of drawdown
                in_drawdown = True
                dd_start = idx
                dd_peak = equity_curve.loc[:idx].max()
            elif not underwater and in_drawdown:
                # End of drawdown
                in_drawdown = False
                dd_end = idx
                dd_trough_idx = drawdown.loc[dd_start:dd_end].idxmin()
                dd_trough = equity_curve.loc[dd_trough_idx]
                
                drawdown_periods.append({
                    'start': dd_start,
                    'trough': dd_trough_idx,
                    'end': dd_end,
                    'peak_value': dd_peak,
                    'trough_value': dd_trough,
                    'drawdown': dd_peak - dd_trough,
                    'drawdown_pct': ((dd_peak - dd_trough) / dd_peak) * 100,
                    'duration': dd_end - dd_start if dd_start else None,  # type: ignore[operator]
                    'recovery_time': dd_end - dd_trough_idx if dd_trough_idx else None  # type: ignore[operator]
                })
        
        # If still in drawdown at end
        if in_drawdown:
            dd_end = equity_curve.index[-1]
            dd_trough_idx = drawdown.loc[dd_start:].idxmin()
            dd_trough = equity_curve.loc[dd_trough_idx]
            
            drawdown_periods.append({
                'start': dd_start,
                'trough': dd_trough_idx,
                'end': None,  # Still underwater
                'peak_value': dd_peak,
                'trough_value': dd_trough,
                'drawdown': dd_peak - dd_trough,
                'drawdown_pct': ((dd_peak - dd_trough) / dd_peak) * 100,
                'duration': dd_end - dd_start,
                'recovery_time': None
            })
        
        # Calculate averages
        if drawdown_periods:
            avg_drawdown = float(np.mean([p['drawdown'] for p in drawdown_periods]))
            durations = [p['duration'].total_seconds() for p in drawdown_periods 
                        if isinstance(p['duration'], timedelta)]
            avg_duration = timedelta(seconds=float(np.mean(durations))) if durations else None
        else:
            avg_drawdown = 0.0
            avg_duration = None
        
        # Underwater time percentage
        underwater_pct = float(is_underwater.sum() / len(is_underwater) * 100)
        
        # Max drawdown duration
        max_dd_period = max(drawdown_periods, key=lambda x: x['drawdown']) if drawdown_periods else None
        max_dd_duration = max_dd_period['duration'] if max_dd_period and isinstance(max_dd_period['duration'], timedelta) else None
        
        return DrawdownAnalysis(
            max_drawdown=float(max_drawdown),
            max_drawdown_pct=float(max_drawdown_pct),
            max_drawdown_duration=max_dd_duration,
            avg_drawdown=avg_drawdown,
            avg_drawdown_duration=avg_duration,
            underwater_time_pct=underwater_pct,
            drawdown_periods=drawdown_periods
        )
    
    def analyze_trades(self, trades: List) -> TradeAnalysis:
        """
        Analyze trade-level performance.
        
        Args:
            trades: List of Trade objects
            
        Returns:
            TradeAnalysis object
        """
        if not trades:
            return TradeAnalysis()
        
        # Extract P&L from trades
        pnls = [t.pnl for t in trades if hasattr(t, 'pnl')]
        sides = [t.side.value if hasattr(t.side, 'value') else t.side for t in trades]
        
        if not pnls:
            return TradeAnalysis(total_trades=len(trades))
        
        # Separate wins and losses
        wins = [p for p in pnls if p > 0]
        losses = [p for p in pnls if p < 0]
        
        # Basic stats
        total_trades = len(trades)
        winning_trades = len(wins)
        losing_trades = len(losses)
        win_rate = (winning_trades / total_trades * 100) if total_trades > 0 else 0.0
        
        # Win/loss metrics
        avg_win = np.mean(wins) if wins else 0.0
        avg_loss = np.mean(losses) if losses else 0.0
        largest_win = max(wins) if wins else 0.0
        largest_loss = min(losses) if losses else 0.0
        
        avg_trade = np.mean(pnls) if pnls else 0.0
        
        # Profit factor
        gross_profit = sum(wins) if wins else 0.0
        gross_loss = abs(sum(losses)) if losses else 0.0
        profit_factor = gross_profit / gross_loss if gross_loss > 0 else 0.0
        
        # Payoff ratio
        payoff_ratio = abs(avg_win / avg_loss) if avg_loss != 0 else 0.0
        
        # Expectancy
        expectancy = (win_rate / 100 * avg_win) + ((1 - win_rate / 100) * avg_loss)
        
        # Consecutive wins/losses
        max_consec_wins = 0
        max_consec_losses = 0
        current_wins = 0
        current_losses = 0
        
        for pnl in pnls:
            if pnl > 0:
                current_wins += 1
                current_losses = 0
                max_consec_wins = max(max_consec_wins, current_wins)
            elif pnl < 0:
                current_losses += 1
                current_wins = 0
                max_consec_losses = max(max_consec_losses, current_losses)
        
        # Long vs Short analysis
        long_trades = sum(1 for s in sides if s == 'buy')
        short_trades = sum(1 for s in sides if s == 'sell')
        
        long_pnls = [p for p, s in zip(pnls, sides) if s == 'buy']
        short_pnls = [p for p, s in zip(pnls, sides) if s == 'sell']
        
        long_wins = sum(1 for p in long_pnls if p > 0)
        short_wins = sum(1 for p in short_pnls if p > 0)
        
        long_win_rate = (long_wins / len(long_pnls) * 100) if long_pnls else 0.0
        short_win_rate = (short_wins / len(short_pnls) * 100) if short_pnls else 0.0
        
        return TradeAnalysis(
            total_trades=total_trades,
            winning_trades=winning_trades,
            losing_trades=losing_trades,
            win_rate=win_rate,
            avg_win=float(avg_win),  # type: ignore[arg-type]
            avg_loss=float(avg_loss),  # type: ignore[arg-type]
            largest_win=largest_win,
            largest_loss=largest_loss,
            avg_trade=float(avg_trade),  # type: ignore[arg-type]
            profit_factor=profit_factor,
            payoff_ratio=float(payoff_ratio),  # type: ignore[arg-type]
            expectancy=float(expectancy),  # type: ignore[arg-type]
            consecutive_wins=max_consec_wins,
            consecutive_losses=max_consec_losses,
            long_trades=long_trades,
            short_trades=short_trades,
            long_win_rate=long_win_rate,
            short_win_rate=short_win_rate
        )
    
    def time_analysis(self, returns: pd.Series) -> Dict:
        """
        Analyze performance across different time periods.
        
        Args:
            returns: Series of returns with datetime index
            
        Returns:
            Dictionary with time-based analysis
        """
        returns = returns.dropna()
        
        if len(returns) == 0:
            return {}
        
        analysis = {}
        
        # By hour (if intraday)
        if hasattr(returns.index, 'hour'):
            hourly = returns.groupby(returns.index.hour).agg(['mean', 'std', 'count'])  # type: ignore[attr-defined]
            hourly.columns = ['mean_return', 'std_return', 'count']
            hourly['sharpe'] = hourly['mean_return'] / hourly['std_return']
            analysis['by_hour'] = hourly.to_dict()
        
        # By day of week
        if hasattr(returns.index, 'dayofweek'):
            daily = returns.groupby(returns.index.dayofweek).agg(['mean', 'std', 'count'])  # type: ignore[attr-defined]
            daily.columns = ['mean_return', 'std_return', 'count']
            daily.index = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'][:len(daily)]
            analysis['by_day_of_week'] = daily.to_dict()
        
        # Monthly returns
        if hasattr(returns.index, 'to_period'):
            monthly = returns.groupby(returns.index.to_period('M')).apply(  # type: ignore[attr-defined]
                lambda x: (1 + x).prod() - 1
            )
            analysis['monthly_returns'] = {
                str(k): v for k, v in monthly.to_dict().items()
            }
            
            # Best and worst months
            analysis['best_month'] = {
                'period': str(monthly.idxmax()),
                'return': monthly.max()
            }
            analysis['worst_month'] = {
                'period': str(monthly.idxmin()),
                'return': monthly.min()
            }
        
        return analysis
    
    def generate_report(
        self,
        equity_curve: pd.Series,
        returns: Optional[pd.Series] = None,
        trades: Optional[List] = None
    ) -> Dict:
        """
        Generate comprehensive performance report.
        
        Args:
            equity_curve: Series of equity values
            returns: Series of returns (calculated if not provided)
            trades: List of trades for trade analysis
            
        Returns:
            Complete performance report dictionary
        """
        if returns is None:
            returns = equity_curve.pct_change().dropna()
        
        report = {
            'summary': self.analyze_returns(returns),
            'risk_metrics': self.calculate_risk_metrics(returns).__dict__,
            'drawdown_analysis': self.analyze_drawdowns(equity_curve).__dict__,
            'time_analysis': self.time_analysis(returns)
        }
        
        if trades:
            report['trade_analysis'] = self.analyze_trades(trades).__dict__
        
        # Clean up non-serializable objects
        for key in ['drawdown_periods']:
            if key in report['drawdown_analysis']:
                periods = report['drawdown_analysis'][key]
                if periods:
                    for p in periods:
                        for k, v in p.items():
                            if isinstance(v, (datetime, timedelta)):
                                p[k] = str(v)
        
        for key in ['max_drawdown_duration', 'avg_drawdown_duration', 'recovery_time',
                    'avg_trade_duration']:
            for section in report.values():
                if isinstance(section, dict) and key in section:
                    if isinstance(section[key], timedelta):
                        section[key] = str(section[key])
        
        return report
    
    def print_report(self, report: Dict):
        """Print formatted performance report"""
        print("=" * 70)
        print("PERFORMANCE REPORT")
        print("=" * 70)
        
        # Summary
        summary = report.get('summary', {})
        print("\n[RETURN METRICS]")
        print(f"  Total Return: {summary.get('total_return_pct', 0):.2f}%")
        print(f"  Annualized Return: {summary.get('annualized_return', 0):.2f}%")
        print(f"  Annualized Volatility: {summary.get('annualized_volatility', 0):.2f}%")
        print(f"  Sharpe Ratio: {summary.get('sharpe_ratio', 0):.3f}")
        print(f"  Sortino Ratio: {summary.get('sortino_ratio', 0):.3f}")
        
        # Risk
        risk = report.get('risk_metrics', {})
        print("\n[RISK METRICS]")
        print(f"  VaR (95%): {risk.get('var_95', 0)*100:.2f}%")
        print(f"  CVaR (95%): {risk.get('cvar_95', 0)*100:.2f}%")
        print(f"  Downside Deviation: {risk.get('downside_deviation', 0)*100:.2f}%")
        
        # Drawdown
        dd = report.get('drawdown_analysis', {})
        print("\n[DRAWDOWN]")
        print(f"  Max Drawdown: {dd.get('max_drawdown_pct', 0):.2f}%")
        print(f"  Underwater Time: {dd.get('underwater_time_pct', 0):.1f}%")
        
        # Trades
        trades = report.get('trade_analysis', {})
        if trades:
            print("\n[TRADE STATISTICS]")
            print(f"  Total Trades: {trades.get('total_trades', 0)}")
            print(f"  Win Rate: {trades.get('win_rate', 0):.1f}%")
            print(f"  Profit Factor: {trades.get('profit_factor', 0):.2f}")
            print(f"  Avg Win: ${trades.get('avg_win', 0):.2f}")
            print(f"  Avg Loss: ${trades.get('avg_loss', 0):.2f}")
            print(f"  Expectancy: ${trades.get('expectancy', 0):.2f}")
        
        print("\n" + "=" * 70)


def calculate_rolling_metrics(
    returns: pd.Series,
    window: int = 252
) -> pd.DataFrame:
    """
    Calculate rolling performance metrics.
    
    Args:
        returns: Series of returns
        window: Rolling window size
        
    Returns:
        DataFrame with rolling metrics
    """
    rolling = pd.DataFrame(index=returns.index)
    
    # Rolling return
    rolling['return'] = returns.rolling(window).apply(
        lambda x: (1 + x).prod() - 1
    )
    
    # Rolling volatility
    rolling['volatility'] = returns.rolling(window).std() * np.sqrt(252)
    
    # Rolling Sharpe
    rolling['sharpe'] = (
        returns.rolling(window).mean() / returns.rolling(window).std()
    ) * np.sqrt(252)
    
    # Rolling max drawdown
    def rolling_max_dd(x):
        equity = (1 + x).cumprod()
        peak = equity.cummax()
        dd = (equity - peak) / peak
        return dd.min()
    
    rolling['max_drawdown'] = returns.rolling(window).apply(rolling_max_dd)
    
    return rolling.dropna()
