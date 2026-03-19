/**
 * API Communication Module
 * Handles all backend API calls for the backtesting system
 */

// Get API base URL from current location (same origin)
function getApiBaseUrl() {
    // Use current origin for API calls (works for both localhost and remote)
    return window.location.origin;
}

class BacktestAPI {
    constructor(baseUrl = null) {
        this.baseUrl = baseUrl || getApiBaseUrl();
        this.timeout = 60000; // 60 seconds default timeout
    }

    /**
     * Set the base URL for API calls
     */
    setBaseUrl(url) {
        this.baseUrl = url;
    }

    /**
     * Set request timeout
     */
    setTimeout(ms) {
        this.timeout = ms;
    }

    /**
     * Generic fetch wrapper with error handling
     */
    async request(endpoint, options = {}) {
        const url = `${this.baseUrl}${endpoint}`;
        
        const controller = new AbortController();
        const timeoutId = setTimeout(() => controller.abort(), this.timeout);

        const defaultOptions = {
            headers: {
                'Content-Type': 'application/json',
            },
            signal: controller.signal,
        };

        try {
            const response = await fetch(url, { ...defaultOptions, ...options });
            clearTimeout(timeoutId);

            if (!response.ok) {
                const error = await response.json().catch(() => ({}));
                throw new Error(error.detail || `HTTP ${response.status}: ${response.statusText}`);
            }

            return await response.json();
        } catch (error) {
            clearTimeout(timeoutId);
            
            if (error.name === 'AbortError') {
                throw new Error('Request timed out');
            }
            // Don't log connection errors to console - let caller handle silently
            throw error;
        }
    }

    /**
     * Silent request - returns null on failure instead of throwing
     */
    async requestSilent(endpoint, options = {}) {
        try {
            return await this.request(endpoint, options);
        } catch (error) {
            // Silently return null on any error
            return null;
        }
    }

    /**
     * Check API health/status (silent - returns offline status on failure)
     */
    async checkHealth() {
        const result = await this.requestSilent('/health');
        if (result) {
            return { online: true, ...result };
        }
        return { online: false, error: 'Connection failed' };
    }

    // ========================
    // Backtest Operations
    // ========================

    /**
     * Run a backtest with given parameters
     */
    async runBacktest(params) {
        return await this.request('/api/backtest/run', {
            method: 'POST',
            body: JSON.stringify(params),
        });
    }

    /**
     * Get backtest status
     */
    async getBacktestStatus(taskId) {
        return await this.request(`/api/backtest/status/${taskId}`);
    }

    /**
     * Get backtest results
     */
    async getBacktestResults(taskId) {
        return await this.request(`/api/backtest/results/${taskId}`);
    }

    /**
     * Cancel a running backtest
     */
    async cancelBacktest(taskId) {
        return await this.request(`/api/backtest/cancel/${taskId}`, {
            method: 'POST',
        });
    }

    /**
     * Get list of saved backtest results
     */
    async listBacktestResults() {
        return await this.request('/api/backtest/results');
    }

    /**
     * Delete a backtest result
     */
    async deleteBacktestResult(resultId) {
        return await this.request(`/api/backtest/results/${resultId}`, {
            method: 'DELETE',
        });
    }

    // ========================
    // Optimization Operations
    // ========================

    /**
     * Run parameter optimization
     */
    async runOptimization(params) {
        return await this.request('/api/optimization/run', {
            method: 'POST',
            body: JSON.stringify(params),
        });
    }

    /**
     * Get optimization status
     */
    async getOptimizationStatus(taskId) {
        return await this.request(`/api/optimization/status/${taskId}`);
    }

    /**
     * Get optimization results
     */
    async getOptimizationResults(taskId) {
        return await this.request(`/api/optimization/results/${taskId}`);
    }

    /**
     * Cancel running optimization
     */
    async cancelOptimization(taskId) {
        return await this.request(`/api/optimization/cancel/${taskId}`, {
            method: 'POST',
        });
    }

    // ========================
    // Data Management
    // ========================

    /**
     * Get list of available data files
     */
    async listDataFiles() {
        return await this.request('/api/data/files');
    }

    /**
     * Get data file details
     */
    async getDataFileInfo(filename) {
        return await this.request(`/api/data/files/${encodeURIComponent(filename)}`);
    }

    /**
     * Scan for new data files
     */
    async scanDataFiles() {
        return await this.request('/api/data/scan', {
            method: 'POST',
        });
    }

    /**
     * Get data statistics
     */
    async getDataStats() {
        return await this.request('/api/data/stats');
    }

    // ========================
    // Configuration
    // ========================

    /**
     * Get available configuration files
     */
    async listConfigs() {
        return await this.request('/api/config/list');
    }

    /**
     * Get a specific configuration
     */
    async getConfig(configName) {
        return await this.request(`/api/config/${encodeURIComponent(configName)}`);
    }

    /**
     * Save a configuration
     */
    async saveConfig(configName, config) {
        return await this.request(`/api/config/${encodeURIComponent(configName)}`, {
            method: 'PUT',
            body: JSON.stringify(config),
        });
    }

    /**
     * Get default parameters
     */
    async getDefaultParams() {
        return await this.request('/api/config/defaults');
    }

    // ========================
    // Metrics & Analysis
    // ========================

    /**
     * Get dashboard metrics (silent - returns null on failure)
     */
    async getDashboardMetrics() {
        return await this.requestSilent('/api/metrics/dashboard');
    }

    /**
     * Get trade history
     */
    async getTradeHistory(limit = 100, offset = 0) {
        return await this.request(`/api/trades?limit=${limit}&offset=${offset}`);
    }

    /**
     * Export trades to CSV
     */
    async exportTrades(resultId) {
        const response = await fetch(`${this.baseUrl}/api/trades/export/${resultId}`, {
            headers: { 'Content-Type': 'text/csv' },
        });
        
        if (!response.ok) {
            throw new Error('Export failed');
        }
        
        const blob = await response.blob();
        return blob;
    }
}

// ========================
// Mock API for Development
// ========================

class MockBacktestAPI extends BacktestAPI {
    constructor() {
        super();
        this.mockDelay = 500;
    }

    async delay(ms = this.mockDelay) {
        return new Promise(resolve => setTimeout(resolve, ms));
    }

    async checkHealth() {
        await this.delay(200);
        return { online: true, version: '1.0.0', mode: 'mock' };
    }

    async runBacktest(params) {
        await this.delay();
        const taskId = 'mock_' + Date.now();
        
        // Simulate backtest execution
        setTimeout(() => {
            this._mockBacktestComplete(taskId, params);
        }, 3000);

        return { task_id: taskId, status: 'running' };
    }

    _mockBacktestComplete(taskId, params) {
        // Store mock results
        const results = this._generateMockResults(params);
        localStorage.setItem(`backtest_${taskId}`, JSON.stringify(results));
    }

    _generateMockResults(params) {
        const numTrades = Math.floor(Math.random() * 150) + 50;
        const trades = [];
        let equity = 10000;
        const equityCurve = [{ time: Date.now() - 86400000 * 7, value: equity }];

        for (let i = 0; i < numTrades; i++) {
            const pnl = (Math.random() - 0.45) * 100;
            equity += pnl;
            
            trades.push({
                id: i + 1,
                time: new Date(Date.now() - Math.random() * 86400000 * 7).toISOString(),
                symbol: params.symbol || 'BTCUSDT',
                side: Math.random() > 0.5 ? 'LONG' : 'SHORT',
                entry_price: 40000 + Math.random() * 5000,
                exit_price: 40000 + Math.random() * 5000,
                pnl: pnl,
                pnl_pct: pnl / 100,
                duration: Math.floor(Math.random() * 3600),
            });

            equityCurve.push({
                time: Date.now() - 86400000 * 7 + (i * 86400000 * 7 / numTrades),
                value: equity
            });
        }

        const wins = trades.filter(t => t.pnl > 0).length;
        const losses = trades.filter(t => t.pnl < 0).length;
        const totalPnl = trades.reduce((sum, t) => sum + t.pnl, 0);
        const winPnl = trades.filter(t => t.pnl > 0).reduce((sum, t) => sum + t.pnl, 0);
        const lossPnl = Math.abs(trades.filter(t => t.pnl < 0).reduce((sum, t) => sum + t.pnl, 0));

        return {
            parameters: params,
            metrics: {
                total_trades: numTrades,
                winning_trades: wins,
                losing_trades: losses,
                win_rate: (wins / numTrades * 100).toFixed(2),
                total_pnl: totalPnl.toFixed(2),
                total_pnl_pct: (totalPnl / 10000 * 100).toFixed(2),
                avg_trade_pnl: (totalPnl / numTrades).toFixed(2),
                profit_factor: (winPnl / Math.max(lossPnl, 1)).toFixed(2),
                sharpe_ratio: (Math.random() * 2 + 0.5).toFixed(2),
                sortino_ratio: (Math.random() * 3 + 0.5).toFixed(2),
                max_drawdown: (Math.random() * -15 - 2).toFixed(2),
                avg_volatility: (Math.random() * 0.02 + 0.005).toFixed(4),
            },
            trades: trades,
            equity_curve: equityCurve,
            timestamp: new Date().toISOString(),
        };
    }

    async getBacktestStatus(taskId) {
        await this.delay(200);
        const stored = localStorage.getItem(`backtest_${taskId}`);
        
        if (stored) {
            return { task_id: taskId, status: 'completed', progress: 100 };
        }
        return { task_id: taskId, status: 'running', progress: Math.random() * 90 };
    }

    async getBacktestResults(taskId) {
        await this.delay(300);
        const stored = localStorage.getItem(`backtest_${taskId}`);
        
        if (stored) {
            return JSON.parse(stored);
        }
        throw new Error('Results not found');
    }

    async listBacktestResults() {
        await this.delay(300);
        const results = [];
        
        for (let i = 0; i < localStorage.length; i++) {
            const key = localStorage.key(i);
            if (key.startsWith('backtest_')) {
                const data = JSON.parse(localStorage.getItem(key));
                results.push({
                    id: key.replace('backtest_', ''),
                    timestamp: data.timestamp,
                    pnl: data.metrics.total_pnl,
                    trades: data.metrics.total_trades,
                    win_rate: data.metrics.win_rate,
                });
            }
        }
        
        return results.sort((a, b) => new Date(b.timestamp) - new Date(a.timestamp));
    }

    async runOptimization(params) {
        await this.delay();
        const taskId = 'opt_' + Date.now();
        
        // Simulate optimization
        let progress = 0;
        const interval = setInterval(() => {
            progress += Math.random() * 10;
            if (progress >= 100) {
                progress = 100;
                clearInterval(interval);
                this._mockOptimizationComplete(taskId, params);
            }
            localStorage.setItem(`opt_progress_${taskId}`, JSON.stringify({ progress }));
        }, 500);

        return { task_id: taskId, status: 'running' };
    }

    _mockOptimizationComplete(taskId, params) {
        const trials = [];
        const numTrials = params.n_trials || 50;
        
        for (let i = 0; i < numTrials; i++) {
            trials.push({
                trial_id: i + 1,
                objective_value: Math.random() * 2 - 0.5,
                parameters: {
                    orderbook_imbalance_threshold: 0.1 + Math.random() * 0.4,
                    volume_imbalance_threshold: 0.3 + Math.random() * 0.5,
                    take_profit_pct: 0.5 + Math.random() * 2.5,
                    stop_loss_pct: 0.3 + Math.random() * 1.7,
                },
                metrics: {
                    sharpe_ratio: Math.random() * 2,
                    total_pnl_pct: (Math.random() - 0.3) * 5,
                    win_rate: 0.35 + Math.random() * 0.25,
                },
            });
        }

        trials.sort((a, b) => b.objective_value - a.objective_value);

        const results = {
            best_parameters: trials[0].parameters,
            best_objective: trials[0].objective_value,
            best_metrics: trials[0].metrics,
            total_trials: numTrials,
            trials: trials,
            timestamp: new Date().toISOString(),
        };

        localStorage.setItem(`opt_${taskId}`, JSON.stringify(results));
    }

    async getOptimizationStatus(taskId) {
        await this.delay(200);
        const stored = localStorage.getItem(`opt_${taskId}`);
        const progress = localStorage.getItem(`opt_progress_${taskId}`);
        
        if (stored) {
            return { task_id: taskId, status: 'completed', progress: 100 };
        }
        
        if (progress) {
            return { task_id: taskId, status: 'running', ...JSON.parse(progress) };
        }
        
        return { task_id: taskId, status: 'pending', progress: 0 };
    }

    async getOptimizationResults(taskId) {
        await this.delay(300);
        const stored = localStorage.getItem(`opt_${taskId}`);
        
        if (stored) {
            return JSON.parse(stored);
        }
        throw new Error('Results not found');
    }

    async listDataFiles() {
        await this.delay(300);
        return {
            backtesting_sets: [
                { name: 'BTCUSDT_2024-01-01.parquet', size: '15.2 MB', records: 125000 },
                { name: 'BTCUSDT_2024-01-02.parquet', size: '14.8 MB', records: 122000 },
                { name: 'ETHUSDT_2024-01-01.parquet', size: '12.1 MB', records: 98000 },
            ],
            orderbook: [
                { name: 'orderbook_BTCUSDT_20240101.parquet', size: '45.3 MB', records: 450000 },
            ],
            trades: [
                { name: 'trades_BTCUSDT_20240101.parquet', size: '28.7 MB', records: 280000 },
            ],
        };
    }

    async getDataStats() {
        await this.delay(200);
        return {
            backtesting_sets: { files: 22, date_range: '2024-01-01 to 2024-01-22' },
            orderbook: { files: 15, date_range: '2024-01-01 to 2024-01-15' },
            trades: { files: 18, date_range: '2024-01-01 to 2024-01-18' },
        };
    }

    async getDashboardMetrics() {
        await this.delay(300);
        return {
            total_pnl: 12450.32,
            total_pnl_pct: 5.2,
            win_rate: 58.4,
            sharpe_ratio: 1.85,
            max_drawdown: -8.3,
            total_trades: 2943,
            recent_trades: this._generateRecentTrades(),
            equity_curve: this._generateEquityCurve(),
        };
    }

    _generateRecentTrades() {
        const trades = [];
        for (let i = 0; i < 20; i++) {
            const pnl = (Math.random() - 0.45) * 150;
            trades.push({
                time: new Date(Date.now() - i * 3600000).toISOString(),
                symbol: Math.random() > 0.5 ? 'BTCUSDT' : 'ETHUSDT',
                side: Math.random() > 0.5 ? 'LONG' : 'SHORT',
                entry: (40000 + Math.random() * 5000).toFixed(2),
                exit: (40000 + Math.random() * 5000).toFixed(2),
                pnl: pnl.toFixed(2),
                duration: `${Math.floor(Math.random() * 60)}m`,
            });
        }
        return trades;
    }

    _generateEquityCurve() {
        const points = [];
        let value = 10000;
        for (let i = 0; i < 100; i++) {
            value += (Math.random() - 0.45) * 100;
            points.push({
                time: Date.now() - (100 - i) * 3600000,
                value: value,
            });
        }
        return points;
    }
}

// Export API instance
// Use real BacktestAPI for actual backend connection (auto-detects origin)
const api = new BacktestAPI();

// For development without backend, use mock:
// const api = new MockBacktestAPI();
