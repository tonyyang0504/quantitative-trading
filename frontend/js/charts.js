/**
 * Charts Module
 * Handles all Chart.js chart initialization and updates
 */

// Chart.js default configuration
Chart.defaults.color = '#b0b8c4';
Chart.defaults.borderColor = 'rgba(58, 63, 72, 0.5)';
Chart.defaults.font.family = "'Segoe UI', -apple-system, BlinkMacSystemFont, sans-serif";

// Chart instances storage
const charts = {};

/**
 * Initialize all dashboard charts
 */
function initDashboardCharts(data) {
    initEquityChart(data?.equity_curve || []);
    initTradeDistributionChart(data?.trade_distribution || null);
    initHourlyPerformanceChart(data?.hourly_performance || null);
}

/**
 * Initialize Equity Curve Chart
 */
function initEquityChart(data) {
    const ctx = document.getElementById('equityChart');
    if (!ctx) return;

    // Destroy existing chart if present
    if (charts.equity) {
        charts.equity.destroy();
    }

    // Generate sample data if none provided
    if (!data || data.length === 0) {
        data = generateSampleEquityCurve();
    }

    charts.equity = new Chart(ctx, {
        type: 'line',
        data: {
            labels: data.map(d => new Date(d.time)),
            datasets: [{
                label: 'Equity',
                data: data.map(d => d.value),
                borderColor: '#3498db',
                backgroundColor: 'rgba(52, 152, 219, 0.1)',
                borderWidth: 2,
                fill: true,
                tension: 0.4,
                pointRadius: 0,
                pointHoverRadius: 4,
            }]
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            interaction: {
                intersect: false,
                mode: 'index',
            },
            plugins: {
                legend: {
                    display: false,
                },
                tooltip: {
                    backgroundColor: 'rgba(39, 43, 51, 0.95)',
                    titleColor: '#fff',
                    bodyColor: '#b0b8c4',
                    borderColor: '#3a3f48',
                    borderWidth: 1,
                    padding: 12,
                    displayColors: false,
                    callbacks: {
                        title: (items) => {
                            const date = new Date(items[0].parsed.x);
                            return date.toLocaleDateString() + ' ' + date.toLocaleTimeString();
                        },
                        label: (item) => `Equity: $${item.parsed.y.toFixed(2)}`,
                    }
                }
            },
            scales: {
                x: {
                    type: 'time',
                    time: {
                        unit: 'hour',
                        displayFormats: {
                            hour: 'MMM d, HH:mm'
                        }
                    },
                    grid: {
                        display: false,
                    },
                    ticks: {
                        maxTicksLimit: 8,
                    }
                },
                y: {
                    grid: {
                        color: 'rgba(58, 63, 72, 0.3)',
                    },
                    ticks: {
                        callback: (value) => '$' + value.toLocaleString(),
                    }
                }
            }
        }
    });
}

/**
 * Initialize Trade Distribution Chart
 */
function initTradeDistributionChart(data) {
    const ctx = document.getElementById('tradeDistChart');
    if (!ctx) return;

    if (charts.tradeDist) {
        charts.tradeDist.destroy();
    }

    // Generate sample data if none provided
    if (!data) {
        data = {
            labels: ['-5% to -3%', '-3% to -1%', '-1% to 0%', '0% to 1%', '1% to 3%', '3% to 5%'],
            values: [5, 15, 25, 30, 18, 7],
        };
    }

    charts.tradeDist = new Chart(ctx, {
        type: 'bar',
        data: {
            labels: data.labels,
            datasets: [{
                label: 'Number of Trades',
                data: data.values,
                backgroundColor: data.values.map((v, i) => 
                    i < 3 ? 'rgba(231, 76, 60, 0.7)' : 'rgba(39, 174, 96, 0.7)'
                ),
                borderColor: data.values.map((v, i) => 
                    i < 3 ? '#e74c3c' : '#27ae60'
                ),
                borderWidth: 1,
                borderRadius: 4,
            }]
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            plugins: {
                legend: {
                    display: false,
                },
                tooltip: {
                    backgroundColor: 'rgba(39, 43, 51, 0.95)',
                    titleColor: '#fff',
                    bodyColor: '#b0b8c4',
                    borderColor: '#3a3f48',
                    borderWidth: 1,
                    padding: 12,
                }
            },
            scales: {
                x: {
                    grid: {
                        display: false,
                    }
                },
                y: {
                    grid: {
                        color: 'rgba(58, 63, 72, 0.3)',
                    },
                    beginAtZero: true,
                }
            }
        }
    });
}

/**
 * Initialize Hourly Performance Chart
 */
function initHourlyPerformanceChart(data) {
    const ctx = document.getElementById('hourlyChart');
    if (!ctx) return;

    if (charts.hourly) {
        charts.hourly.destroy();
    }

    // Generate sample data if none provided
    if (!data) {
        data = {
            labels: Array.from({length: 24}, (_, i) => `${i}:00`),
            wins: Array.from({length: 24}, () => Math.floor(Math.random() * 20)),
            losses: Array.from({length: 24}, () => Math.floor(Math.random() * 15)),
        };
    }

    charts.hourly = new Chart(ctx, {
        type: 'bar',
        data: {
            labels: data.labels,
            datasets: [
                {
                    label: 'Wins',
                    data: data.wins,
                    backgroundColor: 'rgba(39, 174, 96, 0.8)',
                    borderColor: '#27ae60',
                    borderWidth: 1,
                    borderRadius: 2,
                },
                {
                    label: 'Losses',
                    data: data.losses.map(v => -v),
                    backgroundColor: 'rgba(231, 76, 60, 0.8)',
                    borderColor: '#e74c3c',
                    borderWidth: 1,
                    borderRadius: 2,
                }
            ]
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            plugins: {
                legend: {
                    position: 'top',
                    labels: {
                        boxWidth: 12,
                        padding: 15,
                    }
                },
                tooltip: {
                    backgroundColor: 'rgba(39, 43, 51, 0.95)',
                    callbacks: {
                        label: (item) => {
                            const value = Math.abs(item.parsed.y);
                            return `${item.dataset.label}: ${value}`;
                        }
                    }
                }
            },
            scales: {
                x: {
                    stacked: true,
                    grid: {
                        display: false,
                    },
                    ticks: {
                        maxTicksLimit: 12,
                    }
                },
                y: {
                    stacked: true,
                    grid: {
                        color: 'rgba(58, 63, 72, 0.3)',
                    },
                    ticks: {
                        callback: (value) => Math.abs(value),
                    }
                }
            }
        }
    });
}

/**
 * Update Equity Chart with new data
 */
function updateEquityChart(data) {
    if (!charts.equity) {
        initEquityChart(data);
        return;
    }

    charts.equity.data.labels = data.map(d => new Date(d.time));
    charts.equity.data.datasets[0].data = data.map(d => d.value);
    charts.equity.update('none');
}

/**
 * Initialize backtest results charts
 */
function initBacktestResultCharts(results) {
    initBacktestEquityChart(results.equity_curve);
    initBacktestPnLChart(results.trades);
    initBacktestDrawdownChart(results.equity_curve);
}

/**
 * Initialize Backtest Equity Chart
 */
function initBacktestEquityChart(data) {
    const container = document.getElementById('backtest-equity-chart');
    if (!container) return;

    // Create canvas if not exists
    let canvas = container.querySelector('canvas');
    if (!canvas) {
        canvas = document.createElement('canvas');
        container.appendChild(canvas);
    }

    if (charts.backtestEquity) {
        charts.backtestEquity.destroy();
    }

    charts.backtestEquity = new Chart(canvas, {
        type: 'line',
        data: {
            labels: data.map(d => new Date(d.time)),
            datasets: [{
                label: 'Portfolio Value',
                data: data.map(d => d.value),
                borderColor: '#3498db',
                backgroundColor: 'rgba(52, 152, 219, 0.1)',
                borderWidth: 2,
                fill: true,
                tension: 0.3,
                pointRadius: 0,
            }]
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            plugins: {
                legend: { display: false },
            },
            scales: {
                x: {
                    type: 'time',
                    grid: { display: false },
                },
                y: {
                    ticks: {
                        callback: (value) => '$' + value.toLocaleString(),
                    }
                }
            }
        }
    });
}

/**
 * Initialize PnL per trade chart
 */
function initBacktestPnLChart(trades) {
    const container = document.getElementById('backtest-pnl-chart');
    if (!container) return;

    let canvas = container.querySelector('canvas');
    if (!canvas) {
        canvas = document.createElement('canvas');
        container.appendChild(canvas);
    }

    if (charts.backtestPnL) {
        charts.backtestPnL.destroy();
    }

    const pnlData = trades.map(t => t.pnl);
    const colors = pnlData.map(v => v >= 0 ? 'rgba(39, 174, 96, 0.8)' : 'rgba(231, 76, 60, 0.8)');

    charts.backtestPnL = new Chart(canvas, {
        type: 'bar',
        data: {
            labels: trades.map((_, i) => `Trade ${i + 1}`),
            datasets: [{
                label: 'PnL',
                data: pnlData,
                backgroundColor: colors,
                borderWidth: 0,
            }]
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            plugins: {
                legend: { display: false },
            },
            scales: {
                x: {
                    display: false,
                },
                y: {
                    ticks: {
                        callback: (value) => '$' + value.toFixed(0),
                    }
                }
            }
        }
    });
}

/**
 * Initialize Drawdown Chart
 */
function initBacktestDrawdownChart(equityCurve) {
    const container = document.getElementById('backtest-drawdown-chart');
    if (!container) return;

    let canvas = container.querySelector('canvas');
    if (!canvas) {
        canvas = document.createElement('canvas');
        container.appendChild(canvas);
    }

    if (charts.backtestDrawdown) {
        charts.backtestDrawdown.destroy();
    }

    // Calculate drawdown
    let peak = equityCurve[0]?.value || 0;
    const drawdown = equityCurve.map(d => {
        if (d.value > peak) peak = d.value;
        return {
            time: d.time,
            value: ((d.value - peak) / peak) * 100,
        };
    });

    charts.backtestDrawdown = new Chart(canvas, {
        type: 'line',
        data: {
            labels: drawdown.map(d => new Date(d.time)),
            datasets: [{
                label: 'Drawdown %',
                data: drawdown.map(d => d.value),
                borderColor: '#e74c3c',
                backgroundColor: 'rgba(231, 76, 60, 0.2)',
                borderWidth: 2,
                fill: true,
                tension: 0.3,
                pointRadius: 0,
            }]
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            plugins: {
                legend: { display: false },
            },
            scales: {
                x: {
                    type: 'time',
                    grid: { display: false },
                },
                y: {
                    max: 0,
                    ticks: {
                        callback: (value) => value.toFixed(1) + '%',
                    }
                }
            }
        }
    });
}

/**
 * Initialize Optimization Convergence Chart
 */
function initOptimizationChart(trials) {
    const container = document.getElementById('optimization-chart');
    if (!container) return;

    let canvas = container.querySelector('canvas');
    if (!canvas) {
        canvas = document.createElement('canvas');
        container.appendChild(canvas);
    }

    if (charts.optimization) {
        charts.optimization.destroy();
    }

    // Calculate best so far
    let bestSoFar = -Infinity;
    const bestValues = trials.map(t => {
        if (t.objective_value > bestSoFar) {
            bestSoFar = t.objective_value;
        }
        return bestSoFar;
    });

    charts.optimization = new Chart(canvas, {
        type: 'line',
        data: {
            labels: trials.map(t => t.trial_id),
            datasets: [
                {
                    label: 'Trial Value',
                    data: trials.map(t => t.objective_value),
                    borderColor: 'rgba(52, 152, 219, 0.5)',
                    backgroundColor: 'rgba(52, 152, 219, 0.1)',
                    borderWidth: 1,
                    pointRadius: 3,
                    pointBackgroundColor: 'rgba(52, 152, 219, 0.8)',
                },
                {
                    label: 'Best So Far',
                    data: bestValues,
                    borderColor: '#27ae60',
                    borderWidth: 2,
                    pointRadius: 0,
                    tension: 0.1,
                }
            ]
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            plugins: {
                legend: {
                    position: 'top',
                },
            },
            scales: {
                x: {
                    title: {
                        display: true,
                        text: 'Trial',
                    }
                },
                y: {
                    title: {
                        display: true,
                        text: 'Objective Value',
                    }
                }
            }
        }
    });
}

/**
 * Initialize Parameter Importance Chart
 */
function initParameterImportanceChart(importance) {
    const container = document.getElementById('param-importance-chart');
    if (!container) return;

    let canvas = container.querySelector('canvas');
    if (!canvas) {
        canvas = document.createElement('canvas');
        container.appendChild(canvas);
    }

    if (charts.paramImportance) {
        charts.paramImportance.destroy();
    }

    const labels = Object.keys(importance);
    const values = Object.values(importance);

    charts.paramImportance = new Chart(canvas, {
        type: 'bar',
        data: {
            labels: labels,
            datasets: [{
                label: 'Importance',
                data: values,
                backgroundColor: 'rgba(155, 89, 182, 0.7)',
                borderColor: '#9b59b6',
                borderWidth: 1,
                borderRadius: 4,
            }]
        },
        options: {
            indexAxis: 'y',
            responsive: true,
            maintainAspectRatio: false,
            plugins: {
                legend: { display: false },
            },
            scales: {
                x: {
                    beginAtZero: true,
                    max: 1,
                    ticks: {
                        callback: (value) => (value * 100).toFixed(0) + '%',
                    }
                }
            }
        }
    });
}

/**
 * Generate sample equity curve data
 */
function generateSampleEquityCurve() {
    const data = [];
    let value = 10000;
    const now = Date.now();
    
    for (let i = 100; i >= 0; i--) {
        value += (Math.random() - 0.45) * 100;
        data.push({
            time: now - i * 3600000,
            value: Math.max(value, 5000),
        });
    }
    
    return data;
}

/**
 * Destroy all charts (cleanup)
 */
function destroyAllCharts() {
    Object.values(charts).forEach(chart => {
        if (chart) chart.destroy();
    });
}

// Export functions
window.chartFunctions = {
    initDashboardCharts,
    initEquityChart,
    updateEquityChart,
    initBacktestResultCharts,
    initOptimizationChart,
    initParameterImportanceChart,
    destroyAllCharts,
};
