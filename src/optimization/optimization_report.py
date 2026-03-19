"""
Optimization Report Generator

Generates comprehensive reports from optimization results,
including visualizations, parameter analysis, and recommendations.
"""

import json
import logging
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional
import csv

from .base_optimizer import OptimizationSummary, TrialResult
from .walk_forward import WalkForwardSummary


@dataclass
class ReportConfig:
    """Configuration for report generation."""
    output_dir: str = "./results/optimization"
    include_charts: bool = True
    include_trial_details: bool = True
    include_parameter_analysis: bool = True
    include_recommendations: bool = True
    format: str = "html"  # "html", "json", "markdown"


class OptimizationReportGenerator:
    """Generates comprehensive optimization reports."""
    
    def __init__(self, config: ReportConfig = None, logger: logging.Logger = None):
        self.config = config or ReportConfig()
        self.logger = logger or logging.getLogger(__name__)
        
        # Ensure output directory exists
        Path(self.config.output_dir).mkdir(parents=True, exist_ok=True)
    
    def generate_report(
        self,
        summary: OptimizationSummary,
        report_name: str = None
    ) -> str:
        """
        Generate a comprehensive optimization report.
        
        Args:
            summary: Optimization summary
            report_name: Optional custom report name
            
        Returns:
            Path to generated report
        """
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        report_name = report_name or f"optimization_report_{timestamp}"
        
        if self.config.format == "html":
            return self._generate_html_report(summary, report_name)
        elif self.config.format == "markdown":
            return self._generate_markdown_report(summary, report_name)
        else:
            return self._generate_json_report(summary, report_name)
    
    def _generate_html_report(self, summary: OptimizationSummary, name: str) -> str:
        """Generate HTML report."""
        filepath = Path(self.config.output_dir) / f"{name}.html"
        
        html_content = f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Optimization Report - {name}</title>
    <style>
        body {{
            font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif;
            margin: 20px;
            background-color: #f5f5f5;
        }}
        .container {{
            max-width: 1200px;
            margin: 0 auto;
            background: white;
            padding: 30px;
            border-radius: 10px;
            box-shadow: 0 2px 10px rgba(0,0,0,0.1);
        }}
        h1 {{
            color: #2c3e50;
            border-bottom: 3px solid #3498db;
            padding-bottom: 10px;
        }}
        h2 {{
            color: #34495e;
            margin-top: 30px;
        }}
        .summary-grid {{
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
            gap: 20px;
            margin: 20px 0;
        }}
        .summary-card {{
            background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
            color: white;
            padding: 20px;
            border-radius: 10px;
            text-align: center;
        }}
        .summary-card.positive {{
            background: linear-gradient(135deg, #11998e 0%, #38ef7d 100%);
        }}
        .summary-card.negative {{
            background: linear-gradient(135deg, #eb3349 0%, #f45c43 100%);
        }}
        .summary-card h3 {{
            margin: 0;
            font-size: 14px;
            opacity: 0.9;
        }}
        .summary-card .value {{
            font-size: 28px;
            font-weight: bold;
            margin: 10px 0;
        }}
        table {{
            width: 100%;
            border-collapse: collapse;
            margin: 20px 0;
        }}
        th, td {{
            border: 1px solid #ddd;
            padding: 12px;
            text-align: left;
        }}
        th {{
            background-color: #3498db;
            color: white;
        }}
        tr:nth-child(even) {{
            background-color: #f9f9f9;
        }}
        tr:hover {{
            background-color: #f1f1f1;
        }}
        .param-table {{
            font-size: 14px;
        }}
        .param-table td:first-child {{
            font-weight: bold;
            width: 40%;
        }}
        .improvement {{
            color: #27ae60;
            font-weight: bold;
        }}
        .degradation {{
            color: #e74c3c;
            font-weight: bold;
        }}
        .recommendation {{
            background-color: #fff3cd;
            border-left: 4px solid #ffc107;
            padding: 15px;
            margin: 10px 0;
        }}
        .footer {{
            text-align: center;
            color: #7f8c8d;
            margin-top: 30px;
            font-size: 12px;
        }}
    </style>
</head>
<body>
    <div class="container">
        <h1>📊 Parameter Optimization Report</h1>
        <p>Generated: {datetime.now().strftime("%Y-%m-%d %H:%M:%S")}</p>
        
        <h2>📈 Summary</h2>
        <div class="summary-grid">
            <div class="summary-card positive">
                <h3>Best Objective</h3>
                <div class="value">{summary.best_objective_value:.4f}</div>
            </div>
            <div class="summary-card">
                <h3>Total Trials</h3>
                <div class="value">{summary.n_trials_completed}</div>
            </div>
            <div class="summary-card">
                <h3>Duration</h3>
                <div class="value">{summary.total_duration_seconds:.1f}s</div>
            </div>
            <div class="summary-card">
                <h3>Optimizer</h3>
                <div class="value">{summary.optimizer_type or 'N/A'}</div>
            </div>
        </div>
        
        <h2>🎯 Best Parameters</h2>
        <table class="param-table">
            <tr>
                <th>Parameter</th>
                <th>Value</th>
            </tr>
            {"".join(f"<tr><td>{k}</td><td>{v}</td></tr>" for k, v in summary.best_parameters.items())}
        </table>
        
        <h2>📊 Best Metrics</h2>
        <table class="param-table">
            <tr>
                <th>Metric</th>
                <th>Value</th>
            </tr>
            {"".join(f"<tr><td>{k}</td><td>{v:.6f if isinstance(v, float) else v}</td></tr>" for k, v in summary.best_metrics.items())}
        </table>
        
        {self._generate_trial_history_html(summary) if self.config.include_trial_details else ""}
        
        {self._generate_recommendations_html(summary) if self.config.include_recommendations else ""}
        
        <div class="footer">
            <p>Generated by Parameter Optimization Framework</p>
        </div>
    </div>
</body>
</html>"""
        
        with open(filepath, 'w', encoding='utf-8') as f:
            f.write(html_content)
        
        self.logger.info(f"HTML report generated: {filepath}")
        return str(filepath)
    
    def _generate_trial_history_html(self, summary: OptimizationSummary) -> str:
        """Generate trial history section for HTML report."""
        if not summary.all_trials:
            return ""
        
        # Take top 20 trials
        sorted_trials = sorted(summary.all_trials, key=lambda x: x.objective_value, reverse=True)[:20]
        
        rows = ""
        for i, trial in enumerate(sorted_trials, 1):
            rows += f"""<tr>
                <td>{i}</td>
                <td>{trial.trial_number}</td>
                <td>{trial.objective_value:.6f}</td>
                <td>{trial.duration_seconds:.2f}s</td>
            </tr>"""
        
        return f"""
        <h2>🏆 Top 20 Trials</h2>
        <table>
            <tr>
                <th>Rank</th>
                <th>Trial ID</th>
                <th>Objective Value</th>
                <th>Duration</th>
            </tr>
            {rows}
        </table>"""
    
    def _generate_recommendations_html(self, summary: OptimizationSummary) -> str:
        """Generate recommendations section for HTML report."""
        recommendations = self._analyze_and_recommend(summary)
        
        if not recommendations:
            return ""
        
        items = "".join(f'<div class="recommendation">💡 {r}</div>' for r in recommendations)
        
        return f"""
        <h2>💡 Recommendations</h2>
        {items}"""
    
    def _analyze_and_recommend(self, summary: OptimizationSummary) -> List[str]:
        """Generate recommendations based on optimization results."""
        recommendations = []
        
        # Find which trial was the best (convergence speed)
        trials_to_best = 0
        if summary.all_trials:
            best_trials = [t for t in summary.all_trials if t.is_best]
            if best_trials:
                trials_to_best = best_trials[-1].trial_number
        
        # Check if optimization converged quickly
        if trials_to_best > 0 and trials_to_best < summary.n_trials_completed * 0.1:
            recommendations.append(
                f"Optimization converged quickly (trial {trials_to_best} of {summary.n_trials_completed}). "
                "Consider narrowing the parameter search space."
            )
        
        # Check for extreme parameter values
        for name, value in summary.best_parameters.items():
            if isinstance(value, (int, float)):
                # This is simplified - in practice you'd compare against bounds
                if value == 0:
                    recommendations.append(
                        f"Parameter '{name}' optimized to 0. Consider if this makes sense "
                        "for your strategy or if the parameter range should be adjusted."
                    )
        
        # Check metrics
        metrics = summary.best_metrics
        if 'sharpe_ratio' in metrics and metrics['sharpe_ratio'] < 0:
            recommendations.append(
                "Negative Sharpe ratio suggests strategy underperforms risk-free rate. "
                "Consider revising strategy logic or constraints."
            )
        
        if 'max_drawdown' in metrics and abs(metrics['max_drawdown']) > 0.3:
            recommendations.append(
                f"Maximum drawdown of {abs(metrics['max_drawdown']):.1%} is significant. "
                "Consider adding drawdown constraints to optimization."
            )
        
        if 'win_rate' in metrics and metrics['win_rate'] < 0.4:
            recommendations.append(
                f"Win rate of {metrics['win_rate']:.1%} is low. "
                "Consider adjusting entry/exit signals or TP/SL parameters."
            )
        
        if not recommendations:
            recommendations.append(
                "Optimization completed successfully. Consider running walk-forward validation "
                "to ensure parameters are robust."
            )
        
        return recommendations
    
    def _generate_markdown_report(self, summary: OptimizationSummary, name: str) -> str:
        """Generate Markdown report."""
        filepath = Path(self.config.output_dir) / f"{name}.md"
        
        params_table = "\n".join(
            f"| {k} | {v} |" for k, v in summary.best_parameters.items()
        )
        
        metrics_table = "\n".join(
            f"| {k} | {v:.6f if isinstance(v, float) else v} |"
            for k, v in summary.best_metrics.items()
        )
        
        # Find which trial was the best
        trials_to_best = 'N/A'
        if summary.all_trials:
            best_trials = [t for t in summary.all_trials if t.is_best]
            if best_trials:
                trials_to_best = best_trials[-1].trial_number
        
        md_content = f"""# Parameter Optimization Report

**Generated:** {datetime.now().strftime("%Y-%m-%d %H:%M:%S")}

## Summary

| Metric | Value |
|--------|-------|
| Best Objective | {summary.best_objective_value:.6f} |
| Total Trials | {summary.n_trials_completed} |
| Duration | {summary.total_duration_seconds:.1f}s |
| Trials to Best | {trials_to_best} |

## Best Parameters

| Parameter | Value |
|-----------|-------|
{params_table}

## Best Metrics

| Metric | Value |
|--------|-------|
{metrics_table}

## Recommendations

"""
        for rec in self._analyze_and_recommend(summary):
            md_content += f"- {rec}\n"
        
        with open(filepath, 'w', encoding='utf-8') as f:
            f.write(md_content)
        
        self.logger.info(f"Markdown report generated: {filepath}")
        return str(filepath)
    
    def _generate_json_report(self, summary: OptimizationSummary, name: str) -> str:
        """Generate JSON report."""
        filepath = Path(self.config.output_dir) / f"{name}.json"
        
        # Find which trial was the best
        trials_to_best = None
        if summary.all_trials:
            best_trials = [t for t in summary.all_trials if t.is_best]
            if best_trials:
                trials_to_best = best_trials[-1].trial_number
        
        report_data = {
            'generated_at': datetime.now().isoformat(),
            'summary': {
                'best_objective': summary.best_objective_value,
                'total_trials': summary.n_trials_completed,
                'total_duration': summary.total_duration_seconds,
                'optimizer_type': summary.optimizer_type,
                'objective_name': summary.objective_name,
                'trials_to_best': trials_to_best,
            },
            'best_parameters': summary.best_parameters,
            'best_metrics': summary.best_metrics,
            'recommendations': self._analyze_and_recommend(summary)
        }
        
        if self.config.include_trial_details and summary.all_trials:
            report_data['trial_history'] = [
                {
                    'trial_number': t.trial_number,
                    'objective_value': t.objective_value,
                    'parameters': t.parameters,
                    'metrics': t.metrics,
                    'duration_seconds': t.duration_seconds
                }
                for t in summary.all_trials
            ]
        
        with open(filepath, 'w', encoding='utf-8') as f:
            json.dump(report_data, f, indent=2)
        
        self.logger.info(f"JSON report generated: {filepath}")
        return str(filepath)
    
    def generate_walk_forward_report(
        self,
        summary: WalkForwardSummary,
        report_name: str = None
    ) -> str:
        """
        Generate a walk-forward optimization report.
        
        Args:
            summary: Walk-forward summary
            report_name: Optional custom report name
            
        Returns:
            Path to generated report
        """
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        report_name = report_name or f"walk_forward_report_{timestamp}"
        
        filepath = Path(self.config.output_dir) / f"{report_name}.html"
        
        # Generate window rows
        window_rows = ""
        for wf in summary.windows:
            ratio = wf.test_objective / max(wf.train_objective, 0.0001)
            ratio_class = "improvement" if ratio >= 0.8 else "degradation"
            window_rows += f"""<tr>
                <td>{wf.window.window_id}</td>
                <td>{len(wf.window.train_files)}</td>
                <td>{len(wf.window.test_files)}</td>
                <td>{wf.train_objective:.4f}</td>
                <td>{wf.test_objective:.4f}</td>
                <td class="{ratio_class}">{ratio:.2%}</td>
            </tr>"""
        
        # Consistent params table
        params_rows = "".join(
            f"<tr><td>{k}</td><td>{v:.4f if isinstance(v, float) else v}</td></tr>"
            for k, v in list(summary.consistent_params.items())[:15]
        )
        
        robustness_class = "positive" if summary.robustness_ratio >= 0.8 else (
            "neutral" if summary.robustness_ratio >= 0.5 else "negative"
        )
        
        html_content = f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <title>Walk-Forward Report - {report_name}</title>
    <style>
        body {{
            font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif;
            margin: 20px;
            background-color: #f5f5f5;
        }}
        .container {{
            max-width: 1200px;
            margin: 0 auto;
            background: white;
            padding: 30px;
            border-radius: 10px;
            box-shadow: 0 2px 10px rgba(0,0,0,0.1);
        }}
        h1 {{ color: #2c3e50; border-bottom: 3px solid #9b59b6; padding-bottom: 10px; }}
        h2 {{ color: #34495e; margin-top: 30px; }}
        .summary-grid {{
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
            gap: 20px;
            margin: 20px 0;
        }}
        .summary-card {{
            background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
            color: white;
            padding: 20px;
            border-radius: 10px;
            text-align: center;
        }}
        .summary-card.positive {{ background: linear-gradient(135deg, #11998e 0%, #38ef7d 100%); }}
        .summary-card.negative {{ background: linear-gradient(135deg, #eb3349 0%, #f45c43 100%); }}
        .summary-card h3 {{ margin: 0; font-size: 14px; opacity: 0.9; }}
        .summary-card .value {{ font-size: 28px; font-weight: bold; margin: 10px 0; }}
        table {{ width: 100%; border-collapse: collapse; margin: 20px 0; }}
        th, td {{ border: 1px solid #ddd; padding: 12px; text-align: left; }}
        th {{ background-color: #9b59b6; color: white; }}
        tr:nth-child(even) {{ background-color: #f9f9f9; }}
        .improvement {{ color: #27ae60; font-weight: bold; }}
        .degradation {{ color: #e74c3c; font-weight: bold; }}
        .interpretation {{
            background-color: #e8f4fd;
            border-left: 4px solid #3498db;
            padding: 15px;
            margin: 20px 0;
        }}
    </style>
</head>
<body>
    <div class="container">
        <h1>🔄 Walk-Forward Optimization Report</h1>
        <p>Generated: {datetime.now().strftime("%Y-%m-%d %H:%M:%S")}</p>
        
        <h2>📈 Summary</h2>
        <div class="summary-grid">
            <div class="summary-card">
                <h3>Windows</h3>
                <div class="value">{len(summary.windows)}</div>
            </div>
            <div class="summary-card">
                <h3>Avg Train Objective</h3>
                <div class="value">{summary.avg_train_objective:.4f}</div>
            </div>
            <div class="summary-card">
                <h3>Avg Test Objective</h3>
                <div class="value">{summary.avg_test_objective:.4f}</div>
            </div>
            <div class="summary-card {robustness_class}">
                <h3>Robustness Ratio</h3>
                <div class="value">{summary.robustness_ratio:.1%}</div>
            </div>
        </div>
        
        <div class="interpretation">
            <strong>Interpretation:</strong>
            {'✓ Good robustness: Strategy generalizes well to out-of-sample data.' if summary.robustness_ratio >= 0.8 else
             '⚠ Moderate robustness: Some overfitting detected. Consider simplifying strategy.' if summary.robustness_ratio >= 0.5 else
             '✗ Poor robustness: Significant overfitting detected. Do not use these parameters in production.'}
        </div>
        
        <h2>📊 Window Results</h2>
        <table>
            <tr>
                <th>Window</th>
                <th>Train Files</th>
                <th>Test Files</th>
                <th>Train Obj</th>
                <th>Test Obj</th>
                <th>Ratio</th>
            </tr>
            {window_rows}
        </table>
        
        <h2>🎯 Consistent Parameters</h2>
        <p>Parameters that remained stable across all windows:</p>
        <table>
            <tr><th>Parameter</th><th>Median Value</th></tr>
            {params_rows}
        </table>
        
        <div class="footer">
            <p>Total Duration: {summary.total_duration:.1f} seconds</p>
        </div>
    </div>
</body>
</html>"""
        
        with open(filepath, 'w', encoding='utf-8') as f:
            f.write(html_content)
        
        self.logger.info(f"Walk-forward report generated: {filepath}")
        return str(filepath)
    
    def export_trials_to_csv(
        self,
        summary: OptimizationSummary,
        filename: str = None
    ) -> str:
        """
        Export all trial results to CSV.
        
        Args:
            summary: Optimization summary
            filename: Optional custom filename
            
        Returns:
            Path to CSV file
        """
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = filename or f"trials_{timestamp}.csv"
        filepath = Path(self.config.output_dir) / filename
        
        if not summary.all_trials:
            self.logger.warning("No trial history to export")
            return ""
        
        # Get all parameter names
        param_names = set()
        metric_names = set()
        for trial in summary.all_trials:
            param_names.update(trial.parameters.keys())
            metric_names.update(trial.metrics.keys())
        
        param_names = sorted(param_names)
        metric_names = sorted(metric_names)
        
        with open(filepath, 'w', newline='', encoding='utf-8') as f:
            writer = csv.writer(f)
            
            # Header
            header = ['trial_number', 'objective_value', 'is_best', 'duration_seconds'] + \
                     [f'param_{p}' for p in param_names] + \
                     [f'metric_{m}' for m in metric_names]
            writer.writerow(header)
            
            # Data rows
            for trial in summary.all_trials:
                row = [
                    trial.trial_number,
                    trial.objective_value,
                    trial.is_best,
                    trial.duration_seconds
                ]
                row.extend([trial.parameters.get(p, '') for p in param_names])
                row.extend([trial.metrics.get(m, '') for m in metric_names])
                writer.writerow(row)
        
        self.logger.info(f"Trials exported to: {filepath}")
        return str(filepath)
    
    def compare_optimizations(
        self,
        summaries: List[OptimizationSummary],
        labels: List[str] = None
    ) -> str:
        """
        Generate comparison report for multiple optimization runs.
        
        Args:
            summaries: List of optimization summaries
            labels: Labels for each summary
            
        Returns:
            Path to comparison report
        """
        if not labels:
            labels = [f"Run {i+1}" for i in range(len(summaries))]
        
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        filepath = Path(self.config.output_dir) / f"comparison_{timestamp}.html"
        
        # Build comparison rows
        comparison_rows = ""
        for label, summary in zip(labels, summaries):
            comparison_rows += f"""<tr>
                <td><strong>{label}</strong></td>
                <td>{summary.best_objective_value:.6f}</td>
                <td>{summary.n_trials_completed}</td>
                <td>{summary.total_duration_seconds:.1f}s</td>
                <td>{summary.best_metrics.get('sharpe_ratio', 'N/A')}</td>
                <td>{summary.best_metrics.get('total_pnl_pct', 'N/A')}</td>
            </tr>"""
        
        html_content = f"""<!DOCTYPE html>
<html>
<head>
    <title>Optimization Comparison</title>
    <style>
        body {{ font-family: Arial, sans-serif; margin: 20px; }}
        table {{ border-collapse: collapse; width: 100%; }}
        th, td {{ border: 1px solid #ddd; padding: 12px; }}
        th {{ background-color: #2c3e50; color: white; }}
        tr:nth-child(even) {{ background-color: #f9f9f9; }}
    </style>
</head>
<body>
    <h1>Optimization Comparison</h1>
    <table>
        <tr>
            <th>Run</th>
            <th>Best Objective</th>
            <th>Trials</th>
            <th>Duration</th>
            <th>Sharpe</th>
            <th>PnL %</th>
        </tr>
        {comparison_rows}
    </table>
</body>
</html>"""
        
        with open(filepath, 'w', encoding='utf-8') as f:
            f.write(html_content)
        
        self.logger.info(f"Comparison report generated: {filepath}")
        return str(filepath)
