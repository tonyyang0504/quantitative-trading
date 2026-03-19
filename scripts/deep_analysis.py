#!/usr/bin/env python3
"""Deep analysis of backtest results: time patterns, signals, market regime correlations."""

import pandas as pd
import numpy as np
from pathlib import Path

def deep_analysis(metrics_file: str):
    """Perform deep analysis on backtest results."""
    
    trades_file = metrics_file.replace('metrics', 'trades')
    
    metrics = pd.read_csv(metrics_file)
    trades = pd.read_csv(trades_file)
    
    print("=" * 80)
    print("DEEP ANALYSIS: TIME, SIGNALS, MARKET REGIME, CORRELATIONS")
    print("=" * 80)
    print(f"Total trades: {len(trades):,}")
    print(f"Columns available: {trades.columns.tolist()}")
    
    # ========================================
    # 1. HOUR OF DAY ANALYSIS
    # ========================================
    print("\n" + "=" * 80)
    print("1. PERFORMANCE BY HOUR OF DAY (UTC)")
    print("=" * 80)
    
    if 'timestamp' in trades.columns:
        trades['hour'] = pd.to_datetime(trades['timestamp']).dt.hour
        
        hour_stats = []
        for hour in range(24):
            hour_trades = trades[trades['hour'] == hour]
            if len(hour_trades) > 0:
                hour_stats.append({
                    'hour': hour,
                    'trades': len(hour_trades),
                    'total_pnl': hour_trades['pnl_pct'].sum() * 100,
                    'avg_pnl': hour_trades['pnl_pct'].mean() * 100,
                    'win_rate': (hour_trades['pnl_pct'] > 0).mean() * 100
                })
        
        hour_df = pd.DataFrame(hour_stats)
        print("\n{:>6} {:>8} {:>10} {:>10} {:>10}".format('Hour', 'Trades', 'TotalPnL%', 'AvgPnL%', 'WinRate%'))
        print("-" * 50)
        for _, row in hour_df.iterrows():
            print("{:>6} {:>8} {:>10.2f} {:>10.4f} {:>10.1f}".format(
                f"{int(row['hour']):02d}:00", int(row['trades']), 
                row['total_pnl'], row['avg_pnl'], row['win_rate']
            ))
        
        best_hour = hour_df.loc[hour_df['total_pnl'].idxmax()]
        worst_hour = hour_df.loc[hour_df['total_pnl'].idxmin()]
        print(f"\nBest hour: {int(best_hour['hour']):02d}:00 (PnL: {best_hour['total_pnl']:.2f}%, {int(best_hour['trades'])} trades)")
        print(f"Worst hour: {int(worst_hour['hour']):02d}:00 (PnL: {worst_hour['total_pnl']:.2f}%, {int(worst_hour['trades'])} trades)")
    
    # ========================================
    # 2. MARKET REGIME ANALYSIS
    # ========================================
    print("\n" + "=" * 80)
    print("2. PERFORMANCE BY MARKET REGIME")
    print("=" * 80)
    
    if 'market_regime' in trades.columns:
        regime_stats = []
        for regime in trades['market_regime'].unique():
            regime_trades = trades[trades['market_regime'] == regime]
            regime_stats.append({
                'regime': regime,
                'trades': len(regime_trades),
                'total_pnl': regime_trades['pnl_pct'].sum() * 100,
                'avg_pnl': regime_trades['pnl_pct'].mean() * 100,
                'win_rate': (regime_trades['pnl_pct'] > 0).mean() * 100,
                'avg_hold': regime_trades['hold_duration_seconds'].mean() if 'hold_duration_seconds' in regime_trades.columns else 0
            })
        
        regime_df = pd.DataFrame(regime_stats).sort_values('total_pnl', ascending=False)
        print("\n{:<15} {:>8} {:>10} {:>10} {:>10} {:>10}".format(
            'Regime', 'Trades', 'TotalPnL%', 'AvgPnL%', 'WinRate%', 'AvgHold(s)'))
        print("-" * 70)
        for _, row in regime_df.iterrows():
            print("{:<15} {:>8} {:>10.2f} {:>10.4f} {:>10.1f} {:>10.1f}".format(
                str(row['regime'])[:15], int(row['trades']), 
                row['total_pnl'], row['avg_pnl'], row['win_rate'], row['avg_hold']
            ))
    else:
        print("Market regime column not found in trades data.")
    
    # ========================================
    # 3. SIGNAL STRENGTH ANALYSIS
    # ========================================
    print("\n" + "=" * 80)
    print("3. SIGNAL STRENGTH vs PERFORMANCE")
    print("=" * 80)
    
    signal_cols = ['combined_strength', 'confidence', 'order_book_signal', 'volume_signal', 'volume_confirmation']
    available_signals = [c for c in signal_cols if c in trades.columns]
    
    if available_signals:
        for signal_col in available_signals:
            print(f"\n--- {signal_col} ---")
            
            # Correlation with PnL
            corr = trades[[signal_col, 'pnl_pct']].corr().iloc[0, 1]
            print(f"Correlation with PnL: {corr:.4f}")
            
            # Bin by signal strength - handle duplicates gracefully
            try:
                trades[f'{signal_col}_bin'] = pd.qcut(trades[signal_col], q=4, labels=['Q1(Low)', 'Q2', 'Q3', 'Q4(High)'], duplicates='drop')
            except ValueError:
                # If can't create 4 bins, try 3
                try:
                    trades[f'{signal_col}_bin'] = pd.qcut(trades[signal_col], q=3, labels=['Low', 'Medium', 'High'], duplicates='drop')
                except:
                    print(f"  Could not bin {signal_col}")
                    continue
            
            bin_stats = []
            for bin_name in trades[f'{signal_col}_bin'].unique():
                bin_trades = trades[trades[f'{signal_col}_bin'] == bin_name]
                if len(bin_trades) > 0:
                    bin_stats.append({
                        'bin': str(bin_name),
                        'trades': len(bin_trades),
                        'total_pnl': bin_trades['pnl_pct'].sum() * 100,
                        'avg_pnl': bin_trades['pnl_pct'].mean() * 100,
                        'win_rate': (bin_trades['pnl_pct'] > 0).mean() * 100,
                        'signal_range': f"{bin_trades[signal_col].min():.3f}-{bin_trades[signal_col].max():.3f}"
                    })
            
            if bin_stats:
                print("{:<12} {:>8} {:>10} {:>10} {:>10} {:>18}".format(
                    'Quartile', 'Trades', 'TotalPnL%', 'AvgPnL%', 'WinRate%', 'Signal Range'))
                print("-" * 75)
                for stat in sorted(bin_stats, key=lambda x: x['bin']):
                    print("{:<12} {:>8} {:>10.2f} {:>10.4f} {:>10.1f} {:>18}".format(
                        stat['bin'], stat['trades'], stat['total_pnl'], 
                        stat['avg_pnl'], stat['win_rate'], stat['signal_range']
                    ))
    else:
        print("No signal columns found in trades data.")
    
    # ========================================
    # 4. VOLATILITY ANALYSIS
    # ========================================
    print("\n" + "=" * 80)
    print("4. VOLATILITY vs PERFORMANCE")
    print("=" * 80)
    
    if 'volatility' in trades.columns:
        # Correlation
        corr = trades[['volatility', 'pnl_pct']].corr().iloc[0, 1]
        print(f"Correlation (Volatility vs PnL): {corr:.4f}")
        
        # Bin by volatility
        trades['vol_bin'] = pd.qcut(trades['volatility'], q=4, labels=['Low', 'Med-Low', 'Med-High', 'High'], duplicates='drop')
        
        vol_stats = []
        for vol_level in ['Low', 'Med-Low', 'Med-High', 'High']:
            vol_trades = trades[trades['vol_bin'] == vol_level]
            if len(vol_trades) > 0:
                vol_stats.append({
                    'level': vol_level,
                    'trades': len(vol_trades),
                    'total_pnl': vol_trades['pnl_pct'].sum() * 100,
                    'avg_pnl': vol_trades['pnl_pct'].mean() * 100,
                    'win_rate': (vol_trades['pnl_pct'] > 0).mean() * 100
                })
        
        print("\n{:<12} {:>8} {:>10} {:>10} {:>10}".format('Volatility', 'Trades', 'TotalPnL%', 'AvgPnL%', 'WinRate%'))
        print("-" * 55)
        for stat in vol_stats:
            print("{:<12} {:>8} {:>10.2f} {:>10.4f} {:>10.1f}".format(
                stat['level'], stat['trades'], stat['total_pnl'], stat['avg_pnl'], stat['win_rate']
            ))
    else:
        print("Volatility column not found.")
    
    # ========================================
    # 5. RISK LEVEL ANALYSIS
    # ========================================
    print("\n" + "=" * 80)
    print("5. RISK LEVEL vs PERFORMANCE")
    print("=" * 80)
    
    if 'risk_level' in trades.columns:
        risk_stats = []
        for level in sorted(trades['risk_level'].unique()):
            level_trades = trades[trades['risk_level'] == level]
            risk_stats.append({
                'level': level,
                'trades': len(level_trades),
                'total_pnl': level_trades['pnl_pct'].sum() * 100,
                'avg_pnl': level_trades['pnl_pct'].mean() * 100,
                'win_rate': (level_trades['pnl_pct'] > 0).mean() * 100
            })
        
        print("\n{:<12} {:>8} {:>10} {:>10} {:>10}".format('Risk Level', 'Trades', 'TotalPnL%', 'AvgPnL%', 'WinRate%'))
        print("-" * 55)
        for stat in risk_stats:
            print("{:<12} {:>8} {:>10.2f} {:>10.4f} {:>10.1f}".format(
                stat['level'], stat['trades'], stat['total_pnl'], stat['avg_pnl'], stat['win_rate']
            ))
    else:
        print("Risk level column not found.")
    
    # ========================================
    # 6. DYNAMIC TP/SL ANALYSIS
    # ========================================
    print("\n" + "=" * 80)
    print("6. DYNAMIC TP/SL EFFECTIVENESS")
    print("=" * 80)
    
    tp_cols = ['take_profit_pct', 'stop_loss_pct', 'dynamic_tp', 'dynamic_sl']
    available_tp = [c for c in tp_cols if c in trades.columns]
    
    if available_tp:
        for col in available_tp:
            print(f"\n{col}:")
            print(f"  Mean: {trades[col].mean()*100:.4f}%")
            print(f"  Std:  {trades[col].std()*100:.4f}%")
            print(f"  Min:  {trades[col].min()*100:.4f}%")
            print(f"  Max:  {trades[col].max()*100:.4f}%")
            
            # Correlation with outcome
            corr = trades[[col, 'pnl_pct']].corr().iloc[0, 1]
            print(f"  Correlation with PnL: {corr:.4f}")
    else:
        print("No TP/SL columns found.")
    
    # ========================================
    # 7. HOLD DURATION ANALYSIS
    # ========================================
    print("\n" + "=" * 80)
    print("7. HOLD DURATION vs PERFORMANCE")
    print("=" * 80)
    
    if 'hold_duration_seconds' in trades.columns:
        # Bin by duration
        trades['duration_bin'] = pd.cut(trades['hold_duration_seconds'], 
            bins=[0, 60, 180, 300, 600, float('inf')],
            labels=['<1min', '1-3min', '3-5min', '5-10min', '>10min'])
        
        dur_stats = []
        for dur in ['<1min', '1-3min', '3-5min', '5-10min', '>10min']:
            dur_trades = trades[trades['duration_bin'] == dur]
            if len(dur_trades) > 0:
                dur_stats.append({
                    'duration': dur,
                    'trades': len(dur_trades),
                    'total_pnl': dur_trades['pnl_pct'].sum() * 100,
                    'avg_pnl': dur_trades['pnl_pct'].mean() * 100,
                    'win_rate': (dur_trades['pnl_pct'] > 0).mean() * 100
                })
        
        print("\n{:<12} {:>8} {:>10} {:>10} {:>10}".format('Duration', 'Trades', 'TotalPnL%', 'AvgPnL%', 'WinRate%'))
        print("-" * 55)
        for stat in dur_stats:
            print("{:<12} {:>8} {:>10.2f} {:>10.4f} {:>10.1f}".format(
                stat['duration'], stat['trades'], stat['total_pnl'], stat['avg_pnl'], stat['win_rate']
            ))
        
        # Correlation
        corr = trades[['hold_duration_seconds', 'pnl_pct']].corr().iloc[0, 1]
        print(f"\nCorrelation (Duration vs PnL): {corr:.4f}")
    
    # ========================================
    # 8. DAY OF WEEK ANALYSIS
    # ========================================
    print("\n" + "=" * 80)
    print("8. PERFORMANCE BY DAY OF WEEK")
    print("=" * 80)
    
    if 'timestamp' in trades.columns:
        trades['day_of_week'] = pd.to_datetime(trades['timestamp']).dt.day_name()
        
        day_order = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']
        day_stats = []
        for day in day_order:
            day_trades = trades[trades['day_of_week'] == day]
            if len(day_trades) > 0:
                day_stats.append({
                    'day': day,
                    'trades': len(day_trades),
                    'total_pnl': day_trades['pnl_pct'].sum() * 100,
                    'avg_pnl': day_trades['pnl_pct'].mean() * 100,
                    'win_rate': (day_trades['pnl_pct'] > 0).mean() * 100
                })
        
        print("\n{:<12} {:>8} {:>10} {:>10} {:>10}".format('Day', 'Trades', 'TotalPnL%', 'AvgPnL%', 'WinRate%'))
        print("-" * 55)
        for stat in day_stats:
            print("{:<12} {:>8} {:>10.2f} {:>10.4f} {:>10.1f}".format(
                stat['day'], stat['trades'], stat['total_pnl'], stat['avg_pnl'], stat['win_rate']
            ))
    
    # ========================================
    # 9. CORRELATION MATRIX
    # ========================================
    print("\n" + "=" * 80)
    print("9. CORRELATION MATRIX (Key Factors vs PnL)")
    print("=" * 80)
    
    corr_cols = ['pnl_pct', 'combined_strength', 'confidence', 'order_book_signal', 
                 'volume_signal', 'volatility', 'hold_duration_seconds']
    available_corr = [c for c in corr_cols if c in trades.columns]
    
    if len(available_corr) > 1:
        corr_matrix = trades[available_corr].corr()
        
        # Print correlations with pnl_pct
        print("\nCorrelations with PnL:")
        pnl_corrs = corr_matrix['pnl_pct'].drop('pnl_pct').sort_values(key=abs, ascending=False)
        for col, corr in pnl_corrs.items():
            indicator = "+" if corr > 0 else ""
            strength = "STRONG" if abs(corr) > 0.1 else "WEAK" if abs(corr) > 0.05 else "NONE"
            print(f"  {col:<25}: {indicator}{corr:.4f} ({strength})")
    
    # ========================================
    # 10. KEY INSIGHTS SUMMARY
    # ========================================
    print("\n" + "=" * 80)
    print("KEY INSIGHTS SUMMARY")
    print("=" * 80)
    
    insights = []
    
    # Time-based insights
    if 'hour' in trades.columns:
        profitable_hours = hour_df[hour_df['total_pnl'] > 0]['hour'].tolist()
        losing_hours = hour_df[hour_df['total_pnl'] < 0]['hour'].tolist()
        insights.append(f"Profitable hours: {len(profitable_hours)}/24, Losing hours: {len(losing_hours)}/24")
    
    # Market regime insights
    if 'market_regime' in trades.columns:
        best_regime = regime_df.iloc[0]
        insights.append(f"Best regime: {best_regime['regime']} (PnL: {best_regime['total_pnl']:.2f}%)")
    
    # Signal insights
    if 'combined_strength' in trades.columns:
        high_signal = trades[trades['combined_strength'] > trades['combined_strength'].median()]
        low_signal = trades[trades['combined_strength'] <= trades['combined_strength'].median()]
        insights.append(f"High signal PnL: {high_signal['pnl_pct'].sum()*100:.2f}%, Low signal PnL: {low_signal['pnl_pct'].sum()*100:.2f}%")
    
    for i, insight in enumerate(insights, 1):
        print(f"{i}. {insight}")
    
    return trades, metrics


if __name__ == "__main__":
    import sys
    
    results_dir = Path("D:/quantitative_trading/results")
    metrics_files = sorted(results_dir.glob("backtest_metrics_*.csv"), reverse=True)
    
    if len(sys.argv) > 1:
        metrics_file = sys.argv[1]
    elif metrics_files:
        metrics_file = str(metrics_files[0])
    else:
        print("No metrics file found!")
        sys.exit(1)
    
    print(f"Analyzing: {metrics_file}\n")
    deep_analysis(metrics_file)
