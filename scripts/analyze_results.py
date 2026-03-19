#!/usr/bin/env python3
"""Analyze backtest results to identify insights for aggregate view improvements."""

import pandas as pd
import numpy as np
from pathlib import Path

def analyze_backtest_results(metrics_file: str):
    """Analyze backtest metrics and provide insights."""
    
    metrics = pd.read_csv(metrics_file)
    
    print("=" * 80)
    print("BACKTEST RESULTS ANALYSIS")
    print("=" * 80)
    print(f"\nTotal datasets: {len(metrics)}")
    print(f"Total trades: {int(metrics['total_trades'].sum()):,}")
    print(f"Total duration: {metrics['duration_hours'].sum():.1f} hours")
    
    # Extract symbol from dataset name
    metrics['symbol'] = metrics['dataset'].str.extract(r'^([a-z]+fdusd)')[0].str.upper()
    
    # ========================================
    # 1. OVERALL PERFORMANCE
    # ========================================
    print("\n" + "=" * 80)
    print("1. OVERALL PERFORMANCE")
    print("=" * 80)
    
    total_pnl = metrics['total_pnl_pct'].sum() * 100
    avg_win_rate = (metrics['win_rate'] * metrics['total_trades']).sum() / metrics['total_trades'].sum()
    profitable_count = (metrics['total_pnl_pct'] > 0).sum()
    
    print(f"Total PnL: {total_pnl:.2f}%")
    print(f"Weighted Avg Win Rate: {avg_win_rate:.2f}%")
    print(f"Profitable datasets: {profitable_count}/{len(metrics)} ({profitable_count/len(metrics)*100:.1f}%)")
    print(f"Avg PnL per dataset: {total_pnl/len(metrics):.3f}%")
    
    # ========================================
    # 2. PERFORMANCE BY SYMBOL
    # ========================================
    print("\n" + "=" * 80)
    print("2. PERFORMANCE BY SYMBOL")
    print("=" * 80)
    
    by_symbol = metrics.groupby('symbol').agg({
        'total_trades': 'sum',
        'total_pnl_pct': 'sum',
        'duration_hours': 'sum',
        'dataset': 'count',
        'win_rate': 'mean',
        'sharpe_ratio': 'mean',
        'max_drawdown_pct': 'max'
    }).rename(columns={'dataset': 'num_datasets'})
    
    by_symbol['pnl_pct'] = by_symbol['total_pnl_pct'] * 100
    by_symbol['trades_per_hour'] = by_symbol['total_trades'] / by_symbol['duration_hours']
    by_symbol = by_symbol.sort_values('pnl_pct', ascending=False)
    
    print("\n{:<12} {:>8} {:>10} {:>10} {:>10} {:>10} {:>10}".format(
        'Symbol', 'Trades', 'PnL%', 'WinRate%', 'Sharpe', 'MaxDD%', 'Trades/h'
    ))
    print("-" * 80)
    for sym, row in by_symbol.iterrows():
        print("{:<12} {:>8,} {:>10.2f} {:>10.2f} {:>10.2f} {:>10.2f} {:>10.2f}".format(
            sym, int(row['total_trades']), row['pnl_pct'], 
            row['win_rate'], row['sharpe_ratio'], row['max_drawdown_pct']*100, row['trades_per_hour']
        ))
    
    # ========================================
    # 3. TOP/BOTTOM PERFORMERS
    # ========================================
    print("\n" + "=" * 80)
    print("3. TOP 10 BEST PERFORMING DATASETS")
    print("=" * 80)
    
    top10 = metrics.nlargest(10, 'total_pnl_pct')
    print("\n{:<50} {:>8} {:>8} {:>10}".format('Dataset', 'Trades', 'WinRate', 'PnL%'))
    print("-" * 80)
    for _, row in top10.iterrows():
        ds_name = row['dataset'][:48] if len(row['dataset']) > 48 else row['dataset']
        print("{:<50} {:>8} {:>8.1f} {:>10.3f}".format(
            ds_name, int(row['total_trades']), row['win_rate'], row['total_pnl_pct']*100
        ))
    
    print("\n" + "=" * 80)
    print("4. TOP 10 WORST PERFORMING DATASETS")
    print("=" * 80)
    
    worst10 = metrics.nsmallest(10, 'total_pnl_pct')
    print("\n{:<50} {:>8} {:>8} {:>10}".format('Dataset', 'Trades', 'WinRate', 'PnL%'))
    print("-" * 80)
    for _, row in worst10.iterrows():
        ds_name = row['dataset'][:48] if len(row['dataset']) > 48 else row['dataset']
        print("{:<50} {:>8} {:>8.1f} {:>10.3f}".format(
            ds_name, int(row['total_trades']), row['win_rate'], row['total_pnl_pct']*100
        ))
    
    # ========================================
    # 4. WIN RATE VS PNL CORRELATION
    # ========================================
    print("\n" + "=" * 80)
    print("5. WIN RATE ANALYSIS")
    print("=" * 80)
    
    # Group by win rate ranges
    metrics['win_rate_bucket'] = pd.cut(metrics['win_rate'], 
        bins=[0, 40, 45, 50, 55, 60, 100],
        labels=['0-40%', '40-45%', '45-50%', '50-55%', '55-60%', '60%+'])
    
    wr_analysis = metrics.groupby('win_rate_bucket', observed=True).agg({
        'total_pnl_pct': ['sum', 'mean', 'count'],
        'total_trades': 'sum'
    })
    wr_analysis.columns = ['total_pnl', 'avg_pnl', 'count', 'trades']
    wr_analysis['total_pnl'] *= 100
    wr_analysis['avg_pnl'] *= 100
    
    print("\n{:<12} {:>8} {:>10} {:>10} {:>10}".format('WinRate', 'Count', 'TotalPnL%', 'AvgPnL%', 'Trades'))
    print("-" * 60)
    for bucket, row in wr_analysis.iterrows():
        print("{:<12} {:>8} {:>10.2f} {:>10.3f} {:>10,}".format(
            str(bucket), int(row['count']), row['total_pnl'], row['avg_pnl'], int(row['trades'])
        ))
    
    # ========================================
    # 5. DURATION ANALYSIS
    # ========================================
    print("\n" + "=" * 80)
    print("6. DURATION ANALYSIS")
    print("=" * 80)
    
    metrics['duration_bucket'] = pd.cut(metrics['duration_hours'],
        bins=[0, 10, 25, 50, 100, 200],
        labels=['0-10h', '10-25h', '25-50h', '50-100h', '100h+'])
    
    dur_analysis = metrics.groupby('duration_bucket', observed=True).agg({
        'total_pnl_pct': ['sum', 'mean', 'count'],
        'total_trades': 'sum'
    })
    dur_analysis.columns = ['total_pnl', 'avg_pnl', 'count', 'trades']
    dur_analysis['total_pnl'] *= 100
    dur_analysis['avg_pnl'] *= 100
    
    print("\n{:<12} {:>8} {:>10} {:>10} {:>10}".format('Duration', 'Count', 'TotalPnL%', 'AvgPnL%', 'Trades'))
    print("-" * 60)
    for bucket, row in dur_analysis.iterrows():
        print("{:<12} {:>8} {:>10.2f} {:>10.3f} {:>10,}".format(
            str(bucket), int(row['count']), row['total_pnl'], row['avg_pnl'], int(row['trades'])
        ))
    
    # ========================================
    # 6. EXIT REASON ANALYSIS (from trades file)
    # ========================================
    trades_file = metrics_file.replace('metrics', 'trades')
    if Path(trades_file).exists():
        print("\n" + "=" * 80)
        print("7. EXIT REASON ANALYSIS")
        print("=" * 80)
        
        trades = pd.read_csv(trades_file)
        
        if 'exit_reason' in trades.columns and 'pnl_pct' in trades.columns:
            exit_analysis = trades.groupby('exit_reason').agg({
                'pnl_pct': ['count', 'sum', 'mean'],
                'hold_duration_seconds': 'mean'
            })
            exit_analysis.columns = ['count', 'total_pnl', 'avg_pnl', 'avg_duration']
            exit_analysis['total_pnl'] *= 100
            exit_analysis['avg_pnl'] *= 100
            exit_analysis['pct_of_trades'] = exit_analysis['count'] / exit_analysis['count'].sum() * 100
            exit_analysis = exit_analysis.sort_values('count', ascending=False)
            
            print("\n{:<20} {:>8} {:>8} {:>10} {:>10} {:>10}".format(
                'Exit Reason', 'Count', '%Total', 'TotalPnL%', 'AvgPnL%', 'AvgDur(s)'
            ))
            print("-" * 70)
            for reason, row in exit_analysis.iterrows():
                print("{:<20} {:>8,} {:>8.1f} {:>10.2f} {:>10.3f} {:>10.1f}".format(
                    str(reason)[:20], int(row['count']), row['pct_of_trades'],
                    row['total_pnl'], row['avg_pnl'], row['avg_duration']
                ))
    
    # ========================================
    # 7. LONG VS SHORT ANALYSIS
    # ========================================
    if Path(trades_file).exists():
        print("\n" + "=" * 80)
        print("8. LONG VS SHORT ANALYSIS")
        print("=" * 80)
        
        if 'side' in trades.columns:
            side_analysis = trades.groupby('side').agg({
                'pnl_pct': ['count', 'sum', 'mean'],
            })
            side_analysis.columns = ['count', 'total_pnl', 'avg_pnl']
            side_analysis['total_pnl'] *= 100
            side_analysis['avg_pnl'] *= 100
            side_analysis['win_rate'] = trades.groupby('side').apply(
                lambda x: (x['pnl_pct'] > 0).sum() / len(x) * 100
            )
            
            print("\n{:<10} {:>10} {:>12} {:>12} {:>12}".format(
                'Side', 'Count', 'TotalPnL%', 'AvgPnL%', 'WinRate%'
            ))
            print("-" * 60)
            for side, row in side_analysis.iterrows():
                print("{:<10} {:>10,} {:>12.2f} {:>12.3f} {:>12.1f}".format(
                    side, int(row['count']), row['total_pnl'], row['avg_pnl'], row['win_rate']
                ))
    
    # ========================================
    # 8. KEY INSIGHTS SUMMARY
    # ========================================
    print("\n" + "=" * 80)
    print("KEY INSIGHTS SUMMARY")
    print("=" * 80)
    
    best_symbol = by_symbol['pnl_pct'].idxmax()
    worst_symbol = by_symbol['pnl_pct'].idxmin()
    
    print(f"\n1. Best performing symbol: {best_symbol} ({by_symbol.loc[best_symbol, 'pnl_pct']:.2f}%)")
    print(f"2. Worst performing symbol: {worst_symbol} ({by_symbol.loc[worst_symbol, 'pnl_pct']:.2f}%)")
    print(f"3. Overall strategy PnL: {total_pnl:.2f}%")
    print(f"4. Win rate across all trades: {avg_win_rate:.1f}%")
    print(f"5. Dataset profitability: {profitable_count}/{len(metrics)} ({profitable_count/len(metrics)*100:.1f}%)")
    
    return metrics, by_symbol


if __name__ == "__main__":
    import sys
    
    # Default to latest results file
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
    analyze_backtest_results(metrics_file)
