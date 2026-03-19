"""
Parameter Calibration Module

Calibrates win probability parameters and trading thresholds
from backtest results using statistical analysis.

Key capabilities:
- Run backtests with different parameter values
- Record signal strength, confidence, outcome for each trade
- Calculate actual win rates by signal strength bucket
- Fit the win probability model
- Output calibrated parameters with confidence intervals
"""

import json
import numpy as np
import pandas as pd
import logging
from typing import Dict, List, Optional, Tuple
from dataclasses import dataclass
from datetime import datetime
from scipy import stats
from scipy.optimize import minimize


logger = logging.getLogger(__name__)


@dataclass
class CalibrationBucket:
    """Statistics for a signal strength bucket"""
    bucket_name: str
    bucket_range: Tuple[float, float]
    wins: int = 0
    losses: int = 0
    total_trades: int = 0
    win_rate: float = 0.0
    confidence_interval_low: float = 0.0
    confidence_interval_high: float = 0.0
    avg_pnl: float = 0.0
    avg_signal_strength: float = 0.0
    avg_confidence: float = 0.0


@dataclass
class CalibratedParameters:
    """Calibrated model parameters"""
    # Win probability model: P(win) = base + strength * strength_mult + confidence * conf_mult + confirmation * confirm_mult
    base_probability: float = 0.50
    strength_multiplier: float = 0.15
    confidence_multiplier: float = 0.10
    confirmation_multiplier: float = 0.05
    
    # Recommended thresholds
    min_signal_strength: float = 0.3
    min_confidence: float = 0.2
    min_expected_value: float = 0.002
    
    # Model fit statistics
    r_squared: float = 0.0
    mean_absolute_error: float = 0.0
    sample_size: int = 0
    
    # Calibration metadata
    training_start: str = ""
    training_end: str = ""
    validation_start: str = ""
    validation_end: str = ""
    
    def to_dict(self) -> Dict:
        return {
            'win_probability_model': {
                'base_probability': self.base_probability,
                'strength_multiplier': self.strength_multiplier,
                'confidence_multiplier': self.confidence_multiplier,
                'confirmation_multiplier': self.confirmation_multiplier
            },
            'recommended_thresholds': {
                'min_signal_strength': self.min_signal_strength,
                'min_confidence': self.min_confidence,
                'min_expected_value': self.min_expected_value
            },
            'model_statistics': {
                'r_squared': self.r_squared,
                'mean_absolute_error': self.mean_absolute_error,
                'sample_size': self.sample_size
            },
            'calibration_period': {
                'training_start': self.training_start,
                'training_end': self.training_end,
                'validation_start': self.validation_start,
                'validation_end': self.validation_end
            }
        }
    
    def save(self, filepath: str):
        """Save calibrated parameters to JSON file"""
        with open(filepath, 'w') as f:
            json.dump(self.to_dict(), f, indent=2)
        logger.info(f"Saved calibrated parameters to {filepath}")
    
    @classmethod
    def load(cls, filepath: str) -> 'CalibratedParameters':
        """Load calibrated parameters from JSON file"""
        with open(filepath, 'r') as f:
            data = json.load(f)
        
        params = cls()
        if 'win_probability_model' in data:
            params.base_probability = data['win_probability_model'].get('base_probability', 0.50)
            params.strength_multiplier = data['win_probability_model'].get('strength_multiplier', 0.15)
            params.confidence_multiplier = data['win_probability_model'].get('confidence_multiplier', 0.10)
            params.confirmation_multiplier = data['win_probability_model'].get('confirmation_multiplier', 0.05)
        
        if 'recommended_thresholds' in data:
            params.min_signal_strength = data['recommended_thresholds'].get('min_signal_strength', 0.3)
            params.min_confidence = data['recommended_thresholds'].get('min_confidence', 0.2)
            params.min_expected_value = data['recommended_thresholds'].get('min_expected_value', 0.002)
        
        if 'model_statistics' in data:
            params.r_squared = data['model_statistics'].get('r_squared', 0.0)
            params.mean_absolute_error = data['model_statistics'].get('mean_absolute_error', 0.0)
            params.sample_size = data['model_statistics'].get('sample_size', 0)
        
        if 'calibration_period' in data:
            params.training_start = data['calibration_period'].get('training_start', '')
            params.training_end = data['calibration_period'].get('training_end', '')
            params.validation_start = data['calibration_period'].get('validation_start', '')
            params.validation_end = data['calibration_period'].get('validation_end', '')
        
        return params


@dataclass
class ValidationResult:
    """Results from out-of-sample validation"""
    predicted_win_rate: float
    actual_win_rate: float
    calibration_error: float
    total_trades: int
    is_valid: bool
    profit_factor: float
    sharpe_ratio: float


class ParameterCalibrator:
    """
    Calibrates win probability parameters from backtest results.
    
    Process:
    1. Analyze trade results by signal strength buckets
    2. Calculate actual win rates
    3. Fit probability model using regression
    4. Validate on out-of-sample data
    5. Output calibrated parameters
    """
    
    def __init__(
        self,
        stop_loss_pct: float = 0.02,
        take_profit_pct: float = 0.04,
        min_trades_per_bucket: int = 30,
        confidence_level: float = 0.95
    ):
        """
        Initialize calibrator.
        
        Args:
            stop_loss_pct: Stop loss percentage for EV calculation
            take_profit_pct: Take profit percentage for EV calculation
            min_trades_per_bucket: Minimum trades needed per bucket
            confidence_level: Confidence level for intervals
        """
        self.stop_loss_pct = stop_loss_pct
        self.take_profit_pct = take_profit_pct
        self.min_trades_per_bucket = min_trades_per_bucket
        self.confidence_level = confidence_level
        
        # Results storage
        self.trade_data: List[Dict] = []
        self.buckets: Dict[str, CalibrationBucket] = {}
        self.calibrated_params: Optional[CalibratedParameters] = None
    
    def add_trade_results(self, trade_results: List) -> None:
        """
        Add trade results from backtest for analysis.
        
        Args:
            trade_results: List of TradeResult objects from CompositeSignalStrategy
        """
        for result in trade_results:
            signal = result.signal_record
            self.trade_data.append({
                'timestamp': signal.timestamp,
                'signal_type': signal.signal_type,
                'signal_strength': signal.signal_strength,
                'signal_confidence': signal.signal_confidence,
                'order_book_signal': signal.order_book_signal,
                'volume_signal': signal.volume_signal,
                'volume_confirmation': signal.volume_confirmation,
                'entry_price': signal.entry_price,
                'exit_price': result.exit_price,
                'outcome': result.outcome,
                'pnl_pct': result.pnl_pct,
                'hold_duration': result.hold_duration,
                'is_win': 1 if result.outcome == 'win' else 0
            })
        
        logger.info(f"Added {len(trade_results)} trade results. Total: {len(self.trade_data)}")
    
    def _calculate_wilson_confidence_interval(
        self, 
        wins: int, 
        total: int
    ) -> Tuple[float, float]:
        """
        Calculate Wilson score confidence interval for win rate.
        Better for small samples than normal approximation.
        """
        if total == 0:
            return (0.0, 1.0)
        
        p = wins / total
        z = stats.norm.ppf(1 - (1 - self.confidence_level) / 2)
        
        denominator = 1 + z**2 / total
        center = (p + z**2 / (2 * total)) / denominator
        spread = z * np.sqrt((p * (1 - p) + z**2 / (4 * total)) / total) / denominator
        
        return (float(max(0, center - spread)), float(min(1, center + spread)))
    
    def analyze_by_buckets(self) -> Dict[str, CalibrationBucket]:
        """
        Analyze trade results by signal strength buckets.
        
        Returns:
            Dictionary of bucket name to CalibrationBucket
        """
        if not self.trade_data:
            logger.warning("No trade data to analyze")
            return {}
        
        df = pd.DataFrame(self.trade_data)
        
        # Define buckets
        bucket_ranges = [
            ('0.30-0.40', 0.30, 0.40),
            ('0.40-0.50', 0.40, 0.50),
            ('0.50-0.60', 0.50, 0.60),
            ('0.60-0.70', 0.60, 0.70),
            ('0.70-0.80', 0.70, 0.80),
            ('0.80-1.00', 0.80, 1.00),
        ]
        
        self.buckets = {}
        
        for name, low, high in bucket_ranges:
            mask = (df['signal_strength'] >= low) & (df['signal_strength'] < high)
            bucket_df = df[mask]
            
            if len(bucket_df) == 0:
                continue
            
            wins = bucket_df['is_win'].sum()
            total = len(bucket_df)
            win_rate = wins / total if total > 0 else 0
            
            ci_low, ci_high = self._calculate_wilson_confidence_interval(wins, total)
            
            bucket = CalibrationBucket(
                bucket_name=name,
                bucket_range=(low, high),
                wins=int(wins),
                losses=total - int(wins),
                total_trades=total,
                win_rate=win_rate,
                confidence_interval_low=ci_low,
                confidence_interval_high=ci_high,
                avg_pnl=bucket_df['pnl_pct'].mean(),
                avg_signal_strength=bucket_df['signal_strength'].mean(),
                avg_confidence=bucket_df['signal_confidence'].mean()
            )
            
            self.buckets[name] = bucket
        
        return self.buckets
    
    def fit_probability_model(self) -> CalibratedParameters:
        """
        Fit win probability model to the trade data.
        
        Model: P(win) = base + strength * β1 + confidence * β2 + confirmation * β3
        
        Returns:
            CalibratedParameters with fitted values
        """
        if not self.trade_data:
            logger.error("No trade data to fit model")
            return CalibratedParameters()
        
        df = pd.DataFrame(self.trade_data)
        
        # Prepare features
        X = df[['signal_strength', 'signal_confidence', 'volume_confirmation']].values
        y = df['is_win'].values
        
        # Add constant term for base probability
        X_with_const = np.column_stack([np.ones(len(X)), X])
        
        # Use logistic-like bounded regression
        # We want to minimize prediction error while keeping probabilities in [0,1]
        
        def objective(params):
            """Objective function: MSE between predicted and actual win rates"""
            base, b1, b2, b3 = params
            predictions = base + b1 * X[:, 0] + b2 * X[:, 1] + b3 * X[:, 2]
            predictions = np.clip(predictions, 0.01, 0.99)  # Keep in valid range
            mse = np.mean((predictions - y) ** 2)
            return mse
        
        # Initial guess
        x0 = [0.5, 0.2, 0.1, 0.05]
        
        # Bounds for parameters
        bounds = [
            (0.3, 0.6),   # base probability
            (0.0, 0.5),   # strength multiplier
            (0.0, 0.3),   # confidence multiplier
            (0.0, 0.2)    # confirmation multiplier
        ]
        
        # Optimize
        result = minimize(objective, x0, method='L-BFGS-B', bounds=bounds)
        
        base, strength_mult, conf_mult, confirm_mult = result.x
        
        # Calculate R-squared
        predictions = base + strength_mult * X[:, 0] + conf_mult * X[:, 1] + confirm_mult * X[:, 2]
        predictions = np.clip(predictions, 0.01, 0.99)
        
        ss_res = np.sum((y - predictions) ** 2)
        y_array = np.asarray(y)
        ss_tot = np.sum((y_array - np.mean(y_array)) ** 2)
        r_squared = 1 - (ss_res / ss_tot) if ss_tot > 0 else 0
        
        # Calculate MAE
        mae = np.mean(np.abs(y - predictions))
        
        # Determine optimal thresholds
        min_strength = self._find_optimal_threshold(df, 'signal_strength', base, strength_mult)
        min_confidence = self._find_optimal_threshold(df, 'signal_confidence', base, conf_mult)
        
        # Calculate minimum expected value
        avg_win_prob = base + strength_mult * 0.5 + conf_mult * 0.5
        min_ev = self._calculate_min_ev(avg_win_prob)
        
        # Get date range
        timestamps = df['timestamp']
        start_date = datetime.fromtimestamp(timestamps.min()).strftime('%Y-%m-%d')
        end_date = datetime.fromtimestamp(timestamps.max()).strftime('%Y-%m-%d')
        
        self.calibrated_params = CalibratedParameters(
            base_probability=round(base, 4),
            strength_multiplier=round(strength_mult, 4),
            confidence_multiplier=round(conf_mult, 4),
            confirmation_multiplier=round(confirm_mult, 4),
            min_signal_strength=round(min_strength, 2),
            min_confidence=round(min_confidence, 2),
            min_expected_value=round(min_ev, 4),
            r_squared=round(r_squared, 4),
            mean_absolute_error=round(mae, 4),
            sample_size=len(df),
            training_start=start_date,
            training_end=end_date
        )
        
        return self.calibrated_params
    
    def _find_optimal_threshold(
        self, 
        df: pd.DataFrame, 
        column: str,
        base: float,
        multiplier: float
    ) -> float:
        """Find optimal threshold where expected value becomes positive"""
        thresholds = np.arange(0.1, 0.9, 0.05)
        
        for threshold in thresholds:
            subset = df[df[column] >= threshold]
            if len(subset) < self.min_trades_per_bucket:
                continue
            
            win_rate = subset['is_win'].mean()
            ev = win_rate * self.take_profit_pct - (1 - win_rate) * self.stop_loss_pct
            
            if ev > 0.001:  # Positive expected value
                return threshold
        
        return 0.3  # Default
    
    def _calculate_min_ev(self, win_probability: float) -> float:
        """Calculate expected value given win probability"""
        ev = win_probability * self.take_profit_pct - (1 - win_probability) * self.stop_loss_pct
        return max(0.001, ev)  # At least 0.1% EV required
    
    def validate_on_data(self, validation_results: List) -> ValidationResult:
        """
        Validate calibrated parameters on out-of-sample data.
        
        Args:
            validation_results: Trade results from validation period
            
        Returns:
            ValidationResult with comparison metrics
        """
        if not self.calibrated_params:
            logger.error("Must calibrate parameters before validation")
            return ValidationResult(0, 0, 1.0, 0, False, 0, 0)
        
        if not validation_results:
            logger.error("No validation data provided")
            return ValidationResult(0, 0, 1.0, 0, False, 0, 0)
        
        # Convert to DataFrame
        val_data = []
        for result in validation_results:
            signal = result.signal_record
            val_data.append({
                'signal_strength': signal.signal_strength,
                'signal_confidence': signal.signal_confidence,
                'volume_confirmation': signal.volume_confirmation,
                'is_win': 1 if result.outcome == 'win' else 0,
                'pnl_pct': result.pnl_pct
            })
        
        df = pd.DataFrame(val_data)
        
        # Predict win probability using calibrated model
        predictions = (
            self.calibrated_params.base_probability +
            self.calibrated_params.strength_multiplier * df['signal_strength'] +
            self.calibrated_params.confidence_multiplier * df['signal_confidence'] +
            self.calibrated_params.confirmation_multiplier * df['volume_confirmation']
        )
        predictions = np.clip(predictions, 0.01, 0.99)
        
        predicted_win_rate = predictions.mean()
        actual_win_rate = df['is_win'].mean()
        calibration_error = abs(predicted_win_rate - actual_win_rate)
        
        # Calculate profit factor
        winning_trades = df[df['pnl_pct'] > 0]['pnl_pct'].sum()
        losing_trades = abs(df[df['pnl_pct'] < 0]['pnl_pct'].sum())
        profit_factor = winning_trades / losing_trades if losing_trades > 0 else 0
        
        # Calculate Sharpe ratio (simplified)
        returns = df['pnl_pct']
        sharpe = (returns.mean() / returns.std()) * np.sqrt(252) if returns.std() > 0 else 0
        
        # Update calibrated params with validation period
        if len(val_data) > 0:
            timestamps = [r.signal_record.timestamp for r in validation_results]
            self.calibrated_params.validation_start = datetime.fromtimestamp(min(timestamps)).strftime('%Y-%m-%d')
            self.calibrated_params.validation_end = datetime.fromtimestamp(max(timestamps)).strftime('%Y-%m-%d')
        
        is_valid = calibration_error < 0.05  # Less than 5% error
        
        return ValidationResult(
            predicted_win_rate=round(predicted_win_rate, 4),
            actual_win_rate=round(actual_win_rate, 4),
            calibration_error=round(calibration_error, 4),
            total_trades=len(df),
            is_valid=is_valid,
            profit_factor=round(profit_factor, 4),
            sharpe_ratio=round(sharpe, 4)
        )
    
    def generate_report(self) -> str:
        """Generate human-readable calibration report"""
        lines = [
            "=" * 70,
            "PARAMETER CALIBRATION REPORT",
            "=" * 70,
            ""
        ]
        
        if self.calibrated_params:
            lines.extend([
                "CALIBRATED PARAMETERS:",
                "-" * 40,
                f"  Base Win Probability: {self.calibrated_params.base_probability:.4f}",
                f"  Strength Multiplier:  {self.calibrated_params.strength_multiplier:.4f}",
                f"  Confidence Multiplier: {self.calibrated_params.confidence_multiplier:.4f}",
                f"  Confirmation Multiplier: {self.calibrated_params.confirmation_multiplier:.4f}",
                "",
                "RECOMMENDED THRESHOLDS:",
                "-" * 40,
                f"  Min Signal Strength: {self.calibrated_params.min_signal_strength:.2f}",
                f"  Min Confidence: {self.calibrated_params.min_confidence:.2f}",
                f"  Min Expected Value: {self.calibrated_params.min_expected_value:.4f}",
                "",
                "MODEL FIT STATISTICS:",
                "-" * 40,
                f"  R-squared: {self.calibrated_params.r_squared:.4f}",
                f"  Mean Absolute Error: {self.calibrated_params.mean_absolute_error:.4f}",
                f"  Sample Size: {self.calibrated_params.sample_size:,}",
                "",
                "FORMULA:",
                "-" * 40,
                f"  P(win) = {self.calibrated_params.base_probability:.3f} + "
                f"({self.calibrated_params.strength_multiplier:.3f} × strength) + "
                f"({self.calibrated_params.confidence_multiplier:.3f} × confidence) + "
                f"({self.calibrated_params.confirmation_multiplier:.3f} × confirmation)",
                ""
            ])
        
        if self.buckets:
            lines.extend([
                "WIN RATES BY SIGNAL STRENGTH BUCKET:",
                "-" * 70,
                f"{'Bucket':<12} {'Win Rate':>10} {'95% CI':>20} {'Trades':>10} {'Avg PnL':>10}",
                "-" * 70
            ])
            
            for name, bucket in sorted(self.buckets.items()):
                ci_str = f"[{bucket.confidence_interval_low:.1%}, {bucket.confidence_interval_high:.1%}]"
                lines.append(
                    f"{bucket.bucket_name:<12} {bucket.win_rate:>10.1%} {ci_str:>20} "
                    f"{bucket.total_trades:>10} {bucket.avg_pnl:>10.2%}"
                )
            
            lines.append("")
        
        lines.append("=" * 70)
        
        return "\n".join(lines)
    
    def estimate_win_probability(
        self,
        signal_strength: float,
        signal_confidence: float,
        volume_confirmation: float
    ) -> float:
        """
        Estimate win probability for a given signal using calibrated model.
        
        Args:
            signal_strength: Signal strength (0-1)
            signal_confidence: Signal confidence (0-1)
            volume_confirmation: Volume confirmation score (-1 to 1)
            
        Returns:
            Estimated win probability (0-1)
        """
        if not self.calibrated_params:
            logger.warning("Using default parameters - model not calibrated")
            return 0.5
        
        prob = (
            self.calibrated_params.base_probability +
            self.calibrated_params.strength_multiplier * signal_strength +
            self.calibrated_params.confidence_multiplier * signal_confidence +
            self.calibrated_params.confirmation_multiplier * max(0, volume_confirmation)
        )
        
        return np.clip(prob, 0.01, 0.99)
    
    def calculate_expected_value(
        self,
        signal_strength: float,
        signal_confidence: float,
        volume_confirmation: float
    ) -> Tuple[float, bool]:
        """
        Calculate expected value for a potential trade.
        
        Returns:
            (expected_value, should_trade)
        """
        win_prob = self.estimate_win_probability(
            signal_strength, signal_confidence, volume_confirmation
        )
        
        ev = win_prob * self.take_profit_pct - (1 - win_prob) * self.stop_loss_pct
        
        should_trade = (
            ev > self.calibrated_params.min_expected_value and
            signal_strength >= self.calibrated_params.min_signal_strength and
            signal_confidence >= self.calibrated_params.min_confidence
        ) if self.calibrated_params else ev > 0.002
        
        return ev, should_trade
