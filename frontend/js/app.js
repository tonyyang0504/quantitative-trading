/**
 * Main Application Module
 * Handles page navigation, form interactions, and UI state
 */

// ========================
// Constants
// ========================

// Dynamically determine API base URL from current page location
const API_BASE = window.location.origin;

// ========================
// State Management
// ========================

const appState = {
    currentPage: 'live-market',
    sidebarCollapsed: false,
    theme: 'dark',
    backtestTask: null,
    optimizationTask: null,
    settings: {
        apiHost: '', // Empty means use current origin
        apiTimeout: 60,
        decimalPlaces: 4,
        autoRefresh: true,
    },
};

// ========================
// Initialization
// ========================

document.addEventListener('DOMContentLoaded', () => {
    initNavigation();
    initFormHandlers();
    initUIInteractions();
    loadSettings();
    loadProxyConfig();
    loadSymbols();
    checkBackendStatus();
    loadDashboardData();
    initTradesInfiniteScroll();
    // Initialize charts after a short delay (wait for symbols to load)
    setTimeout(() => {
        initKlineChart();
        initSignalChart();
        
        // Load persisted chart data after charts are initialized
        loadChartData();
        
        // Restore chart data after a short delay (wait for charts to fully render)
        setTimeout(() => {
            restoreChartData();
        }, 500);
    }, 1000);
    
    // Save chart data periodically (every 30 seconds) and on page unload
    setInterval(saveChartData, 30000);
    window.addEventListener('beforeunload', saveChartData);
});

/**
 * Initialize navigation
 */
function initNavigation() {
    const navItems = document.querySelectorAll('.nav-item');
    
    navItems.forEach(item => {
        item.addEventListener('click', (e) => {
            e.preventDefault();
            const page = item.dataset.page;
            navigateTo(page);
        });
    });

    // Menu toggle for mobile
    const menuToggle = document.getElementById('menuToggle');
    if (menuToggle) {
        menuToggle.addEventListener('click', toggleSidebar);
    }

    // Check for hash in URL
    if (window.location.hash) {
        const page = window.location.hash.slice(1);
        navigateTo(page);
    }
}

/**
 * Navigate to a page
 */
function navigateTo(page) {
    // Update state
    appState.currentPage = page;
    
    // Update nav items
    document.querySelectorAll('.nav-item').forEach(item => {
        item.classList.toggle('active', item.dataset.page === page);
    });
    
    // Update pages
    document.querySelectorAll('.page').forEach(p => {
        p.classList.remove('active');
    });
    
    const targetPage = document.getElementById(`${page}-page`);
    if (targetPage) {
        targetPage.classList.add('active');
    }
    
    // Update page title
    const titles = {
        'live-market': 'Live Market',
        backtest: 'Backtest',
        optimization: 'Parameter Optimization',
        results: 'Results Browser',
        data: 'Data Management',
        settings: 'Settings',
    };
    
    document.querySelector('.page-title').textContent = titles[page] || page;
    
    // Update URL hash
    window.location.hash = page;
    
    // Load page-specific data
    loadPageData(page);
    
    // Close sidebar on mobile
    if (window.innerWidth < 992) {
        document.querySelector('.sidebar').classList.remove('open');
    }
}

/**
 * Load page-specific data
 */
function loadPageData(page) {
    switch (page) {
        case 'live-market':
            loadDashboardData();
            break;
        case 'results':
            loadResultsList();
            break;
        case 'data':
            loadDataOverview();
            break;
    }
}

/**
 * Toggle sidebar
 */
function toggleSidebar() {
    const sidebar = document.querySelector('.sidebar');
    
    if (window.innerWidth < 992) {
        sidebar.classList.toggle('open');
    } else {
        sidebar.classList.toggle('collapsed');
        appState.sidebarCollapsed = sidebar.classList.contains('collapsed');
    }
}

// ========================
// Form Handlers
// ========================

function initFormHandlers() {
    // Backtest form
    const backtestForm = document.getElementById('backtest-form');
    if (backtestForm) {
        backtestForm.addEventListener('submit', handleBacktestSubmit);
    }
    
    // Config file import handler
    const configFileInput = document.getElementById('config-file-input');
    if (configFileInput) {
        configFileInput.addEventListener('change', handleConfigFileImport);
    }
    
    // Optimization form
    const optForm = document.getElementById('optimization-form');
    if (optForm) {
        optForm.addEventListener('submit', handleOptimizationSubmit);
    }
    
    // Settings form
    const settingsForm = document.getElementById('settings-form');
    if (settingsForm) {
        settingsForm.addEventListener('submit', handleSettingsSubmit);
    }
    
    // Walk-forward toggle
    const wfCheck = document.getElementById('walk-forward-check');
    if (wfCheck) {
        wfCheck.addEventListener('change', toggleWalkForward);
    }
    
    // Objective function toggle
    const objSelect = document.getElementById('opt-objective');
    if (objSelect) {
        objSelect.addEventListener('change', toggleCompositeWeights);
    }
    
    // Slider-input synchronization
    initSliderSync();
    
    // Collapsible sections
    initCollapsibles();
    
    // Weight sliders
    initWeightSliders();
    
    // Load default config on page load
    loadDefaultConfig();
    
    // Load symbols for both backtest and optimization (always from backtesting_sets)
    loadBacktestSymbols('symbol');
    loadBacktestSymbols('opt-symbol');
    
    // Initialize live strategy parameters panel
    initLiveStrategyParams();
}

/**
 * Load available symbols from backtesting_sets folder
 */
async function loadBacktestSymbols(symbolSelectId) {
    const symbolSelect = document.getElementById(symbolSelectId);
    
    if (!symbolSelect) return;
    
    const apiBase = appState.settings.apiHost || window.location.origin;
    
    // Show loading state
    symbolSelect.innerHTML = '<option value="">Loading...</option>';
    
    try {
        // Always load from backtesting_sets only
        const response = await fetch(`${apiBase}/api/data/symbols?data_source=backtesting_sets`);
        const data = await response.json();
        
        symbolSelect.innerHTML = '';
        
        if (data.symbols && data.symbols.length > 0) {
            data.symbols.forEach(symbol => {
                const option = document.createElement('option');
                option.value = symbol;
                option.textContent = symbol;
                symbolSelect.appendChild(option);
            });
            
            // Add "All Symbols" option
            const allOption = document.createElement('option');
            allOption.value = 'all';
            allOption.textContent = 'All Symbols';
            symbolSelect.appendChild(allOption);
        } else {
            // Fallback defaults
            symbolSelect.innerHTML = `
                <option value="BTCFDUSD">BTCFDUSD</option>
                <option value="ETHFDUSD">ETHFDUSD</option>
                <option value="all">All Symbols</option>
            `;
        }
    } catch (error) {
        console.error('Error loading symbols:', error);
        // Fallback defaults on error
        symbolSelect.innerHTML = `
            <option value="BTCFDUSD">BTCFDUSD</option>
            <option value="ETHFDUSD">ETHFDUSD</option>
            <option value="all">All Symbols</option>
        `;
    }
}

/**
 * Handle config file import
 */
function handleConfigFileImport(e) {
    const file = e.target.files[0];
    if (!file) return;
    
    const reader = new FileReader();
    reader.onload = function(event) {
        try {
            const config = JSON.parse(event.target.result);
            applyConfigToForm(config);
            showToast('Configuration imported successfully!', 'success');
        } catch (error) {
            showToast('Failed to parse config file: ' + error.message, 'error');
        }
    };
    reader.readAsText(file);
    
    // Clear file input so same file can be re-imported
    e.target.value = '';
}

/**
 * Apply config JSON to form fields
 */
function applyConfigToForm(config) {
    // Volume Analyzer
    if (config.volume_analyzer) {
        setFormValue('lookback_periods', config.volume_analyzer.lookback_periods);
        setFormValue('volume_surge_threshold', config.volume_analyzer.volume_surge_threshold);
        setFormValue('imbalance_threshold', config.volume_analyzer.imbalance_threshold);
        setFormValue('institutional_threshold', config.volume_analyzer.institutional_threshold);
    }
    
    // Signal Generation - 4-Component Weights
    if (config.signal_generation) {
        setFormValue('ob_weight', config.signal_generation.ob_weight);
        setFormValue('volume_signal_weight', config.signal_generation.volume_signal_weight);
        setFormValue('volume_confirmation_weight', config.signal_generation.volume_confirmation_weight);
        setFormValue('velocity_weight', config.signal_generation.velocity_weight);
        setFormValue('base_threshold', config.signal_generation.base_threshold);
        setFormValue('confidence_threshold', config.signal_generation.confidence_threshold);
        setFormValue('min_volume_confidence', config.signal_generation.min_volume_confidence);
        setFormValue('volume_veto_threshold', config.signal_generation.volume_veto_threshold);
    }
    
    // Dynamic Threshold
    if (config.dynamic_threshold) {
        setFormCheckbox('use_dynamic_orderbook_threshold', config.dynamic_threshold.use_dynamic_orderbook_threshold);
        setFormCheckbox('use_dynamic_volume_threshold', config.dynamic_threshold.use_dynamic_volume_threshold);
        setFormValue('target_volatility', config.dynamic_threshold.target_volatility);
        setFormValue('volatility_lookback', config.dynamic_threshold.volatility_lookback);
        setFormValue('min_vol_adjustment', config.dynamic_threshold.min_vol_adjustment);
        setFormValue('max_vol_adjustment', config.dynamic_threshold.max_vol_adjustment);
    }
    
    // TP/SL
    if (config.tp_sl) {
        setFormCheckbox('use_dynamic_tp_sl', config.tp_sl.use_dynamic_tp_sl);
        setFormCheckbox('use_dynamic_rr_ratio', config.tp_sl.use_dynamic_rr_ratio);
        setFormValue('target_rr_ratio', config.tp_sl.target_rr_ratio);
        setFormValue('trailing_stop_ratio', config.tp_sl.trailing_stop_ratio);
        setFormValue('min_edge_pct', config.tp_sl.min_edge_pct);
        setFormValue('static_stop_loss_pct', config.tp_sl.static_stop_loss_pct);
        setFormValue('static_take_profit_pct', config.tp_sl.static_take_profit_pct);
        setFormValue('static_trailing_stop_pct', config.tp_sl.static_trailing_stop_pct);
    }
    
    // Orderbook Dynamics
    if (config.orderbook_dynamics) {
        setFormValue('ob_lookback_seconds', config.orderbook_dynamics.lookback_seconds);
        setFormValue('ob_num_levels', config.orderbook_dynamics.num_levels);
        setFormValue('ob_min_observations', config.orderbook_dynamics.min_observations);
        setFormValue('ob_confidence_factor', config.orderbook_dynamics.confidence_factor);
        setFormValue('trending_rr_ratio', config.orderbook_dynamics.trending_rr_ratio);
        setFormValue('normal_rr_ratio', config.orderbook_dynamics.normal_rr_ratio);
        setFormValue('ranging_rr_ratio', config.orderbook_dynamics.ranging_rr_ratio);
    }
    
    // Risk Management
    if (config.risk_management) {
        setFormValue('circuit_breaker_loss_pct', config.risk_management.circuit_breaker_loss_pct);
        setFormValue('circuit_breaker_duration', config.risk_management.circuit_breaker_duration);
        setFormValue('max_position_size_pct', config.risk_management.max_position_size_pct);
        setFormValue('max_total_exposure_pct', config.risk_management.max_total_exposure_pct);
        setFormValue('max_daily_loss_pct', config.risk_management.max_daily_loss_pct);
        setFormValue('max_drawdown_pct', config.risk_management.max_drawdown_pct);
        setFormValue('min_volatility', config.risk_management.min_volatility);
        setFormValue('max_volatility', config.risk_management.max_volatility);
        setFormValue('max_hold_periods', config.risk_management.max_hold_periods);
    }
    
    // Fees
    if (config.fees) {
        setFormValue('maker_fee_rate', config.fees.maker_fee_rate);
        setFormValue('taker_fee_rate', config.fees.taker_fee_rate);
        setFormValue('max_spread_pct', config.fees.max_spread_pct);
    }
    
    // Latency Simulation
    if (config.latency_simulation) {
        setFormCheckbox('latency_enabled', config.latency_simulation.enabled);
        setFormValue('execution_latency_ms', config.latency_simulation.execution_latency_ms);
        setFormValue('latency_jitter_ms', config.latency_simulation.latency_jitter_ms);
    }
    
    // Warmup
    if (config.warmup) {
        setFormValue('min_1m_bars', config.warmup.min_1m_bars);
        setFormValue('min_5m_bars', config.warmup.min_5m_bars);
        setFormValue('min_trades_for_signal', config.warmup.min_trades_for_signal);
        setFormValue('min_volume_multiplier', config.warmup.min_volume_multiplier);
    }
    
    // Capital
    if (config.capital) {
        setFormValue('initial_capital', config.capital.initial_capital);
    }
    
    // Expected Value
    if (config.expected_value) {
        setFormValue('ev_base_probability', config.expected_value.ev_base_probability);
        setFormValue('min_expected_value', config.expected_value.min_expected_value);
        setFormValue('ev_strength_multiplier', config.expected_value.ev_strength_multiplier);
        setFormValue('ev_confidence_multiplier', config.expected_value.ev_confidence_multiplier);
        setFormValue('ev_confirmation_multiplier', config.expected_value.ev_confirmation_multiplier);
    }
}

function setFormValue(name, value) {
    const input = document.querySelector(`[name="${name}"]`);
    if (input && value !== undefined) {
        input.value = value;
    }
}

function setFormCheckbox(name, checked) {
    const input = document.querySelector(`[name="${name}"]`);
    if (input && checked !== undefined) {
        input.checked = checked;
    }
}

/**
 * Load default config from server
 */
async function loadDefaultConfig() {
    try {
        const response = await fetch('/api/config/default');
        if (response.ok) {
            const config = await response.json();
            applyConfigToForm(config);
        }
    } catch (error) {
        console.log('Could not load default config from server, using form defaults');
    }
}

/**
 * Export current form values as JSON
 */
function exportCurrentConfig() {
    const config = buildConfigFromForm();
    
    const blob = new Blob([JSON.stringify(config, null, 4)], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = 'backtest_config.json';
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
    
    showToast('Configuration exported!', 'success');
}

/**
 * Download a result CSV file from the server
 */
function downloadResultFile(filename) {
    const url = `/api/results/download/${filename}`;
    const a = document.createElement('a');
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    
    showToast(`Downloading ${filename}...`, 'success');
}

/**
 * Build config object from form values
 */
function buildConfigFromForm() {
    return {
        volume_analyzer: {
            lookback_periods: getFormInt('lookback_periods'),
            volume_surge_threshold: getFormFloat('volume_surge_threshold'),
            imbalance_threshold: getFormFloat('imbalance_threshold'),
            institutional_threshold: getFormFloat('institutional_threshold'),
        },
        signal_generation: {
            ob_weight: getFormFloat('ob_weight'),
            volume_signal_weight: getFormFloat('volume_signal_weight'),
            volume_confirmation_weight: getFormFloat('volume_confirmation_weight'),
            velocity_weight: getFormFloat('velocity_weight'),
            base_threshold: getFormFloat('base_threshold'),
            confidence_threshold: getFormFloat('confidence_threshold'),
            min_volume_confidence: getFormFloat('min_volume_confidence'),
            volume_veto_threshold: getFormFloat('volume_veto_threshold'),
        },
        dynamic_threshold: {
            use_dynamic_orderbook_threshold: getFormCheckbox('use_dynamic_orderbook_threshold'),
            use_dynamic_volume_threshold: getFormCheckbox('use_dynamic_volume_threshold'),
            target_volatility: getFormFloat('target_volatility'),
            volatility_lookback: getFormInt('volatility_lookback'),
            min_vol_adjustment: getFormFloat('min_vol_adjustment'),
            max_vol_adjustment: getFormFloat('max_vol_adjustment'),
        },
        tp_sl: {
            use_dynamic_tp_sl: getFormCheckbox('use_dynamic_tp_sl'),
            use_dynamic_rr_ratio: getFormCheckbox('use_dynamic_rr_ratio'),
            target_rr_ratio: getFormFloat('target_rr_ratio'),
            trailing_stop_ratio: getFormFloat('trailing_stop_ratio'),
            min_edge_pct: getFormFloat('min_edge_pct'),
            static_stop_loss_pct: getFormFloat('static_stop_loss_pct'),
            static_take_profit_pct: getFormFloat('static_take_profit_pct'),
            static_trailing_stop_pct: getFormFloat('static_trailing_stop_pct'),
        },
        orderbook_dynamics: {
            lookback_seconds: getFormFloat('ob_lookback_seconds'),
            num_levels: getFormInt('ob_num_levels'),
            min_observations: getFormInt('ob_min_observations'),
            confidence_factor: getFormFloat('ob_confidence_factor'),
            trending_rr_ratio: getFormFloat('trending_rr_ratio'),
            normal_rr_ratio: getFormFloat('normal_rr_ratio'),
            ranging_rr_ratio: getFormFloat('ranging_rr_ratio'),
        },
        risk_management: {
            circuit_breaker_loss_pct: getFormFloat('circuit_breaker_loss_pct'),
            circuit_breaker_duration: getFormInt('circuit_breaker_duration'),
            max_position_size_pct: getFormFloat('max_position_size_pct'),
            max_total_exposure_pct: getFormFloat('max_total_exposure_pct'),
            max_daily_loss_pct: getFormFloat('max_daily_loss_pct'),
            max_drawdown_pct: getFormFloat('max_drawdown_pct'),
            min_volatility: getFormFloat('min_volatility'),
            max_volatility: getFormFloat('max_volatility'),
            max_hold_periods: getFormInt('max_hold_periods'),
        },
        fees: {
            maker_fee_rate: getFormFloat('maker_fee_rate'),
            taker_fee_rate: getFormFloat('taker_fee_rate'),
            max_spread_pct: getFormFloat('max_spread_pct'),
        },
        latency_simulation: {
            enabled: getFormCheckbox('latency_enabled'),
            execution_latency_ms: getFormInt('execution_latency_ms'),
            latency_jitter_ms: getFormInt('latency_jitter_ms'),
        },
        warmup: {
            min_1m_bars: getFormInt('min_1m_bars'),
            min_5m_bars: getFormInt('min_5m_bars'),
            min_trades_for_signal: getFormInt('min_trades_for_signal'),
            min_volume_multiplier: getFormFloat('min_volume_multiplier'),
        },
        capital: {
            initial_capital: getFormFloat('initial_capital'),
        },
        expected_value: {
            ev_base_probability: getFormFloat('ev_base_probability'),
            min_expected_value: getFormFloat('min_expected_value'),
            ev_strength_multiplier: getFormFloat('ev_strength_multiplier'),
            ev_confidence_multiplier: getFormFloat('ev_confidence_multiplier'),
            ev_confirmation_multiplier: getFormFloat('ev_confirmation_multiplier'),
        },
    };
}

function getFormFloat(name) {
    const input = document.querySelector(`[name="${name}"]`);
    return input ? parseFloat(input.value) || 0 : 0;
}

function getFormInt(name) {
    const input = document.querySelector(`[name="${name}"]`);
    return input ? parseInt(input.value, 10) || 0 : 0;
}

function getFormCheckbox(name) {
    const input = document.querySelector(`[name="${name}"]`);
    return input ? input.checked : false;
}

/**
 * Build flat params object from form for API submission
 */
function buildFlatParamsFromForm() {
    return {
        // Capital
        initial_capital: getFormFloat('initial_capital'),
        
        // Volume Analyzer
        lookback_periods: getFormInt('lookback_periods'),
        volume_surge_threshold: getFormFloat('volume_surge_threshold'),
        imbalance_threshold: getFormFloat('imbalance_threshold'),
        institutional_threshold: getFormFloat('institutional_threshold'),
        
        // Signal Generation - 4-Component Weights
        ob_weight: getFormFloat('ob_weight'),
        volume_signal_weight: getFormFloat('volume_signal_weight'),
        volume_confirmation_weight: getFormFloat('volume_confirmation_weight'),
        velocity_weight: getFormFloat('velocity_weight'),
        base_threshold: getFormFloat('base_threshold'),
        confidence_threshold: getFormFloat('confidence_threshold'),
        min_volume_confidence: getFormFloat('min_volume_confidence'),
        volume_veto_threshold: getFormFloat('volume_veto_threshold'),
        
        // Dynamic Threshold
        use_dynamic_orderbook_threshold: getFormCheckbox('use_dynamic_orderbook_threshold'),
        use_dynamic_volume_threshold: getFormCheckbox('use_dynamic_volume_threshold'),
        target_volatility: getFormFloat('target_volatility'),
        volatility_lookback: getFormInt('volatility_lookback'),
        min_vol_adjustment: getFormFloat('min_vol_adjustment'),
        max_vol_adjustment: getFormFloat('max_vol_adjustment'),
        
        // TP/SL
        use_dynamic_tp_sl: getFormCheckbox('use_dynamic_tp_sl'),
        use_dynamic_rr_ratio: getFormCheckbox('use_dynamic_rr_ratio'),
        target_rr_ratio: getFormFloat('target_rr_ratio'),
        trailing_stop_ratio: getFormFloat('trailing_stop_ratio'),
        min_edge_pct: getFormFloat('min_edge_pct'),
        static_stop_loss_pct: getFormFloat('static_stop_loss_pct'),
        static_take_profit_pct: getFormFloat('static_take_profit_pct'),
        static_trailing_stop_pct: getFormFloat('static_trailing_stop_pct'),
        
        // Orderbook Dynamics
        ob_lookback_seconds: getFormFloat('ob_lookback_seconds'),
        ob_num_levels: getFormInt('ob_num_levels'),
        ob_min_observations: getFormInt('ob_min_observations'),
        ob_confidence_factor: getFormFloat('ob_confidence_factor'),
        trending_rr_ratio: getFormFloat('trending_rr_ratio'),
        normal_rr_ratio: getFormFloat('normal_rr_ratio'),
        ranging_rr_ratio: getFormFloat('ranging_rr_ratio'),
        
        // Risk Management
        circuit_breaker_loss_pct: getFormFloat('circuit_breaker_loss_pct'),
        circuit_breaker_duration: getFormInt('circuit_breaker_duration'),
        max_position_size_pct: getFormFloat('max_position_size_pct'),
        max_total_exposure_pct: getFormFloat('max_total_exposure_pct'),
        max_daily_loss_pct: getFormFloat('max_daily_loss_pct'),
        max_drawdown_pct: getFormFloat('max_drawdown_pct'),
        min_volatility: getFormFloat('min_volatility'),
        max_volatility: getFormFloat('max_volatility'),
        max_hold_periods: getFormInt('max_hold_periods'),
        
        // Fees
        maker_fee_rate: getFormFloat('maker_fee_rate'),
        taker_fee_rate: getFormFloat('taker_fee_rate'),
        max_spread_pct: getFormFloat('max_spread_pct'),
        
        // Latency Simulation
        latency_enabled: getFormCheckbox('latency_enabled'),
        execution_latency_ms: getFormInt('execution_latency_ms'),
        latency_jitter_ms: getFormInt('latency_jitter_ms'),
        
        // Warmup
        min_1m_bars: getFormInt('min_1m_bars'),
        min_5m_bars: getFormInt('min_5m_bars'),
        min_trades_for_signal: getFormInt('min_trades_for_signal'),
        min_volume_multiplier: getFormFloat('min_volume_multiplier'),
        
        // Expected Value
        ev_base_probability: getFormFloat('ev_base_probability'),
        min_expected_value: getFormFloat('min_expected_value'),
        ev_strength_multiplier: getFormFloat('ev_strength_multiplier'),
        ev_confidence_multiplier: getFormFloat('ev_confidence_multiplier'),
        ev_confirmation_multiplier: getFormFloat('ev_confirmation_multiplier'),
    };
}

/**
 * Handle backtest form submission
 */
async function handleBacktestSubmit(e) {
    e.preventDefault();
    
    // Build params from form - all values come from form now
    const params = {
        // Data selection
        symbol: document.querySelector('[name="symbol"]').value,
        data_source: document.querySelector('[name="data_source"]').value,
        
        // Use form values (no config defaults mode - form IS the config)
        use_config_defaults: false,
        
        // Build full config from form
        ...buildFlatParamsFromForm(),
    };
    
    // Show progress
    const progressContainer = document.getElementById('backtest-progress');
    const progressFill = document.getElementById('progress-fill');
    const progressText = document.getElementById('progress-text');
    const runBtn = document.getElementById('run-backtest-btn');
    const stopBtn = document.getElementById('stop-backtest-btn');
    
    progressContainer.style.display = 'flex';
    runBtn.disabled = true;
    runBtn.innerHTML = '<i class="fas fa-spinner fa-spin"></i> Running...';
    if (stopBtn) stopBtn.style.display = 'inline-flex';
    
    // Store poll interval for potential cancellation
    let pollInterval = null;
    appState.backtestPollInterval = null;
    
    try {
        // Start backtest
        const response = await api.runBacktest(params);
        appState.backtestTask = response.task_id;
        
        // Poll for status
        pollInterval = setInterval(async () => {
            try {
                const status = await api.getBacktestStatus(appState.backtestTask);
                
                progressFill.style.width = `${status.progress}%`;
                progressText.textContent = `${Math.round(status.progress)}%`;
                
                if (status.status === 'completed') {
                    clearInterval(pollInterval);
                    appState.backtestPollInterval = null;
                    const results = await api.getBacktestResults(appState.backtestTask);
                    displayBacktestResults(results);
                    showToast('Backtest completed successfully!', 'success');
                    
                    runBtn.disabled = false;
                    runBtn.innerHTML = '<i class="fas fa-play"></i> Run';
                    if (stopBtn) stopBtn.style.display = 'none';
                    appState.backtestTask = null;
                } else if (status.status === 'failed') {
                    clearInterval(pollInterval);
                    appState.backtestPollInterval = null;
                    showToast('Backtest failed: ' + status.error, 'error');
                    
                    runBtn.disabled = false;
                    runBtn.innerHTML = '<i class="fas fa-play"></i> Run';
                    if (stopBtn) stopBtn.style.display = 'none';
                    appState.backtestTask = null;
                } else if (status.status === 'cancelled') {
                    clearInterval(pollInterval);
                    appState.backtestPollInterval = null;
                    showToast('Backtest cancelled', 'info');
                    
                    runBtn.disabled = false;
                    runBtn.innerHTML = '<i class="fas fa-play"></i> Run';
                    if (stopBtn) stopBtn.style.display = 'none';
                    appState.backtestTask = null;
                }
            } catch (error) {
                clearInterval(pollInterval);
                appState.backtestPollInterval = null;
                showToast('Error checking status: ' + error.message, 'error');
                runBtn.disabled = false;
                runBtn.innerHTML = '<i class="fas fa-play"></i> Run';
                if (stopBtn) stopBtn.style.display = 'none';
            }
        }, 1000);
        
        appState.backtestPollInterval = pollInterval;
        
    } catch (error) {
        showToast('Failed to start backtest: ' + error.message, 'error');
        runBtn.disabled = false;
        runBtn.innerHTML = '<i class="fas fa-play"></i> Run';
        if (stopBtn) stopBtn.style.display = 'none';
        progressContainer.style.display = 'none';
    }
}

/**
 * Stop the running backtest
 */
async function stopBacktest() {
    if (!appState.backtestTask) {
        showToast('No backtest running', 'warning');
        return;
    }
    
    const stopBtn = document.getElementById('stop-backtest-btn');
    const runBtn = document.getElementById('run-backtest-btn');
    const progressContainer = document.getElementById('backtest-progress');
    
    if (stopBtn) {
        stopBtn.disabled = true;
        stopBtn.innerHTML = '<i class="fas fa-spinner fa-spin"></i> Stopping...';
    }
    
    try {
        const apiBase = appState.settings.apiHost || window.location.origin;
        const response = await fetch(`${apiBase}/api/backtest/cancel/${appState.backtestTask}`, {
            method: 'POST'
        });
        
        // Clear the poll interval
        if (appState.backtestPollInterval) {
            clearInterval(appState.backtestPollInterval);
            appState.backtestPollInterval = null;
        }
        
        if (response.ok) {
            showToast('Backtest stopped', 'info');
        } else {
            throw new Error('Failed to stop backtest');
        }
    } catch (error) {
        console.error('Error stopping backtest:', error);
        showToast('Failed to stop: ' + error.message, 'error');
    }
    
    // Reset UI
    if (runBtn) {
        runBtn.disabled = false;
        runBtn.innerHTML = '<i class="fas fa-play"></i> Run';
    }
    if (stopBtn) {
        stopBtn.disabled = false;
        stopBtn.innerHTML = '<i class="fas fa-stop"></i> Stop';
        stopBtn.style.display = 'none';
    }
    if (progressContainer) {
        progressContainer.style.display = 'none';
    }
    
    appState.backtestTask = null;
}

/**
 * Display backtest results with tabs
 */
function displayBacktestResults(results) {
    const container = document.getElementById('backtest-results');
    
    const metrics = results.metrics;
    const pnlClass = parseFloat(metrics.total_pnl) >= 0 ? 'positive' : 'negative';
    const baselineClass = parseFloat(metrics.strategy_vs_baseline) >= 0 ? 'positive' : 'negative';
    
    // CSV download buttons (if files are available)
    const csvFiles = results.csv_files || {};
    const downloadButtons = csvFiles.trades || csvFiles.metrics ? `
        <div class="download-section">
            <span class="download-label"><i class="fas fa-file-csv"></i> Export Results:</span>
            ${csvFiles.trades ? `<button class="btn btn-outline btn-sm" onclick="downloadResultFile('${csvFiles.trades}')"><i class="fas fa-download"></i> Trades CSV</button>` : ''}
            ${csvFiles.metrics ? `<button class="btn btn-outline btn-sm" onclick="downloadResultFile('${csvFiles.metrics}')"><i class="fas fa-download"></i> Metrics CSV</button>` : ''}
        </div>
    ` : '';
    
    container.innerHTML = `
        <div class="results-header">
            <h4>📊 Backtest Results</h4>
            <span class="data-file">${results.data_file || 'N/A'}</span>
        </div>
        
        <!-- Key Metrics Summary Bar -->
        <div class="key-metrics-bar">
            <div class="key-metric">
                <span class="key-label">PnL</span>
                <span class="key-value ${pnlClass}">$${parseFloat(metrics.total_pnl).toFixed(2)} (${parseFloat(metrics.total_pnl_pct).toFixed(2)}%)</span>
            </div>
            <div class="key-metric">
                <span class="key-label">Trades</span>
                <span class="key-value">${metrics.total_trades}</span>
            </div>
            <div class="key-metric">
                <span class="key-label">Win Rate</span>
                <span class="key-value">${metrics.win_rate}%</span>
            </div>
            <div class="key-metric">
                <span class="key-label">Profit Factor</span>
                <span class="key-value">${metrics.profit_factor}</span>
            </div>
            <div class="key-metric">
                <span class="key-label">Max DD</span>
                <span class="key-value negative">${metrics.max_drawdown}%</span>
            </div>
        </div>
        
        ${downloadButtons}
        
        <!-- Charts Section (above tabs) -->
        <div class="charts-container">
            <div class="chart-section">
                <h5>Equity Curve</h5>
                <div id="backtest-equity-chart" style="height: 200px;"></div>
            </div>
            <div class="chart-row">
                <div class="chart-section half">
                    <h5>Trade PnL Distribution</h5>
                    <div id="backtest-pnl-chart" style="height: 150px;"></div>
                </div>
                <div class="chart-section half">
                    <h5>Drawdown</h5>
                    <div id="backtest-drawdown-chart" style="height: 150px;"></div>
                </div>
            </div>
        </div>
        
        <!-- Results Tabs -->
        <div class="results-tabs">
            <button class="results-tab active" data-tab="summary">Summary</button>
            <button class="results-tab" data-tab="trades">Trade Analysis</button>
            <button class="results-tab" data-tab="history">Trade History</button>
        </div>
        
        <!-- Summary Tab -->
        <div class="results-tab-content active" id="tab-summary">
            <div class="metrics-section">
                <h5>Performance Summary</h5>
                <div class="metrics-grid">
                    <div class="metric-item highlight">
                        <div class="label">Total PnL</div>
                        <div class="value ${pnlClass}">$${parseFloat(metrics.total_pnl).toFixed(2)}</div>
                    </div>
                    <div class="metric-item highlight">
                        <div class="label">PnL %</div>
                        <div class="value ${pnlClass}">${parseFloat(metrics.total_pnl_pct).toFixed(4)}%</div>
                    </div>
                    <div class="metric-item">
                        <div class="label">Final Equity</div>
                        <div class="value">$${parseFloat(metrics.final_equity).toFixed(2)}</div>
                    </div>
                    <div class="metric-item">
                        <div class="label">Total Trades</div>
                        <div class="value">${metrics.total_trades}</div>
                    </div>
                    <div class="metric-item">
                        <div class="label">Win Rate</div>
                        <div class="value">${metrics.win_rate}%</div>
                    </div>
                    <div class="metric-item">
                        <div class="label">Profit Factor</div>
                        <div class="value">${metrics.profit_factor}</div>
                    </div>
                </div>
            </div>
            
            <div class="metrics-section">
                <h5>Baseline Comparison</h5>
                <div class="metrics-grid">
                    <div class="metric-item">
                        <div class="label">Baseline (Buy & Hold)</div>
                        <div class="value">${parseFloat(metrics.baseline_pnl_pct || 0).toFixed(4)}%</div>
                    </div>
                    <div class="metric-item">
                        <div class="label">Strategy vs Baseline</div>
                        <div class="value ${baselineClass}">${parseFloat(metrics.strategy_vs_baseline || 0).toFixed(4)}%</div>
                    </div>
                </div>
            </div>
            
            <div class="metrics-section">
                <h5>Risk Metrics</h5>
                <div class="metrics-grid">
                    <div class="metric-item">
                        <div class="label">Sharpe Ratio</div>
                        <div class="value">${metrics.sharpe_ratio}</div>
                    </div>
                    <div class="metric-item">
                        <div class="label">Sortino Ratio</div>
                        <div class="value">${metrics.sortino_ratio}</div>
                    </div>
                    <div class="metric-item">
                        <div class="label">Max Drawdown</div>
                        <div class="value negative">${metrics.max_drawdown}%</div>
                    </div>
                </div>
            </div>
        </div>
        
        <!-- Trade Analysis Tab -->
        <div class="results-tab-content" id="tab-trades">
            <div class="metrics-section">
                <h5>Trade Statistics</h5>
                <div class="metrics-grid">
                    <div class="metric-item">
                        <div class="label">Total Trades</div>
                        <div class="value">${metrics.total_trades}</div>
                    </div>
                    <div class="metric-item">
                        <div class="label">Win Rate</div>
                        <div class="value">${metrics.win_rate}%</div>
                    </div>
                    <div class="metric-item">
                        <div class="label">Winning Trades</div>
                        <div class="value positive">${metrics.winning_trades}</div>
                    </div>
                    <div class="metric-item">
                        <div class="label">Losing Trades</div>
                        <div class="value negative">${metrics.losing_trades}</div>
                    </div>
                    <div class="metric-item">
                        <div class="label">Avg Trade PnL</div>
                        <div class="value">${parseFloat(metrics.avg_trade_pnl).toFixed(4)}%</div>
                    </div>
                    <div class="metric-item">
                        <div class="label">Avg Hold Duration</div>
                        <div class="value">${formatDuration(metrics.avg_hold_duration_seconds)}</div>
                    </div>
                </div>
            </div>
            
            <div class="metrics-section">
                <h5>Win/Loss Analysis</h5>
                <div class="metrics-grid">
                    <div class="metric-item">
                        <div class="label">Avg Win</div>
                        <div class="value positive">${parseFloat(metrics.avg_win_pct || 0).toFixed(4)}%</div>
                    </div>
                    <div class="metric-item">
                        <div class="label">Avg Loss</div>
                        <div class="value negative">${parseFloat(metrics.avg_loss_pct || 0).toFixed(4)}%</div>
                    </div>
                    <div class="metric-item">
                        <div class="label">Max Win</div>
                        <div class="value positive">${parseFloat(metrics.max_win_pct || 0).toFixed(4)}%</div>
                    </div>
                    <div class="metric-item">
                        <div class="label">Max Loss</div>
                        <div class="value negative">${parseFloat(metrics.max_loss_pct || 0).toFixed(4)}%</div>
                    </div>
                    <div class="metric-item">
                        <div class="label">Profit Factor</div>
                        <div class="value">${metrics.profit_factor}</div>
                    </div>
                </div>
            </div>
            
            <div class="metrics-section">
                <h5>Long/Short Breakdown</h5>
                <div class="metrics-grid">
                    <div class="metric-item">
                        <div class="label">Long Trades</div>
                        <div class="value">${metrics.long_count}</div>
                    </div>
                    <div class="metric-item">
                        <div class="label">Short Trades</div>
                        <div class="value">${metrics.short_count}</div>
                    </div>
                    <div class="metric-item">
                        <div class="label">Long PnL</div>
                        <div class="value ${parseFloat(metrics.long_pnl_pct) >= 0 ? 'positive' : 'negative'}">${parseFloat(metrics.long_pnl_pct).toFixed(4)}%</div>
                    </div>
                    <div class="metric-item">
                        <div class="label">Short PnL</div>
                        <div class="value ${parseFloat(metrics.short_pnl_pct) >= 0 ? 'positive' : 'negative'}">${parseFloat(metrics.short_pnl_pct).toFixed(4)}%</div>
                    </div>
                    <div class="metric-item">
                        <div class="label">Long Win Rate</div>
                        <div class="value">${metrics.long_win_rate}%</div>
                    </div>
                    <div class="metric-item">
                        <div class="label">Short Win Rate</div>
                        <div class="value">${metrics.short_win_rate}%</div>
                    </div>
                </div>
            </div>
            
            <div class="metrics-section">
                <h5>Volatility & Threshold</h5>
                <div class="metrics-grid">
                    <div class="metric-item">
                        <div class="label">Avg Volatility</div>
                        <div class="value">${parseFloat(metrics.avg_volatility || 0).toFixed(6)}</div>
                    </div>
                    <div class="metric-item">
                        <div class="label">Min Volatility</div>
                        <div class="value">${parseFloat(metrics.min_volatility || 0).toFixed(6)}</div>
                    </div>
                    <div class="metric-item">
                        <div class="label">Max Volatility</div>
                        <div class="value">${parseFloat(metrics.max_volatility || 0).toFixed(6)}</div>
                    </div>
                    <div class="metric-item">
                        <div class="label">Avg Dynamic Threshold</div>
                        <div class="value">${parseFloat(metrics.avg_dynamic_threshold || 0).toFixed(4)}</div>
                    </div>
                </div>
            </div>
        </div>
        
        <!-- Trade History Tab -->
        <div class="results-tab-content" id="tab-history">
            <div class="trades-section">
                <h5>Trade History (${results.trades.length} trades)</h5>
                <div class="table-wrapper" style="max-height: 500px;">
                    <table class="data-table">
                        <thead>
                            <tr>
                                <th>#</th>
                                <th>Entry Time</th>
                                <th>Side</th>
                                <th>Entry Price</th>
                                <th>Exit Price</th>
                                <th>PnL</th>
                                <th>PnL %</th>
                                <th>Duration</th>
                                <th>Volatility</th>
                                <th>Threshold</th>
                            </tr>
                        </thead>
                        <tbody>
                            ${results.trades.map((t, i) => `
                                <tr>
                                    <td>${i + 1}</td>
                                    <td>${formatTimestamp(t.time)}</td>
                                    <td class="${t.side === 'LONG' ? 'positive' : 'negative'}">${t.side}</td>
                                    <td>$${parseFloat(t.entry_price).toFixed(2)}</td>
                                    <td>$${parseFloat(t.exit_price).toFixed(2)}</td>
                                    <td class="${t.pnl >= 0 ? 'positive' : 'negative'}">$${parseFloat(t.pnl).toFixed(2)}</td>
                                    <td class="${t.pnl_pct >= 0 ? 'positive' : 'negative'}">${parseFloat(t.pnl_pct).toFixed(4)}%</td>
                                    <td>${formatDuration(t.duration)}</td>
                                    <td>${parseFloat(t.volatility || 0).toFixed(6)}</td>
                                    <td>${parseFloat(t.dynamic_threshold || 0).toFixed(4)}</td>
                                </tr>
                            `).join('')}
                        </tbody>
                    </table>
                </div>
            </div>
        </div>
    `;
    
    // Initialize tab switching
    initResultsTabs();
    
    // Initialize charts immediately (they're visible above tabs now)
    setTimeout(() => {
        initBacktestEquityChart(results.equity_curve);
        initBacktestPnLChart(results.trades);
        initBacktestDrawdownChart(results.equity_curve);
    }, 100);
}

/**
 * Initialize results tabs functionality
 */
function initResultsTabs() {
    const tabs = document.querySelectorAll('.results-tab');
    const contents = document.querySelectorAll('.results-tab-content');
    
    tabs.forEach(tab => {
        tab.addEventListener('click', () => {
            // Remove active from all
            tabs.forEach(t => t.classList.remove('active'));
            contents.forEach(c => c.classList.remove('active'));
            
            // Add active to clicked
            tab.classList.add('active');
            const tabId = tab.getAttribute('data-tab');
            document.getElementById(`tab-${tabId}`).classList.add('active');
            
            // Re-render charts when Charts tab is shown
            if (tabId === 'charts') {
                setTimeout(() => {
                    window.dispatchEvent(new Event('resize'));
                }, 50);
            }
        });
    });
}

/**
 * Handle optimization form submission
 */
async function handleOptimizationSubmit(e) {
    e.preventDefault();
    
    const form = e.target;
    const formData = new FormData(form);
    
    const params = {
        // Data selection (same as backtest)
        data_source: formData.get('data_source'),
        symbol: formData.get('symbol'),
        
        // Optimization settings
        method: formData.get('method'),
        n_trials: parseInt(formData.get('n_trials')),
        timeout: parseInt(formData.get('timeout')),
        objective: formData.get('objective'),
        walk_forward: formData.get('walk_forward') === 'on',
    };
    
    if (params.objective === 'composite') {
        params.weights = {
            sharpe: parseFloat(formData.get('weight_sharpe')),
            pnl: parseFloat(formData.get('weight_pnl')),
            win_rate: parseFloat(formData.get('weight_win_rate')),
            max_drawdown: parseFloat(formData.get('weight_drawdown')),
        };
    }
    
    if (params.walk_forward) {
        params.wf_windows = parseInt(formData.get('wf_windows'));
        params.wf_train_ratio = parseFloat(formData.get('wf_train_ratio'));
    }
    
    // Get selected parameters and their ranges
    const selectedParams = formData.getAll('optimize_params');
    params.parameters = selectedParams;
    
    // Collect parameter ranges - use standardized naming convention
    // All parameters use param_{paramName}_min and param_{paramName}_max
    const paramRanges = {};
    
    selectedParams.forEach(param => {
        const minField = `param_${param}_min`;
        const maxField = `param_${param}_max`;
        const stepField = `param_${param}_step`;
        const minVal = formData.get(minField);
        const maxVal = formData.get(maxField);
        const stepVal = formData.get(stepField);
        if (minVal && maxVal) {
            const range = {
                min: parseFloat(minVal),
                max: parseFloat(maxVal)
            };
            if (stepVal && parseFloat(stepVal) > 0) {
                range.step = parseFloat(stepVal);
            }
            paramRanges[param] = range;
        }
    });
    
    if (Object.keys(paramRanges).length > 0) {
        params.param_ranges = paramRanges;
    }
    
    const runBtn = document.getElementById('run-optimization-btn');
    runBtn.disabled = true;
    runBtn.innerHTML = '<i class="fas fa-spinner fa-spin"></i> Optimizing...';
    
    // Show stop button
    const stopBtn = document.getElementById('stop-optimization-btn');
    if (stopBtn) {
        stopBtn.style.display = 'inline-flex';
        stopBtn.disabled = false;
        stopBtn.innerHTML = '<i class="fas fa-stop"></i> Stop';
    }
    
    try {
        showOptimizationProgress();
        addOptimizationLog(`Starting optimization with ${params.n_trials} trials...`, 'info');
        addOptimizationLog(`Data source: ${params.data_source}, Symbol: ${params.symbol}`, 'info');
        addOptimizationLog(`Objective: ${params.objective}, Method: ${params.method}`, 'info');
        addOptimizationLog(`Parameters to optimize: ${params.parameters.join(', ')}`, 'info');
        
        const response = await api.runOptimization(params);
        appState.optimizationTask = response.task_id;
        
        addOptimizationLog(`Task started with ID: ${response.task_id}`, 'info');
        
        document.getElementById('opt-total-trials').textContent = params.n_trials;
        
        let lastTrialCount = 0;
        
        // Store interval so we can cancel it
        appState.optimizationPollInterval = setInterval(async () => {
            try {
                const status = await api.getOptimizationStatus(appState.optimizationTask);
                
                // Update progress with detailed info
                if (status.progress_data) {
                    updateOptimizationProgress(status.progress_data);
                    
                    // Log new trials
                    const currentTrial = status.progress_data.current_trial || 0;
                    if (currentTrial > lastTrialCount) {
                        for (let i = lastTrialCount + 1; i <= currentTrial; i++) {
                            const objective = status.progress_data.best_objective;
                            addOptimizationLog(`Trial ${i}/${params.n_trials} completed. Best: ${objective != null ? objective.toFixed(4) : '-'}`, 'trial');
                        }
                        lastTrialCount = currentTrial;
                    }
                } else {
                    updateOptimizationProgress(status.progress);
                }
                
                if (status.status === 'completed') {
                    clearInterval(appState.optimizationPollInterval);
                    appState.optimizationPollInterval = null;
                    hideOptimizationProgress('completed');
                    const results = await api.getOptimizationResults(appState.optimizationTask);
                    displayOptimizationResults(results);
                    showToast('Optimization completed!', 'success');
                    
                    runBtn.disabled = false;
                    runBtn.innerHTML = '<i class="fas fa-play"></i> Run';
                } else if (status.status === 'failed' || status.status === 'cancelled') {
                    clearInterval(appState.optimizationPollInterval);
                    appState.optimizationPollInterval = null;
                    hideOptimizationProgress(status.status === 'cancelled' ? 'stopped' : 'failed');
                    addOptimizationLog(`Error: ${status.error || 'Unknown error'}`, 'error');
                    showToast('Optimization failed', 'error');
                    
                    runBtn.disabled = false;
                    runBtn.innerHTML = '<i class="fas fa-play"></i> Run';
                }
            } catch (error) {
                // Continue polling, but log connection issues
                console.error('Polling error:', error);
            }
        }, 1000);
        
    } catch (error) {
        hideOptimizationProgress('failed');
        addOptimizationLog(`Failed to start: ${error.message}`, 'error');
        showToast('Failed to Run: ' + error.message, 'error');
        runBtn.disabled = false;
        runBtn.innerHTML = '<i class="fas fa-play"></i> Run';
    }
}

/**
 * Display optimization results
 */
function displayOptimizationResults(results) {
    const container = document.getElementById('optimization-results');
    
    container.innerHTML = `
        <div class="metrics-grid">
            <div class="metric-item">
                <div class="label">Best Objective</div>
                <div class="value positive">${results.best_objective.toFixed(4)}</div>
            </div>
            <div class="metric-item">
                <div class="label">Total Trials</div>
                <div class="value">${results.total_trials}</div>
            </div>
            <div class="metric-item">
                <div class="label">Sharpe Ratio</div>
                <div class="value">${results.best_metrics.sharpe_ratio.toFixed(2)}</div>
            </div>
            <div class="metric-item">
                <div class="label">PnL %</div>
                <div class="value ${results.best_metrics.total_pnl_pct >= 0 ? 'positive' : 'negative'}">
                    ${results.best_metrics.total_pnl_pct.toFixed(2)}%
                </div>
            </div>
        </div>
        
        <h4 class="mt-3">Best Parameters</h4>
        <table class="data-table">
            <thead>
                <tr>
                    <th>Parameter</th>
                    <th>Value</th>
                </tr>
            </thead>
            <tbody>
                ${Object.entries(results.best_parameters).map(([key, value]) => `
                    <tr>
                        <td>${formatParamName(key)}</td>
                        <td>${typeof value === 'number' ? value.toFixed(4) : value}</td>
                    </tr>
                `).join('')}
            </tbody>
        </table>
        
        <div class="chart-section mt-3">
            <h4>Optimization Progress</h4>
            <div id="optimization-chart" style="height: 250px;"></div>
        </div>
        
        <div class="form-actions mt-3">
            <button class="btn btn-outline" onclick="exportOptimizationResults()">
                <i class="fas fa-download"></i> Export Results
            </button>
            <button class="btn btn-primary" onclick="applyBestParams()">
                <i class="fas fa-check"></i> Apply Best Parameters
            </button>
        </div>
    `;
    
    // Initialize chart
    setTimeout(() => {
        initOptimizationChart(results.trials);
    }, 100);
}

/**
 * Handle settings form submission
 */
function handleSettingsSubmit(e) {
    e.preventDefault();
    
    const form = e.target;
    const formData = new FormData(form);
    
    appState.settings.apiHost = formData.get('api_host');
    appState.settings.apiTimeout = parseInt(formData.get('api_timeout'));
    appState.settings.decimalPlaces = parseInt(formData.get('decimal_places'));
    appState.settings.autoRefresh = formData.get('auto_refresh') === 'on';
    
    // Update API
    api.setBaseUrl(appState.settings.apiHost);
    api.setTimeout(appState.settings.apiTimeout * 1000);
    
    // Apply theme
    const theme = formData.get('theme');
    applyTheme(theme);
    
    // Save proxy settings
    saveProxyConfig();
    
    // Update WebSocket mode based on settings
    const wsMode = formData.get('ws_connection_mode');
    if (wsMode) {
        marketState.connectionMode = wsMode;
        const wsModeSelect = document.getElementById('ws-mode-select');
        if (wsModeSelect) wsModeSelect.value = wsMode;
    }
    
    // Save to localStorage
    saveSettings();
    
    showToast('Settings saved successfully!', 'success');
}

// ========================
// Live Strategy Parameters
// ========================

// Default live strategy parameters (exactly matching backtest configuration)
const defaultLiveStrategyParams = {
    // Volume Analyzer
    lookback_periods: 200,
    volume_surge_threshold: 2.0,
    imbalance_threshold: 0.3,
    institutional_threshold: 5.0,
    
    // Signal Generation - 4-Component Weights
    ob_weight: 0.25,
    volume_signal_weight: 0.25,
    volume_confirmation_weight: 0.25,
    velocity_weight: 0.25,
    base_threshold: 0.3,
    confidence_threshold: 0.2,
    min_volume_confirmation: 0.2,
    volume_veto_threshold: -0.7,
    
    // Dynamic Threshold
    use_dynamic_orderbook_threshold: true,
    use_dynamic_volume_threshold: true,
    target_volatility: 0.15,
    volatility_lookback: 50,
    min_vol_adjustment: 0.5,
    max_vol_adjustment: 2.0,
    
    // TP/SL Settings
    use_dynamic_tp_sl: true,
    use_dynamic_rr_ratio: true,
    target_rr_ratio: 1.5,
    trailing_stop_ratio: 0.5,
    min_edge_pct: 0.0005,
    static_stop_loss_pct: 0.002,
    static_take_profit_pct: 0.005,
    static_trailing_stop_pct: 0.0025,
    
    // Orderbook Dynamics
    ob_lookback_seconds: 300,
    ob_num_levels: 20,
    ob_min_observations: 10,
    ob_confidence_factor: 0.8,
    trending_rr_ratio: 1.5,
    normal_rr_ratio: 1.5,
    ranging_rr_ratio: 1.5,
    
    // Risk Management
    circuit_breaker_loss_pct: 0.08,
    circuit_breaker_duration: 300,
    max_position_size_pct: 0.15,
    max_total_exposure_pct: 0.60,
    max_daily_loss_pct: 0.05,
    max_drawdown_pct: 0.10,
    min_volatility: 0.05,
    max_volatility: 0.50,
    max_hold_periods: 100,
    
    // Fees
    maker_fee_rate: 0,
    taker_fee_rate: 0.001,
    max_spread_pct: 0.001,
    
    // Latency Simulation
    latency_enabled: true,
    execution_latency_ms: 100,
    latency_jitter_ms: 50,
    
    // Warmup
    min_1m_bars: 10,
    min_5m_bars: 3,
    min_trades_for_signal: 50,
    min_volume_multiplier: 0.3,
    
    // Expected Value
    ev_base_probability: 0.48,
    min_expected_value: 0.002,
    ev_strength_multiplier: 0.15,
    ev_confidence_multiplier: 0.10,
    ev_confirmation_multiplier: 0.05
};

// Current live strategy parameters (start with defaults)
let liveStrategyParams = { ...defaultLiveStrategyParams };

// Version for cache invalidation - increment when parameter structure changes
const LIVE_PARAMS_VERSION = 2;  // Updated for 4-component weights

/**
 * Initialize live strategy parameters panel
 */
function initLiveStrategyParams() {
    // Check if saved params are from a compatible version
    const savedVersion = localStorage.getItem('liveStrategyParamsVersion');
    const savedParams = localStorage.getItem('liveStrategyParams');
    
    if (savedParams && savedVersion === String(LIVE_PARAMS_VERSION)) {
        try {
            liveStrategyParams = { ...defaultLiveStrategyParams, ...JSON.parse(savedParams) };
            console.log('[LiveParams] Loaded saved params (version', LIVE_PARAMS_VERSION + ')');
        } catch (e) {
            console.warn('Failed to load saved live strategy params:', e);
            // Use defaults on error
            liveStrategyParams = { ...defaultLiveStrategyParams };
        }
    } else {
        // Clear old version params and use fresh defaults
        if (savedParams) {
            console.log('[LiveParams] Clearing outdated params (old version:', savedVersion, '�?new:', LIVE_PARAMS_VERSION + ')');
            localStorage.removeItem('liveStrategyParams');
        }
        liveStrategyParams = { ...defaultLiveStrategyParams };
        localStorage.setItem('liveStrategyParamsVersion', String(LIVE_PARAMS_VERSION));
    }
    
    // Populate form with current values
    populateLiveStrategyForm();
    
    // Setup collapsible panel
    const header = document.getElementById('strategy-params-header');
    if (header) {
        header.addEventListener('click', (e) => {
            // Don't toggle if clicking on buttons
            if (e.target.closest('button')) return;
            
            const content = document.getElementById('strategy-params-content');
            if (content) {
                content.classList.toggle('collapsed');
                header.classList.toggle('collapsed');
            }
        });
    }
    
    // Apply button
    const applyBtn = document.getElementById('apply-live-params-btn');
    if (applyBtn) {
        applyBtn.addEventListener('click', (e) => {
            e.stopPropagation();
            applyLiveStrategyParams();
        });
    }
    
    // Reset button
    const resetBtn = document.getElementById('reset-live-params-btn');
    if (resetBtn) {
        resetBtn.addEventListener('click', (e) => {
            e.stopPropagation();
            resetLiveStrategyParams();
        });
    }
}

/**
 * Populate the live strategy form with current parameter values
 */
function populateLiveStrategyForm() {
    // Volume Analyzer
    setInputValue('live-lookback-periods', liveStrategyParams.lookback_periods);
    setInputValue('live-volume-surge', liveStrategyParams.volume_surge_threshold);
    setInputValue('live-imbalance-threshold', liveStrategyParams.imbalance_threshold);
    setInputValue('live-institutional-threshold', liveStrategyParams.institutional_threshold);
    
    // Signal Generation - 4-Component Weights
    setInputValue('live-ob-weight', liveStrategyParams.ob_weight);
    setInputValue('live-volume-weight', liveStrategyParams.volume_signal_weight);
    setInputValue('live-confirmation-weight', liveStrategyParams.volume_confirmation_weight);
    setInputValue('live-velocity-weight', liveStrategyParams.velocity_weight);
    setInputValue('live-base-threshold', liveStrategyParams.base_threshold);
    setInputValue('live-confidence-threshold', liveStrategyParams.confidence_threshold);
    setInputValue('live-volume-confirmation-min', liveStrategyParams.min_volume_confirmation);
    setInputValue('live-volume-veto', liveStrategyParams.volume_veto_threshold);
    
    // Dynamic Threshold
    setCheckboxValue('live-dynamic-ob-threshold', liveStrategyParams.use_dynamic_orderbook_threshold);
    setCheckboxValue('live-dynamic-vol-threshold', liveStrategyParams.use_dynamic_volume_threshold);
    setInputValue('live-target-volatility', liveStrategyParams.target_volatility);
    setInputValue('live-volatility-lookback', liveStrategyParams.volatility_lookback);
    setInputValue('live-min-vol-adjustment', liveStrategyParams.min_vol_adjustment);
    setInputValue('live-max-vol-adjustment', liveStrategyParams.max_vol_adjustment);
    
    // TP/SL Settings
    setCheckboxValue('live-dynamic-tp-sl', liveStrategyParams.use_dynamic_tp_sl);
    setCheckboxValue('live-dynamic-rr', liveStrategyParams.use_dynamic_rr_ratio);
    setInputValue('live-target-rr-ratio', liveStrategyParams.target_rr_ratio);
    setInputValue('live-trailing-stop-ratio', liveStrategyParams.trailing_stop_ratio);
    setInputValue('live-min-edge-pct', liveStrategyParams.min_edge_pct);
    setInputValue('live-static-stop-loss', liveStrategyParams.static_stop_loss_pct);
    setInputValue('live-static-take-profit', liveStrategyParams.static_take_profit_pct);
    setInputValue('live-static-trailing-stop', liveStrategyParams.static_trailing_stop_pct);
    
    // Orderbook Dynamics
    setInputValue('live-ob-lookback-seconds', liveStrategyParams.ob_lookback_seconds);
    setInputValue('live-ob-num-levels', liveStrategyParams.ob_num_levels);
    setInputValue('live-ob-min-observations', liveStrategyParams.ob_min_observations);
    setInputValue('live-ob-confidence-factor', liveStrategyParams.ob_confidence_factor);
    setInputValue('live-trending-rr', liveStrategyParams.trending_rr_ratio);
    setInputValue('live-normal-rr', liveStrategyParams.normal_rr_ratio);
    setInputValue('live-ranging-rr', liveStrategyParams.ranging_rr_ratio);
    
    // Risk Management
    setInputValue('live-circuit-breaker-loss', liveStrategyParams.circuit_breaker_loss_pct);
    setInputValue('live-circuit-duration', liveStrategyParams.circuit_breaker_duration);
    setInputValue('live-max-position-size', liveStrategyParams.max_position_size_pct);
    setInputValue('live-max-exposure', liveStrategyParams.max_total_exposure_pct);
    setInputValue('live-max-daily-loss', liveStrategyParams.max_daily_loss_pct);
    setInputValue('live-max-drawdown', liveStrategyParams.max_drawdown_pct);
    setInputValue('live-min-volatility', liveStrategyParams.min_volatility);
    setInputValue('live-max-volatility', liveStrategyParams.max_volatility);
    setInputValue('live-max-hold-periods', liveStrategyParams.max_hold_periods);
    
    // Fees
    setInputValue('live-maker-fee', liveStrategyParams.maker_fee_rate);
    setInputValue('live-taker-fee', liveStrategyParams.taker_fee_rate);
    setInputValue('live-max-spread', liveStrategyParams.max_spread_pct);
    
    // Latency Simulation
    setCheckboxValue('live-latency-enabled', liveStrategyParams.latency_enabled);
    setInputValue('live-execution-latency', liveStrategyParams.execution_latency_ms);
    setInputValue('live-latency-jitter', liveStrategyParams.latency_jitter_ms);
    
    // Warmup
    setInputValue('live-min-1m-bars', liveStrategyParams.min_1m_bars);
    setInputValue('live-min-5m-bars', liveStrategyParams.min_5m_bars);
    setInputValue('live-min-trades-signal', liveStrategyParams.min_trades_for_signal);
    setInputValue('live-min-volume-mult', liveStrategyParams.min_volume_multiplier);
    
    // Expected Value
    setInputValue('live-ev-base-prob', liveStrategyParams.ev_base_probability);
    setInputValue('live-min-expected-value', liveStrategyParams.min_expected_value);
    setInputValue('live-ev-strength-mult', liveStrategyParams.ev_strength_multiplier);
    setInputValue('live-ev-confidence-mult', liveStrategyParams.ev_confidence_multiplier);
    setInputValue('live-ev-confirm-mult', liveStrategyParams.ev_confirmation_multiplier);
}

/**
 * Read values from the live strategy form
 */
function readLiveStrategyForm() {
    return {
        // Volume Analyzer
        lookback_periods: getInputValue('live-lookback-periods', 200),
        volume_surge_threshold: getInputValue('live-volume-surge', 2.0),
        imbalance_threshold: getInputValue('live-imbalance-threshold', 0.3),
        institutional_threshold: getInputValue('live-institutional-threshold', 5.0),
        
        // Signal Generation - 4-Component Weights
        ob_weight: getInputValue('live-ob-weight', 0.25),
        volume_signal_weight: getInputValue('live-volume-weight', 0.25),
        volume_confirmation_weight: getInputValue('live-confirmation-weight', 0.25),
        velocity_weight: getInputValue('live-velocity-weight', 0.25),
        base_threshold: getInputValue('live-base-threshold', 0.3),
        confidence_threshold: getInputValue('live-confidence-threshold', 0.2),
        min_volume_confirmation: getInputValue('live-volume-confirmation-min', 0.2),
        volume_veto_threshold: getInputValue('live-volume-veto', -0.7),
        
        // Dynamic Threshold
        use_dynamic_orderbook_threshold: getCheckboxValue('live-dynamic-ob-threshold', true),
        use_dynamic_volume_threshold: getCheckboxValue('live-dynamic-vol-threshold', true),
        target_volatility: getInputValue('live-target-volatility', 0.15),
        volatility_lookback: getInputValue('live-volatility-lookback', 50),
        min_vol_adjustment: getInputValue('live-min-vol-adjustment', 0.5),
        max_vol_adjustment: getInputValue('live-max-vol-adjustment', 2.0),
        
        // TP/SL Settings
        use_dynamic_tp_sl: getCheckboxValue('live-dynamic-tp-sl', true),
        use_dynamic_rr_ratio: getCheckboxValue('live-dynamic-rr', true),
        target_rr_ratio: getInputValue('live-target-rr-ratio', 1.5),
        trailing_stop_ratio: getInputValue('live-trailing-stop-ratio', 0.5),
        min_edge_pct: getInputValue('live-min-edge-pct', 0.0005),
        static_stop_loss_pct: getInputValue('live-static-stop-loss', 0.002),
        static_take_profit_pct: getInputValue('live-static-take-profit', 0.005),
        static_trailing_stop_pct: getInputValue('live-static-trailing-stop', 0.0025),
        
        // Orderbook Dynamics
        ob_lookback_seconds: getInputValue('live-ob-lookback-seconds', 300),
        ob_num_levels: getInputValue('live-ob-num-levels', 20),
        ob_min_observations: getInputValue('live-ob-min-observations', 10),
        ob_confidence_factor: getInputValue('live-ob-confidence-factor', 0.8),
        trending_rr_ratio: getInputValue('live-trending-rr', 1.5),
        normal_rr_ratio: getInputValue('live-normal-rr', 1.5),
        ranging_rr_ratio: getInputValue('live-ranging-rr', 1.5),
        
        // Risk Management
        circuit_breaker_loss_pct: getInputValue('live-circuit-breaker-loss', 0.08),
        circuit_breaker_duration: getInputValue('live-circuit-duration', 300),
        max_position_size_pct: getInputValue('live-max-position-size', 0.15),
        max_total_exposure_pct: getInputValue('live-max-exposure', 0.60),
        max_daily_loss_pct: getInputValue('live-max-daily-loss', 0.05),
        max_drawdown_pct: getInputValue('live-max-drawdown', 0.10),
        min_volatility: getInputValue('live-min-volatility', 0.05),
        max_volatility: getInputValue('live-max-volatility', 0.50),
        max_hold_periods: getInputValue('live-max-hold-periods', 100),
        
        // Fees
        maker_fee_rate: getInputValue('live-maker-fee', 0),
        taker_fee_rate: getInputValue('live-taker-fee', 0.001),
        max_spread_pct: getInputValue('live-max-spread', 0.001),
        
        // Latency Simulation
        latency_enabled: getCheckboxValue('live-latency-enabled', true),
        execution_latency_ms: getInputValue('live-execution-latency', 100),
        latency_jitter_ms: getInputValue('live-latency-jitter', 50),
        
        // Warmup
        min_1m_bars: getInputValue('live-min-1m-bars', 10),
        min_5m_bars: getInputValue('live-min-5m-bars', 3),
        min_trades_for_signal: getInputValue('live-min-trades-signal', 50),
        min_volume_multiplier: getInputValue('live-min-volume-mult', 0.3),
        
        // Expected Value
        ev_base_probability: getInputValue('live-ev-base-prob', 0.48),
        min_expected_value: getInputValue('live-min-expected-value', 0.002),
        ev_strength_multiplier: getInputValue('live-ev-strength-mult', 0.15),
        ev_confidence_multiplier: getInputValue('live-ev-confidence-mult', 0.10),
        ev_confirmation_multiplier: getInputValue('live-ev-confirm-mult', 0.05)
    };
}

/**
 * Apply live strategy parameters - send to backend and reset strategy state
 */
async function applyLiveStrategyParams() {
    // Read form values
    liveStrategyParams = readLiveStrategyForm();
    
    // Save to localStorage with version
    localStorage.setItem('liveStrategyParams', JSON.stringify(liveStrategyParams));
    localStorage.setItem('liveStrategyParamsVersion', String(LIVE_PARAMS_VERSION));
    
    // Send to backend to update strategy
    try {
        const response = await fetch(`${API_BASE}/api/live-signal/params`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                symbol: marketState.symbol,
                params: liveStrategyParams
            })
        });
        
        if (response.ok) {
            showToast('Strategy parameters applied!', 'success');
            
            // Reset signal chart to show fresh data with new params
            resetSignalChart();
            
            console.log('[LiveParams] Applied new parameters:', liveStrategyParams);
        } else {
            throw new Error('Failed to apply parameters');
        }
    } catch (error) {
        console.warn('[LiveParams] Backend update failed, using local params:', error.message);
        showToast('Parameters saved locally (backend update failed)', 'warning');
    }
}

/**
 * Reset live strategy parameters to defaults
 */
async function resetLiveStrategyParams() {
    liveStrategyParams = { ...defaultLiveStrategyParams };
    populateLiveStrategyForm();
    localStorage.removeItem('liveStrategyParams');
    
    // Also reset backend strategy to use defaults
    try {
        const response = await fetch(`${API_BASE}/api/live-signal/reset?symbol=${marketState.symbol}`, {
            method: 'POST'
        });
        
        if (response.ok) {
            showToast('Parameters reset to defaults', 'success');
            resetSignalChart();
            console.log('[LiveParams] Reset to defaults and cleared backend state');
        } else {
            showToast('Parameters reset locally', 'info');
        }
    } catch (error) {
        console.warn('[LiveParams] Backend reset failed:', error.message);
        showToast('Parameters reset locally', 'info');
    }
}

/**
 * Get current live strategy parameters (for API calls)
 */
function getLiveStrategyParams() {
    return { ...liveStrategyParams };
}

// Helper functions for form input
function setInputValue(id, value) {
    const el = document.getElementById(id);
    if (el) el.value = value;
}

function getInputValue(id, defaultValue) {
    const el = document.getElementById(id);
    return el ? parseFloat(el.value) || defaultValue : defaultValue;
}

function setCheckboxValue(id, value) {
    const el = document.getElementById(id);
    if (el) el.checked = value;
}

function getCheckboxValue(id, defaultValue) {
    const el = document.getElementById(id);
    return el ? el.checked : defaultValue;
}

// ========================
// UI Interactions
// ========================

function initUIInteractions() {
    // Modal close on overlay click
    document.querySelectorAll('.modal-overlay').forEach(overlay => {
        overlay.addEventListener('click', closeModal);
    });
    
    // Escape key to close modal
    document.addEventListener('keydown', (e) => {
        if (e.key === 'Escape') {
            closeModal();
        }
    });
}

function initSliderSync() {
    const sliderPairs = [
        ['ob-threshold-slider', 'ob-threshold'],
        ['vol-threshold-slider', 'vol-threshold'],
        ['position-size-slider', 'position-size'],
    ];
    
    sliderPairs.forEach(([sliderId, inputId]) => {
        const slider = document.getElementById(sliderId);
        const input = document.getElementById(inputId);
        
        if (slider && input) {
            slider.addEventListener('input', () => {
                input.value = slider.value;
            });
            
            input.addEventListener('change', () => {
                slider.value = input.value;
            });
        }
    });
}

function initCollapsibles() {
    document.querySelectorAll('.collapsible-header').forEach(header => {
        header.addEventListener('click', (e) => {
            // Skip if this is the strategy params header (has its own handler)
            if (header.id === 'strategy-params-header') return;
            
            const section = header.closest('.collapsible');
            if (section) {
                section.classList.toggle('collapsed');
            }
        });
    });
    
    // Run param categories collapsed (except first few)
    document.querySelectorAll('.param-category.collapsible').forEach((category, index) => {
        if (index > 2) {  // Keep first 3 open
            category.classList.add('collapsed');
        }
    });
    
    // Add listener to update selected params count
    updateSelectedParamsCount();
    document.querySelectorAll('input[name="optimize_params"]').forEach(checkbox => {
        checkbox.addEventListener('change', updateSelectedParamsCount);
    });
}

/**
 * Update the count of selected optimization parameters and display summary tags
 */
function updateSelectedParamsCount() {
    const checkboxes = document.querySelectorAll('input[name="optimize_params"]:checked');
    const count = checkboxes.length;
    const badge = document.getElementById('selected-params-count');
    const summary = document.getElementById('selected-params-summary');
    const tagsContainer = document.getElementById('selected-params-tags');
    
    if (badge) {
        badge.textContent = `${count} selected`;
        badge.className = count > 0 ? 'badge badge-success' : 'badge badge-info';
    }
    
    // Update summary section
    if (summary && tagsContainer) {
        if (count > 0) {
            summary.style.display = 'block';
            tagsContainer.innerHTML = '';
            
            checkboxes.forEach(checkbox => {
                const paramName = checkbox.value;
                const displayName = formatParamName(paramName);
                
                const tag = document.createElement('span');
                tag.className = 'selected-param-tag';
                tag.innerHTML = `${displayName} <i class="fas fa-times remove-param" data-param="${paramName}"></i>`;
                
                // Click handler to remove parameter
                tag.querySelector('.remove-param').addEventListener('click', () => {
                    checkbox.checked = false;
                    updateParamItemStyle(checkbox);
                    updateSelectedParamsCount();
                });
                
                tagsContainer.appendChild(tag);
            });
        } else {
            summary.style.display = 'none';
        }
    }
    
    // Update param-item styling
    document.querySelectorAll('input[name="optimize_params"]').forEach(checkbox => {
        updateParamItemStyle(checkbox);
    });
}

/**
 * Update param-item styling based on checkbox state
 */
function updateParamItemStyle(checkbox) {
    const paramItem = checkbox.closest('.param-item');
    if (paramItem) {
        if (checkbox.checked) {
            paramItem.classList.add('selected');
        } else {
            paramItem.classList.remove('selected');
        }
    }
}

/**
 * Format parameter name for display
 */
function formatParamName(paramName) {
    return paramName
        .split('_')
        .map(word => word.charAt(0).toUpperCase() + word.slice(1))
        .join(' ');
}

function initWeightSliders() {
    document.querySelectorAll('.weight-item input[type="range"]').forEach(slider => {
        const display = slider.nextElementSibling;
        
        slider.addEventListener('input', () => {
            display.textContent = slider.value;
        });
    });
}

function toggleThresholdMode() {
    const mode = document.querySelector('input[name="threshold_mode"]:checked').value;
    const staticSettings = document.querySelectorAll('.static-thresholds');
    const dynamicSettings = document.querySelectorAll('.dynamic-settings');
    
    staticSettings.forEach(el => {
        el.style.display = mode === 'static' ? 'block' : 'none';
    });
    
    dynamicSettings.forEach(el => {
        el.style.display = mode === 'dynamic' ? 'block' : 'none';
    });
}

/**
 * Toggle between config defaults mode (like backtest_all_detailed.py) and custom params
 */
function toggleConfigDefaultsMode() {
    const useConfigDefaults = document.getElementById('use-config-defaults').checked;
    const form = document.getElementById('backtest-form');
    
    // Get all form sections except config mode and data selection (symbol is always needed)
    const customSections = form.querySelectorAll('.form-section:not(.config-mode-section)');
    
    customSections.forEach((section, index) => {
        // Skip the first one (Data Selection) but hide elements inside marked as custom-params-only
        if (index === 0) {
            // Data selection section - only hide custom elements like initial capital
            section.querySelectorAll('.custom-params-only').forEach(el => {
                el.style.display = useConfigDefaults ? 'none' : 'block';
            });
        } else {
            // All other sections - hide entirely when using config defaults
            section.style.display = useConfigDefaults ? 'none' : 'block';
        }
    });
    
    // No need to update button text - it's always just "Run"
}

function toggleTrailingStop() {
    const enabled = document.getElementById('trailing-stop').checked;
    document.querySelectorAll('.trailing-settings').forEach(el => {
        el.style.display = enabled ? 'block' : 'none';
    });
}

function toggleWalkForward() {
    const enabled = document.getElementById('walk-forward-check').checked;
    document.querySelectorAll('.walk-forward-settings').forEach(el => {
        el.style.display = enabled ? 'block' : 'none';
    });
}

function toggleCompositeWeights() {
    const objective = document.getElementById('opt-objective').value;
    const weightsSection = document.getElementById('composite-weights');
    weightsSection.style.display = objective === 'composite' ? 'block' : 'none';
}

// ========================
// Data Loading
// ========================

async function loadDashboardData() {
    try {
        const data = await api.getDashboardMetrics();
        
        if (!data) {
            // Silently fail if no data (backend offline)
            return;
        }
        
        // Update summary cards (if they exist)
        const pnlEl = document.getElementById('total-pnl');
        if (pnlEl) {
            pnlEl.textContent = `$${data.total_pnl.toLocaleString(undefined, {minimumFractionDigits: 2})}`;
            pnlEl.className = `value ${data.total_pnl >= 0 ? 'positive' : 'negative'}`;
        }
        
        const winRateEl = document.getElementById('win-rate');
        if (winRateEl) winRateEl.textContent = `${data.win_rate}%`;
        
        const sharpeEl = document.getElementById('sharpe-ratio');
        if (sharpeEl) sharpeEl.textContent = data.sharpe_ratio.toFixed(2);
        
        const drawdownEl = document.getElementById('max-drawdown');
        if (drawdownEl) drawdownEl.textContent = `${data.max_drawdown}%`;
        
        // Update trades table
        const tbody = document.getElementById('trades-table-body');
        if (tbody && data.recent_trades) {
            tbody.innerHTML = data.recent_trades.map(trade => `
                <tr>
                    <td>${new Date(trade.time).toLocaleString()}</td>
                    <td>${trade.symbol}</td>
                    <td>${trade.side}</td>
                    <td>$${trade.entry}</td>
                    <td>$${trade.exit}</td>
                    <td class="${parseFloat(trade.pnl) >= 0 ? 'positive' : 'negative'}">
                        $${trade.pnl}
                    </td>
                    <td>${trade.duration}</td>
                </tr>
            `).join('');
        }
        
        // Initialize charts (if they exist on the page)
        initDashboardCharts(data);
        
    } catch (error) {
        // Silently handle errors (backend might be offline)
        // Don't log to console to avoid clutter
    }
}

async function loadResultsList() {
    const container = document.getElementById('results-list');
    
    if (!container) {
        console.warn('Results list container not found');
        return;
    }
    
    try {
        const results = await api.listBacktestResults();
        
        if (!results || results.length === 0) {
            container.innerHTML = `
                <div class="empty-state">
                    <i class="fas fa-folder-open"></i>
                    <h4>No Results Found</h4>
                    <p>Run a backtest to see results here</p>
                </div>
            `;
            return;
        }
        
        // Group results: aggregates first, then individual datasets under them
        const aggregates = results.filter(r => r.is_aggregate !== false);
        const individuals = results.filter(r => r.is_aggregate === false);
        
        // Build HTML with collapsible sections for multi-dataset results
        let html = '';
        
        aggregates.forEach(result => {
            // Parse timestamp properly
            let displayDate = 'Unknown';
            try {
                if (result.timestamp) {
                    const date = new Date(result.timestamp);
                    if (!isNaN(date.getTime())) {
                        displayDate = date.toLocaleDateString() + ' ' + date.toLocaleTimeString([], {hour: '2-digit', minute:'2-digit'});
                    }
                }
            } catch (e) {
                displayDate = result.id || 'Unknown';
            }
            
            const pnl = parseFloat(result.pnl) || 0;
            const trades = result.trades || 0;
            const winRate = result.win_rate || 0;
            const durationHours = result.duration_hours || 0;
            const durationStr = durationHours > 0 ? ` | ${durationHours.toFixed(1)}h` : '';
            const datasetCount = result.dataset_count || 1;
            const isMultiDataset = datasetCount > 1;
            
            // Icon based on source and type
            let icon = '';
            if (result.source === 'file') {
                if (isMultiDataset) {
                    icon = `<i class="fas fa-layer-group" title="Aggregate: ${datasetCount} datasets"></i>`;
                } else {
                    icon = '<i class="fas fa-file-csv" title="From saved file"></i>';
                }
            } else {
                icon = '<i class="fas fa-memory" title="From current session"></i>';
            }
            
            // Dataset count badge for multi-dataset results
            const datasetBadge = isMultiDataset ? `<span class="dataset-badge">${datasetCount} datasets</span>` : '';
            
            html += `
                <div class="result-item ${isMultiDataset ? 'aggregate' : ''}" data-id="${result.id}" data-source="${result.source || 'memory'}" onclick="selectResult('${result.id}', '${result.source || 'memory'}')">
                    <div class="result-info">
                        <h4>${icon} ${displayDate} ${datasetBadge}</h4>
                        <span>${trades} trades | Win rate: ${winRate.toFixed(2)}%${durationStr}</span>
                    </div>
                    <div class="result-pnl ${pnl >= 0 ? 'positive' : 'negative'}">
                        ${pnl >= 0 ? '+' : ''}${pnl.toFixed(2)}%
                    </div>
                    ${isMultiDataset ? `<button class="expand-btn" onclick="event.stopPropagation(); toggleDatasetList('${result.id}')"><i class="fas fa-chevron-down"></i></button>` : ''}
                </div>
            `;
            
            // Add collapsible list of individual datasets
            if (isMultiDataset) {
                const childDatasets = individuals.filter(r => r.parent_id === result.id);
                if (childDatasets.length > 0) {
                    html += `<div class="dataset-list" id="datasets-${result.id}" style="display: none;">`;
                    childDatasets.forEach(ds => {
                        const dsPnl = parseFloat(ds.pnl) || 0;
                        const dsTrades = ds.trades || 0;
                        const dsWinRate = ds.win_rate || 0;
                        const dsDuration = ds.duration_hours || 0;
                        // Use symbol from API or extract from dataset name
                        const dsSymbol = ds.symbol || (ds.dataset ? ds.dataset.replace(/_backtest_.*$/, '').toUpperCase() : '');
                        const dsTimeInfo = ds.dataset ? ds.dataset.match(/_(\d{8})_(\d{4})_/) : null;
                        const dsTimeStr = dsTimeInfo ? `${dsTimeInfo[1].slice(4,6)}/${dsTimeInfo[1].slice(6,8)} ${dsTimeInfo[2].slice(0,2)}:${dsTimeInfo[2].slice(2,4)}` : '';
                        
                        html += `
                            <div class="result-item child-dataset" data-id="${ds.id}" data-source="file" onclick="selectResult('${ds.id}', 'file')">
                                <div class="result-info">
                                    <h4><i class="fas fa-chart-line"></i> <span class="symbol-tag">${dsSymbol}</span> <small>${dsTimeStr}</small></h4>
                                    <span>${dsTrades} trades | Win: ${dsWinRate.toFixed(1)}% | ${dsDuration.toFixed(1)}h</span>
                                </div>
                                <div class="result-pnl ${dsPnl >= 0 ? 'positive' : 'negative'}">
                                    ${dsPnl >= 0 ? '+' : ''}${dsPnl.toFixed(2)}%
                                </div>
                            </div>
                        `;
                    });
                    html += `</div>`;
                }
            }
        });
        
        container.innerHTML = html;
        
    } catch (error) {
        console.error('Failed to load results:', error);
        container.innerHTML = `
            <div class="empty-state">
                <i class="fas fa-exclamation-triangle"></i>
                <h4>Error Loading Results</h4>
                <p>${error.message}</p>
            </div>
        `;
    }
}

/**
 * Toggle visibility of individual dataset list under an aggregate result
 */
function toggleDatasetList(resultId) {
    const listEl = document.getElementById(`datasets-${resultId}`);
    const btnEl = document.querySelector(`.result-item[data-id="${resultId}"] .expand-btn i`);
    
    if (listEl) {
        const isVisible = listEl.style.display !== 'none';
        listEl.style.display = isVisible ? 'none' : 'block';
        if (btnEl) {
            btnEl.className = isVisible ? 'fas fa-chevron-down' : 'fas fa-chevron-up';
        }
    }
}

async function selectResult(resultId, source = 'memory') {
    // Update active state
    document.querySelectorAll('.result-item').forEach(item => {
        item.classList.toggle('active', item.dataset.id === resultId);
    });
    
    const container = document.getElementById('result-content');
    
    try {
        if (source === 'file') {
            // Show loading state
            container.innerHTML = `
                <div class="loading-state" style="text-align: center; padding: 40px;">
                    <i class="fas fa-spinner fa-spin" style="font-size: 2rem; color: var(--primary);"></i>
                    <p style="margin-top: 10px; color: var(--text-muted);">Loading result data...</p>
                </div>
            `;
            
            // Fetch file-based result data - encode the resultId for URL (handles :: separator)
            const encodedResultId = encodeURIComponent(resultId);
            const response = await fetch(`${API_BASE}/api/results/view/${encodedResultId}`);
            const data = await response.json();
            
            if (!response.ok) {
                throw new Error(data.detail || 'Failed to load result');
            }
            
            // Check if this is an aggregate or individual dataset view
            const isAggregate = data.is_aggregate !== false;
            const datasetCount = data.summary?.dataset_count || 1;
            const datasetFilter = data.dataset_filter || null;
            
            // Build header with aggregate/individual indicator
            let headerInfo = '';
            if (isAggregate && datasetCount > 1) {
                headerInfo = `<div class="aggregate-header" style="background: var(--bg-tertiary); padding: 10px 15px; border-radius: var(--border-radius); margin-bottom: 15px;">
                    <i class="fas fa-layer-group" style="color: var(--primary);"></i>
                    <strong>Aggregate Results</strong> - ${datasetCount} datasets combined
                </div>`;
            } else if (datasetFilter) {
                headerInfo = `<div class="dataset-header" style="background: var(--bg-tertiary); padding: 10px 15px; border-radius: var(--border-radius); margin-bottom: 15px;">
                    <i class="fas fa-chart-line" style="color: var(--primary);"></i>
                    <strong>Dataset:</strong> ${datasetFilter}
                </div>`;
            }
            
            // Build the result display
            const summary = data.summary || {};
            const trades = data.trades || [];
            window._allTradesData = trades; // Store for sorting
            window._allTradesSortState = { column: null, direction: 'asc' }; // Sort state
            const analysis = data.analysis || {};
            const aggregateAnalysis = data.aggregate_analysis || null;
            const strategyParams = data.strategy_parameters || null;
            const filename = resultId.split('::')[0].replace('backtest_metrics_', 'backtest_trades_') + '.csv';
            
            // For aggregate views, show aggregate analysis; for single datasets, show trade analysis
            const analysisSection = isAggregate && aggregateAnalysis 
                ? buildAggregateAnalysisSection(aggregateAnalysis, summary)
                : buildAnalysisSection(analysis);
            
            // Build strategy parameters section
            const strategyParamsSection = buildStrategyParametersSection(strategyParams);
            
            container.innerHTML = `
                <div class="result-details">
                    ${headerInfo}
                    
                    <!-- Strategy Parameters (Collapsible) -->
                    ${strategyParamsSection}
                    
                    <!-- Summary Cards -->
                    <div class="metrics-grid" style="display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 15px; margin-bottom: 20px;">
                        <div class="metric-card">
                            <div class="metric-label">Total Trades</div>
                            <div class="metric-value">${summary.total_trades || 0}</div>
                        </div>
                        <div class="metric-card">
                            <div class="metric-label">Win Rate</div>
                            <div class="metric-value">${summary.win_rate || 0}%</div>
                        </div>
                        <div class="metric-card">
                            <div class="metric-label">Total PnL</div>
                            <div class="metric-value ${(summary.total_pnl_pct || 0) >= 0 ? 'positive' : 'negative'}">${(summary.total_pnl_pct || 0) >= 0 ? '+' : ''}${summary.total_pnl_pct || 0}%</div>
                        </div>
                        <div class="metric-card">
                            <div class="metric-label">Sharpe Ratio</div>
                            <div class="metric-value">${summary.sharpe_ratio || 0}</div>
                        </div>
                        <div class="metric-card">
                            <div class="metric-label">Sortino Ratio</div>
                            <div class="metric-value">${summary.sortino_ratio || 0}</div>
                        </div>
                        <div class="metric-card">
                            <div class="metric-label">Max Drawdown</div>
                            <div class="metric-value negative">-${summary.max_drawdown_pct || 0}%</div>
                        </div>
                        <div class="metric-card">
                            <div class="metric-label">Profit Factor</div>
                            <div class="metric-value">${summary.profit_factor || 0}</div>
                        </div>
                        <div class="metric-card">
                            <div class="metric-label">Avg Hold Time</div>
                            <div class="metric-value">${formatDuration(summary.avg_hold_duration || 0)}</div>
                        </div>
                        <div class="metric-card">
                            <div class="metric-label">Duration</div>
                            <div class="metric-value">${summary.duration_hours || 0}h</div>
                        </div>
                        <div class="metric-card">
                            <div class="metric-label">Baseline (B&H)</div>
                            <div class="metric-value ${(summary.baseline_pnl_pct || 0) >= 0 ? 'positive' : 'negative'}">${(summary.baseline_pnl_pct || 0) >= 0 ? '+' : ''}${summary.baseline_pnl_pct || 0}%</div>
                        </div>
                        <div class="metric-card">
                            <div class="metric-label">vs Baseline</div>
                            <div class="metric-value ${(summary.strategy_vs_baseline || 0) >= 0 ? 'positive' : 'negative'}">${(summary.strategy_vs_baseline || 0) >= 0 ? '+' : ''}${summary.strategy_vs_baseline || 0}%</div>
                        </div>
                        ${isAggregate ? `
                        <div class="metric-card">
                            <div class="metric-label">Profitable Sets</div>
                            <div class="metric-value">${summary.profitable_datasets || 0}/${summary.dataset_count || 0}</div>
                        </div>
                        ` : ''}
                    </div>
                    
                    <!-- Analysis Section -->
                    ${analysisSection}
                    
                    <!-- Equity Curve Chart -->
                    <div class="equity-curve-section">
                        <h4><i class="fas fa-chart-line"></i> Equity Curve</h4>
                        <div class="equity-curve-toolbar">
                            <div class="equity-curve-legend">
                                <span class="legend-item"><span class="legend-line strategy"></span> Strategy</span>
                                <span class="legend-item"><span class="legend-line baseline"></span> Baseline (B&H)</span>
                                <span class="legend-item"><span class="legend-line diff"></span> Difference</span>
                            </div>
                            <div class="equity-curve-controls">
                                <div id="equity-symbol-selector" class="equity-symbol-selector">
                                    <select id="equity-symbol-select" class="equity-symbol-select" onchange="switchEquityCurveSymbol(this.value)">
                                        <option value="_aggregate">Aggregate (All Symbols)</option>
                                    </select>
                                </div>
                                <button class="equity-btn" id="equity-markers-btn" onclick="toggleEquityCurveMarkers()" title="Show/Hide Trade Markers">
                                    <i class="fas fa-map-marker-alt"></i>
                                </button>
                                <button class="equity-btn" onclick="zoomEquityCurve('out')" title="Zoom Out">
                                    <i class="fas fa-search-minus"></i>
                                </button>
                                <button class="equity-btn" onclick="zoomEquityCurve('in')" title="Zoom In">
                                    <i class="fas fa-search-plus"></i>
                                </button>
                                <button class="equity-btn" onclick="zoomEquityCurve('reset')" title="Fit All">
                                    <i class="fas fa-expand"></i>
                                </button>
                                <button class="equity-btn" onclick="downloadEquityCurveImage()" title="Download Image">
                                    <i class="fas fa-image"></i>
                                </button>
                            </div>
                        </div>
                        <div class="equity-curve-container">
                            <div class="y-axis-label left">Diff ($)</div>
                            <div id="equity-curve-chart" style="height: 300px; flex: 1;"></div>
                            <div class="y-axis-label right">Equity ($)</div>
                        </div>
                    </div>
                    
                    <!-- Trades Table -->
                    <div class="trades-section">
                        <h4 style="margin-bottom: 10px;"><i class="fas fa-list"></i> All Trades (<span id="all-trades-count">${trades.length || data.total_trades_in_file || 0}</span>)</h4>
                        <div class="trades-table-container">
                            <div class="trades-table-header">
                                <table class="data-table" id="all-trades-table-header">
                                    <thead>
                                        <tr>
                                            <th class="sortable" data-sort="symbol" onclick="sortTradesTable('symbol')">Symbol <span class="sort-icon">⇅</span></th>
                                            <th class="sortable" data-sort="timestamp" onclick="sortTradesTable('timestamp')">Time <span class="sort-icon">⇅</span></th>
                                            <th class="sortable" data-sort="side" onclick="sortTradesTable('side')">Side <span class="sort-icon">⇅</span></th>
                                            <th class="sortable" data-sort="entry_price" onclick="sortTradesTable('entry_price')">Entry <span class="sort-icon">⇅</span></th>
                                            <th class="sortable" data-sort="exit_price" onclick="sortTradesTable('exit_price')">Exit <span class="sort-icon">⇅</span></th>
                                            <th class="sortable" data-sort="exit_reason" onclick="sortTradesTable('exit_reason')">Exit Reason <span class="sort-icon">⇅</span></th>
                                            <th class="sortable" data-sort="pnl_pct" onclick="sortTradesTable('pnl_pct')">PnL % <span class="sort-icon">⇅</span></th>
                                            <th class="sortable" data-sort="hold_duration_seconds" onclick="sortTradesTable('hold_duration_seconds')">Duration <span class="sort-icon">⇅</span></th>
                                        </tr>
                                    </thead>
                                </table>
                            </div>
                            <div class="trades-table-body" style="max-height: 370px; overflow-y: auto;">
                                <table class="data-table" id="all-trades-table">
                                    <tbody>
                                        ${trades.length > 0 ? trades.map(t => {
                                        const symbol = t.dataset ? t.dataset.replace(/^(\w+?USDT|\w+?FDUSD|\w+?BTC|\w+?ETH|\w+?BUSD).*$/i, '$1').toUpperCase() : '-';
                                        return `
                                        <tr>
                                            <td><span class="badge">${symbol}</span></td>
                                            <td>${t.timestamp ? new Date(t.timestamp).toLocaleString() : '-'}</td>
                                            <td><span class="badge ${t.side === 'long' ? 'badge-success' : 'badge-danger'}">${t.side || '-'}</span></td>
                                            <td>${t.entry_price ? parseFloat(t.entry_price).toFixed(2) : '-'}</td>
                                            <td>${t.exit_price ? parseFloat(t.exit_price).toFixed(2) : '-'}</td>
                                            <td><span class="badge">${t.exit_reason ? t.exit_reason.replace(/_/g, ' ').replace(/\b\w/g, c => c.toUpperCase()) : '-'}</span></td>
                                            <td class="${(t.pnl_pct || 0) >= 0 ? 'positive' : 'negative'}">${((t.pnl_pct || 0) * 100).toFixed(3)}%</td>
                                            <td>${formatDuration(t.hold_duration_seconds || 0)}</td>
                                        </tr>
                                    `}).join('') : `
                                        <tr id="trades-loading-row">
                                            <td colspan="8" style="text-align: center; padding: 40px; color: var(--text-secondary);">
                                                <i class="fas fa-spinner fa-spin" style="font-size: 1.5rem; margin-bottom: 10px;"></i>
                                                <div>Loading trades...</div>
                                            </td>
                                        </tr>
                                    `}
                                    </tbody>
                                </table>
                            </div>
                        </div>
                        
                        <!-- Download Buttons -->
                        <div class="result-actions" style="margin-top: 15px; display: flex; gap: 10px;">
                            <a href="${API_BASE}/api/results/download/${resultId}.csv" class="btn btn-sm btn-outline" download>
                                <i class="fas fa-download"></i> Metrics CSV
                            </a>
                            <a href="${API_BASE}/api/results/download/${filename}" class="btn btn-sm btn-outline" download>
                                <i class="fas fa-download"></i> Trades CSV
                            </a>
                        </div>
                    </div>
                </div>
            `;
            
            // Render equity curve chart if data is available
            if (data.equity_curve && data.equity_curve.length > 0) {
                renderEquityCurveChart(data.equity_curve, data.equity_curve_by_symbol || null);
            }
            
            // Initialize deep analysis charts if aggregate view
            if (isAggregate && aggregateAnalysis && aggregateAnalysis.deep_analysis) {
                setTimeout(() => {
                    initDeepAnalysisCharts();
                }, 100); // Small delay to ensure DOM is ready
            }
            
            // Lazy-load trades if they weren't included (pre-computed cache)
            if (trades.length === 0 && data.trades_endpoint) {
                fetchAndPopulateTrades(data.trades_endpoint);
            }
        } else {
            // For memory-based results, fetch and display full details
            const result = await api.getBacktestResults(resultId);
            displayBacktestResults(result);
            container.innerHTML = document.getElementById('backtest-results').innerHTML;
        }
    } catch (error) {
        container.innerHTML = `
            <div class="empty-state">
                <i class="fas fa-exclamation-triangle"></i>
                <h4>Error Loading Result</h4>
                <p>${error.message}</p>
            </div>
        `;
        showToast('Failed to load result: ' + error.message, 'error');
    }
}

// Helper function to format duration in seconds to human readable
function formatDuration(seconds) {
    if (!seconds || seconds < 0) return '-';
    if (seconds < 60) return `${Math.round(seconds)}s`;
    if (seconds < 3600) return `${Math.floor(seconds / 60)}m ${Math.round(seconds % 60)}s`;
    return `${Math.floor(seconds / 3600)}h ${Math.floor((seconds % 3600) / 60)}m`;
}

/**
 * Lazy-load trades from a separate endpoint and populate the trades table.
 * Called when the main view data comes from pre-computed cache (trades excluded for speed).
 */
async function fetchAndPopulateTrades(tradesEndpoint) {
    try {
        const response = await fetch(`${API_BASE}${tradesEndpoint}`);
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        const result = await response.json();
        const trades = result.trades || [];
        
        // Store for sorting
        window._allTradesData = trades;
        window._allTradesSortState = { column: null, direction: 'asc' };
        
        // Update the trade count in the header
        const countEl = document.getElementById('all-trades-count');
        if (countEl) countEl.textContent = trades.length.toLocaleString();
        
        // Populate the table body
        const table = document.getElementById('all-trades-table');
        if (!table) return;
        const tbody = table.querySelector('tbody');
        if (!tbody) return;
        
        tbody.innerHTML = trades.map(t => {
            const symbol = t.dataset ? t.dataset.replace(/^(\w+?USDT|\w+?FDUSD|\w+?BTC|\w+?ETH|\w+?BUSD).*$/i, '$1').toUpperCase() : '-';
            return `
                <tr>
                    <td><span class="badge">${symbol}</span></td>
                    <td>${t.timestamp ? new Date(t.timestamp).toLocaleString() : '-'}</td>
                    <td><span class="badge ${t.side === 'long' ? 'badge-success' : 'badge-danger'}">${t.side || '-'}</span></td>
                    <td>${t.entry_price ? parseFloat(t.entry_price).toFixed(2) : '-'}</td>
                    <td>${t.exit_price ? parseFloat(t.exit_price).toFixed(2) : '-'}</td>
                    <td><span class="badge">${t.exit_reason ? t.exit_reason.replace(/_/g, ' ').replace(/\b\w/g, c => c.toUpperCase()) : '-'}</span></td>
                    <td class="${(t.pnl_pct || 0) >= 0 ? 'positive' : 'negative'}">${((t.pnl_pct || 0) * 100).toFixed(3)}%</td>
                    <td>${formatDuration(t.hold_duration_seconds || 0)}</td>
                </tr>`;
        }).join('');
    } catch (err) {
        console.error('Failed to lazy-load trades:', err);
        const tbody = document.querySelector('#all-trades-table tbody');
        if (tbody) {
            tbody.innerHTML = `<tr><td colspan="8" style="text-align:center; padding:20px; color:var(--text-secondary);">
                <i class="fas fa-exclamation-triangle"></i> Failed to load trades
            </td></tr>`;
        }
    }
}

/**
 * Sort the All Trades table by a given column
 */
function sortTradesTable(column) {
    const trades = window._allTradesData;
    if (!trades || trades.length === 0) return;
    
    const state = window._allTradesSortState || { column: null, direction: 'asc' };
    
    // Toggle direction if same column, else default to asc (desc for pnl/price)
    if (state.column === column) {
        state.direction = state.direction === 'asc' ? 'desc' : 'asc';
    } else {
        state.column = column;
        state.direction = ['pnl_pct', 'entry_price', 'exit_price', 'hold_duration_seconds'].includes(column) ? 'desc' : 'asc';
    }
    window._allTradesSortState = state;
    
    // Sort the trades array
    const sorted = [...trades].sort((a, b) => {
        let valA, valB;
        
        if (column === 'symbol') {
            valA = (a.dataset || '').toLowerCase();
            valB = (b.dataset || '').toLowerCase();
        } else if (column === 'timestamp') {
            valA = a.timestamp ? new Date(a.timestamp).getTime() : 0;
            valB = b.timestamp ? new Date(b.timestamp).getTime() : 0;
        } else if (['entry_price', 'exit_price', 'pnl_pct', 'hold_duration_seconds'].includes(column)) {
            valA = parseFloat(a[column]) || 0;
            valB = parseFloat(b[column]) || 0;
        } else {
            valA = (a[column] || '').toString().toLowerCase();
            valB = (b[column] || '').toString().toLowerCase();
        }
        
        if (valA < valB) return state.direction === 'asc' ? -1 : 1;
        if (valA > valB) return state.direction === 'asc' ? 1 : -1;
        return 0;
    });
    
    // Update header sort indicators
    const headerTable = document.getElementById('all-trades-table-header');
    if (headerTable) {
        headerTable.querySelectorAll('th.sortable').forEach(th => {
            th.classList.remove('sort-asc', 'sort-desc');
            const icon = th.querySelector('.sort-icon');
            if (icon) icon.textContent = '\u21c5';
            
            if (th.dataset.sort === column) {
                th.classList.add(state.direction === 'asc' ? 'sort-asc' : 'sort-desc');
                if (icon) icon.textContent = state.direction === 'asc' ? '\u2191' : '\u2193';
            }
        });
    }
    
    // Re-render tbody
    const table = document.getElementById('all-trades-table');
    if (!table) return;
    
    const tbody = table.querySelector('tbody');
    if (!tbody) return;
    
    tbody.innerHTML = sorted.map(t => {
        const symbol = t.dataset ? t.dataset.replace(/^(\w+?USDT|\w+?FDUSD|\w+?BTC|\w+?ETH|\w+?BUSD).*$/i, '$1').toUpperCase() : '-';
        return `
            <tr>
                <td><span class="badge">${symbol}</span></td>
                <td>${t.timestamp ? new Date(t.timestamp).toLocaleString() : '-'}</td>
                <td><span class="badge ${t.side === 'long' ? 'badge-success' : 'badge-danger'}">${t.side || '-'}</span></td>
                <td>${t.entry_price ? parseFloat(t.entry_price).toFixed(2) : '-'}</td>
                <td>${t.exit_price ? parseFloat(t.exit_price).toFixed(2) : '-'}</td>
                <td><span class="badge">${t.exit_reason ? t.exit_reason.replace(/_/g, ' ').replace(/\b\w/g, c => c.toUpperCase()) : '-'}</span></td>
                <td class="${(t.pnl_pct || 0) >= 0 ? 'positive' : 'negative'}">${((t.pnl_pct || 0) * 100).toFixed(3)}%</td>
                <td>${formatDuration(t.hold_duration_seconds || 0)}</td>
            </tr>
        `;
    }).join('');
}

/**
 * Parse equity curve points into { strategy[], baseline[], diff[], markers[] }
 */
function parseEquityCurveData(equityCurve) {
    const strategyData = [];
    const baselineData = [];
    const diffData = [];
    const markers = [];
    
    equityCurve.forEach(point => {
        const time = toLocalChartTime(point.time);
        strategyData.push({ time, value: point.strategy });
        baselineData.push({ time, value: point.baseline });
        diffData.push({ time, value: point.diff });

        if (point.side) {
            markers.push({
                time: time,
                position: point.side === 'long' ? 'belowBar' : 'aboveBar',
                color: point.side === 'long' ? '#27ae60' : '#e74c3c',
                shape: point.side === 'long' ? 'arrowUp' : 'arrowDown',
                size: 1,
                text: point.pnl !== undefined ? `${point.pnl >= 0 ? '+' : ''}${point.pnl}%` : ''
            });
        }
    });
    
    return { strategy: strategyData, baseline: baselineData, diff: diffData, markers };
}

/**
 * Switch equity curve chart to show a specific symbol or aggregate.
 * Called when user selects from the dropdown.
 */
function switchEquityCurveSymbol(symbolKey) {
    const allData = window._equityCurveAllData;
    if (!allData) return;
    
    const data = symbolKey === '_aggregate' ? allData.aggregate : (allData.bySymbol[symbolKey] || allData.aggregate);
    
    // Update series data
    window.equityCurveStrategySeries.setData(data.strategy);
    window._equityCurveBaselineSeries.setData(data.baseline);
    window._equityCurveDiffSeries.setData(data.diff);
    
    // Update stored data for download/markers
    window.equityCurveData = {
        strategy: data.strategy,
        baseline: data.baseline,
        diff: data.diff,
        markers: data.markers,
        activeSymbol: symbolKey
    };
    
    // Update markers if visible
    if (window.equityCurveMarkersVisible) {
        window.equityCurveStrategySeries.setMarkers(data.markers);
    } else {
        window.equityCurveStrategySeries.setMarkers([]);
    }
    
    // Fit content
    window.equityCurveChart.timeScale().fitContent();
    
    // Sync dropdown
    const sel = document.getElementById('equity-symbol-select');
    if (sel) sel.value = symbolKey;
}

// Render equity curve chart using lightweight-charts
function renderEquityCurveChart(equityCurve, equityCurveBySymbol) {
    const container = document.getElementById('equity-curve-chart');
    if (!container || !equityCurve || equityCurve.length === 0) return;
    
    // Clear any existing chart
    container.innerHTML = '';
    
    // Parse aggregate data
    const aggregateData = parseEquityCurveData(equityCurve);
    
    // Parse per-symbol data
    const parsedBySymbol = {};
    const hasSymbols = equityCurveBySymbol && typeof equityCurveBySymbol === 'object' && Object.keys(equityCurveBySymbol).length > 1;
    if (hasSymbols) {
        for (const [sym, points] of Object.entries(equityCurveBySymbol)) {
            parsedBySymbol[sym] = parseEquityCurveData(points);
        }
    }
    
    // Store all data globally for switching
    window._equityCurveAllData = {
        aggregate: aggregateData,
        bySymbol: parsedBySymbol
    };
    
    // --- Populate symbol dropdown ---
    const symbolSelect = document.getElementById('equity-symbol-select');
    if (symbolSelect) {
        // Reset to just the aggregate option
        symbolSelect.innerHTML = '<option value="_aggregate">Aggregate (All Symbols)</option>';
        if (hasSymbols) {
            Object.keys(parsedBySymbol).sort().forEach(sym => {
                const opt = document.createElement('option');
                opt.value = sym;
                opt.textContent = sym;
                symbolSelect.appendChild(opt);
            });
            symbolSelect.parentElement.style.display = '';
        } else {
            symbolSelect.parentElement.style.display = 'none';
        }
    }
    
    // Create the chart
    const chart = LightweightCharts.createChart(container, {
        width: container.clientWidth,
        height: 300,
        layout: {
            background: { type: 'solid', color: 'transparent' },
            textColor: '#9ca3af',
        },
        grid: {
            vertLines: { color: 'rgba(255, 255, 255, 0.03)' },
            horzLines: { color: 'rgba(255, 255, 255, 0.03)' },
        },
        crosshair: {
            mode: LightweightCharts.CrosshairMode.Normal,
        },
        rightPriceScale: {
            borderColor: 'rgba(255, 255, 255, 0.1)',
        },
        timeScale: {
            borderColor: 'rgba(255, 255, 255, 0.1)',
            timeVisible: true,
            secondsVisible: false,
            fixLeftEdge: false,
            fixRightEdge: false,
            rightOffset: 5,
            barSpacing: 10,
            minBarSpacing: 5,
        },
        handleScroll: {
            mouseWheel: true,
            pressedMouseMove: true,
            horzTouchDrag: true,
            vertTouchDrag: false,
        },
        handleScale: {
            axisPressedMouseMove: true,
            mouseWheel: true,
            pinch: true,
        },
    });
    
    // Strategy line (green) - right scale
    const strategySeries = chart.addLineSeries({
        color: '#26a69a',
        lineWidth: 2,
        priceScaleId: 'right',
        lastValueVisible: false,
        priceLineVisible: false
    });
    
    // Baseline line (blue) - right scale
    const baselineSeries = chart.addLineSeries({
        color: '#2196f3',
        lineWidth: 2,
        priceScaleId: 'right',
        lastValueVisible: false,
        priceLineVisible: false
    });
    
    // Difference line (orange) - left scale
    const diffSeries = chart.addLineSeries({
        color: '#ff9800',
        lineWidth: 1,
        lineStyle: 2,
        priceScaleId: 'left',
        lastValueVisible: false,
        priceLineVisible: false
    });
    
    // Configure left price scale
    chart.priceScale('left').applyOptions({
        borderColor: '#444',
        visible: true
    });
    
    // Set initial aggregate data
    strategySeries.setData(aggregateData.strategy);
    baselineSeries.setData(aggregateData.baseline);
    diffSeries.setData(aggregateData.diff);
    
    // Markers hidden by default
    window.equityCurveMarkersVisible = false;
    
    // Reference lines
    strategySeries.createPriceLine({
        price: 10000,
        color: 'rgba(255, 255, 255, 0.3)',
        lineWidth: 1,
        lineStyle: 1,
        axisLabelVisible: false
    });
    diffSeries.createPriceLine({
        price: 0,
        color: 'rgba(255, 152, 0, 0.4)',
        lineWidth: 1,
        lineStyle: 1,
        axisLabelVisible: false
    });
    
    // Auto scale
    chart.priceScale('right').applyOptions({
        autoScale: true,
        scaleMargins: { top: 0.1, bottom: 0.1 }
    });
    chart.priceScale('left').applyOptions({
        autoScale: true,
        scaleMargins: { top: 0.1, bottom: 0.1 }
    });
    
    chart.timeScale().fitContent();
    
    // Store references globally
    window.equityCurveChart = chart;
    window.equityCurveStrategySeries = strategySeries;
    window._equityCurveBaselineSeries = baselineSeries;
    window._equityCurveDiffSeries = diffSeries;
    
    window.equityCurveData = {
        strategy: aggregateData.strategy,
        baseline: aggregateData.baseline,
        diff: aggregateData.diff,
        markers: aggregateData.markers,
        activeSymbol: '_aggregate'
    };
    
    // Handle resize
    const resizeObserver = new ResizeObserver(entries => {
        if (entries[0]) {
            chart.applyOptions({ width: entries[0].contentRect.width });
        }
    });
    resizeObserver.observe(container);
}

// Zoom equity curve chart in/out/reset
function zoomEquityCurve(direction) {
    if (!window.equityCurveChart) return;
    
    const timeScale = window.equityCurveChart.timeScale();
    const currentBarSpacing = timeScale.options().barSpacing;
    
    if (direction === 'in') {
        const newSpacing = Math.min(currentBarSpacing * 1.5, 50);
        timeScale.applyOptions({ barSpacing: newSpacing });
    } else if (direction === 'out') {
        const newSpacing = Math.max(currentBarSpacing / 1.5, 2);
        timeScale.applyOptions({ barSpacing: newSpacing });
    } else if (direction === 'reset') {
        timeScale.fitContent();
    }
}

// Toggle equity curve trade markers
function toggleEquityCurveMarkers() {
    if (!window.equityCurveChart || !window.equityCurveData || !window.equityCurveStrategySeries) {
        return;
    }
    
    window.equityCurveMarkersVisible = !window.equityCurveMarkersVisible;
    
    const btn = document.getElementById('equity-markers-btn');
    if (btn) {
        btn.classList.toggle('active', window.equityCurveMarkersVisible);
    }
    
    if (window.equityCurveMarkersVisible && window.equityCurveData.markers) {
        window.equityCurveStrategySeries.setMarkers(window.equityCurveData.markers);
    } else {
        window.equityCurveStrategySeries.setMarkers([]);
    }
}

// Download equity curve chart as image
function downloadEquityCurveImage() {
    if (!window.equityCurveChart || !window.equityCurveData) {
        showToast('Chart not available', 'warning');
        return;
    }
    
    showToast('Preparing chart capture...', 'info');
    
    try {
        const data = window.equityCurveData;
        const chartWidth = 1200;
        const chartHeight = 400;
        
        // Create an offscreen container for the full chart
        const offscreenContainer = document.createElement('div');
        offscreenContainer.style.cssText = `
            position: fixed;
            left: -99999px;
            top: 0;
            width: ${chartWidth}px;
            height: ${chartHeight}px;
            background: #1a1a2e;
            z-index: -1;
        `;
        document.body.appendChild(offscreenContainer);
        
        // Create a new chart in the offscreen container with solid background
        const offscreenChart = LightweightCharts.createChart(offscreenContainer, {
            width: chartWidth,
            height: chartHeight,
            layout: {
                background: { type: 'solid', color: '#1a1a2e' },
                textColor: '#d1d4dc',
            },
            grid: {
                vertLines: { color: 'rgba(42, 46, 57, 0.5)' },
                horzLines: { color: 'rgba(42, 46, 57, 0.5)' },
            },
            timeScale: {
                timeVisible: true,
                secondsVisible: false,
                borderColor: '#2a2e39',
            },
            rightPriceScale: {
                borderColor: '#2a2e39',
            },
        });
        
        // Add strategy series
        const strategySeries = offscreenChart.addLineSeries({
            color: '#26a69a',
            lineWidth: 2,
            priceScaleId: 'right',
            lastValueVisible: false,
            priceLineVisible: false
        });
        
        // Add baseline series
        const baselineSeries = offscreenChart.addLineSeries({
            color: '#2196f3',
            lineWidth: 2,
            priceScaleId: 'right',
            lastValueVisible: false,
            priceLineVisible: false
        });
        
        // Add difference series
        const diffSeries = offscreenChart.addLineSeries({
            color: '#ff9800',
            lineWidth: 1,
            lineStyle: 2,
            priceScaleId: 'left',
            lastValueVisible: false,
            priceLineVisible: false
        });
        
        // Set data
        strategySeries.setData(data.strategy);
        baselineSeries.setData(data.baseline);
        diffSeries.setData(data.diff);
        
        // Set markers only if they are currently visible
        if (window.equityCurveMarkersVisible && data.markers && data.markers.length > 0) {
            strategySeries.setMarkers(data.markers);
        }
        
        // Add reference lines
        strategySeries.createPriceLine({
            price: 10000,
            color: 'rgba(255, 255, 255, 0.3)',
            lineWidth: 1,
            lineStyle: 1,
            axisLabelVisible: false
        });
        
        diffSeries.createPriceLine({
            price: 0,
            color: 'rgba(255, 152, 0, 0.4)',
            lineWidth: 1,
            lineStyle: 1,
            axisLabelVisible: false
        });
        
        // Fit all content
        offscreenChart.timeScale().fitContent();
        
        // Wait for chart to render then capture
        setTimeout(() => {
            try {
                const canvas = offscreenChart.takeScreenshot();
                const link = document.createElement('a');
                const dateStr = new Date().toISOString().slice(0, 19).replace(/[:.]/g, '-');
                link.download = `equity_curve_${dateStr}.png`;
                link.href = canvas.toDataURL('image/png');
                link.click();
                
                // Cleanup
                offscreenChart.remove();
                document.body.removeChild(offscreenContainer);
                
                showToast('Chart image downloaded', 'success');
            } catch (innerErr) {
                console.error('Screenshot inner error:', innerErr);
                offscreenChart.remove();
                document.body.removeChild(offscreenContainer);
                showToast('Failed to capture chart', 'error');
            }
        }, 500);
    } catch (err) {
        console.error('Screenshot error:', err);
        showToast('Failed to capture chart image', 'error');
    }
}

// Build aggregate analysis section for multi-dataset results
function buildAggregateAnalysisSection(aggregateAnalysis, summary) {
    if (!aggregateAnalysis || Object.keys(aggregateAnalysis).length === 0) {
        return '<div class="analysis-section"><p class="text-muted">No aggregate analysis data available</p></div>';
    }
    
    // Get remembered tab or default to 'symbol'
    const savedTab = localStorage.getItem('aggregateAnalysisTab') || 'symbol';
    
    let html = '<div class="analysis-section">';
    html += '<h4 style="margin-bottom: 15px;"><i class="fas fa-layer-group"></i> Aggregate Analysis</h4>';
    
    // --- Tab Navigation ---
    html += `
        <div class="aggregate-tabs">
            <button class="aggregate-tab ${savedTab === 'symbol' ? 'active' : ''}" data-tab="symbol" onclick="switchAggregateTab('symbol')">
                <i class="fas fa-coins"></i> Symbol
            </button>
            <button class="aggregate-tab ${savedTab === 'time' ? 'active' : ''}" data-tab="time" onclick="switchAggregateTab('time')">
                <i class="fas fa-clock"></i> Temporal
            </button>
            <button class="aggregate-tab ${savedTab === 'conditions' ? 'active' : ''}" data-tab="conditions" onclick="switchAggregateTab('conditions')">
                <i class="fas fa-sliders-h"></i> Conditions
            </button>
            <button class="aggregate-tab ${savedTab === 'duration' ? 'active' : ''}" data-tab="duration" onclick="switchAggregateTab('duration')">
                <i class="fas fa-hourglass-half"></i> Duration
            </button>
        </div>
    `;
    
    // ========================================
    // TAB 1: SYMBOL ANALYSIS
    // ========================================
    html += `<div class="aggregate-tab-panel ${savedTab === 'symbol' ? 'active' : ''}" id="aggregate-tab-symbol">`;
    html += '<div class="analysis-grid">';
    
    // --- 1. Symbol Performance Breakdown ---
    if (aggregateAnalysis.by_symbol && aggregateAnalysis.by_symbol.length > 0) {
        const symbols = aggregateAnalysis.by_symbol;
        const maxPnl = Math.max(...symbols.map(s => Math.abs(s.pnl_pct)));
        
        html += `
            <div class="analysis-card" style="grid-column: span 2;">
                <h5><i class="fas fa-coins"></i> Performance by Symbol</h5>
                <div class="symbol-breakdown-chart">
                    ${symbols.map(s => {
                        const barWidth = maxPnl > 0 ? Math.abs(s.pnl_pct) / maxPnl * 100 : 0;
                        const isPositive = s.pnl_pct >= 0;
                        return `
                            <div class="symbol-bar-row">
                                <span class="symbol-name">${s.symbol}</span>
                                <div class="symbol-bar-container">
                                    <div class="symbol-bar ${isPositive ? 'positive' : 'negative'}" style="width: ${barWidth}%">
                                        <span class="symbol-bar-value">${isPositive ? '+' : ''}${s.pnl_pct}%</span>
                                    </div>
                                </div>
                                <span class="symbol-trades">${s.trades.toLocaleString()} trades</span>
                            </div>
                        `;
                    }).join('')}
                </div>
                <div class="symbol-table" style="margin-top: 15px;">
                    <table class="data-table compact">
                        <thead>
                            <tr>
                                <th>Symbol</th>
                                <th>Trades</th>
                                <th>Win Rate</th>
                                <th>PnL</th>
                                <th>Duration</th>
                                <th>Trades/h</th>
                            </tr>
                        </thead>
                        <tbody>
                            ${symbols.map(s => `
                                <tr>
                                    <td><strong>${s.symbol}</strong></td>
                                    <td>${s.trades.toLocaleString()}</td>
                                    <td>${s.win_rate}%</td>
                                    <td class="${s.pnl_pct >= 0 ? 'positive' : 'negative'}">${s.pnl_pct >= 0 ? '+' : ''}${s.pnl_pct}%</td>
                                    <td>${s.duration_hours}h</td>
                                    <td>${s.trades_per_hour}</td>
                                </tr>
                            `).join('')}
                        </tbody>
                    </table>
                </div>
            </div>
        `;
    }
    
    // --- 2. Best & Worst Symbol Summary ---
    if (aggregateAnalysis.best_symbol && aggregateAnalysis.worst_symbol) {
        const best = aggregateAnalysis.best_symbol;
        const worst = aggregateAnalysis.worst_symbol;
        
        html += `
            <div class="analysis-card">
                <h5><i class="fas fa-trophy"></i> Best & Worst Symbols</h5>
                <div class="best-worst-container">
                    <div class="best-performer">
                        <div class="performer-label"><i class="fas fa-arrow-up"></i> Best</div>
                        <div class="performer-symbol">${best.symbol}</div>
                        <div class="performer-pnl positive">+${best.pnl_pct}%</div>
                        <div class="performer-details">${best.trades.toLocaleString()} trades | ${best.win_rate}% win rate</div>
                    </div>
                    <div class="worst-performer">
                        <div class="performer-label"><i class="fas fa-arrow-down"></i> Worst</div>
                        <div class="performer-symbol">${worst.symbol}</div>
                        <div class="performer-pnl negative">${worst.pnl_pct}%</div>
                        <div class="performer-details">${worst.trades.toLocaleString()} trades | ${worst.win_rate}% win rate</div>
                    </div>
                </div>
            </div>
        `;
    }
    
    // --- 3. Long vs Short Summary ---
    if (aggregateAnalysis.long_short_summary) {
        const ls = aggregateAnalysis.long_short_summary;
        const totalTrades = ls.long_trades + ls.short_trades;
        const longPct = totalTrades > 0 ? (ls.long_trades / totalTrades * 100).toFixed(0) : 0;
        const shortPct = totalTrades > 0 ? (ls.short_trades / totalTrades * 100).toFixed(0) : 0;
        
        html += `
            <div class="analysis-card">
                <h5><i class="fas fa-arrows-alt-h"></i> Long vs Short</h5>
                <div class="side-chart">
                    <div class="side-bar-container">
                        <div class="side-bar long-bar" style="width: ${longPct}%">
                            <span class="bar-label">${ls.long_trades.toLocaleString()}</span>
                        </div>
                        <div class="side-bar short-bar" style="width: ${shortPct}%">
                            <span class="bar-label">${ls.short_trades.toLocaleString()}</span>
                        </div>
                    </div>
                    <div class="side-legend">
                        <span class="legend-item"><span class="legend-dot long"></span> Long ${longPct}%</span>
                        <span class="legend-item"><span class="legend-dot short"></span> Short ${shortPct}%</span>
                    </div>
                </div>
                <div class="comparison-table" style="margin-top: 12px;">
                    <div class="comparison-row header">
                        <span></span>
                        <span class="positive">Long</span>
                        <span class="negative">Short</span>
                    </div>
                    <div class="comparison-row">
                        <span>Total PnL</span>
                        <span class="${ls.long_pnl_pct >= 0 ? 'positive' : 'negative'}">${ls.long_pnl_pct >= 0 ? '+' : ''}${ls.long_pnl_pct}%</span>
                        <span class="${ls.short_pnl_pct >= 0 ? 'positive' : 'negative'}">${ls.short_pnl_pct >= 0 ? '+' : ''}${ls.short_pnl_pct}%</span>
                    </div>
                    <div class="comparison-row">
                        <span>Win Rate</span>
                        <span>${ls.long_win_rate}%</span>
                        <span>${ls.short_win_rate}%</span>
                    </div>
                </div>
            </div>
        `;
    }
    
    // --- 4. Top/Bottom Performers ---
    if (aggregateAnalysis.top_performers && aggregateAnalysis.bottom_performers) {
        html += `
            <div class="analysis-card">
                <h5><i class="fas fa-list-ol"></i> Top 5 Datasets</h5>
                <div class="performer-list">
                    ${aggregateAnalysis.top_performers.map((p, i) => {
                        const shortName = p.dataset.length > 35 ? p.dataset.substring(0, 35) + '...' : p.dataset;
                        return `
                            <div class="performer-item">
                                <span class="performer-rank">#${i+1}</span>
                                <span class="performer-name" title="${p.dataset}">${shortName}</span>
                                <span class="performer-pnl positive">+${p.pnl_pct}%</span>
                            </div>
                        `;
                    }).join('')}
                </div>
            </div>
            <div class="analysis-card">
                <h5><i class="fas fa-list-ol"></i> Bottom 5 Datasets</h5>
                <div class="performer-list">
                    ${aggregateAnalysis.bottom_performers.map((p, i) => {
                        const shortName = p.dataset.length > 35 ? p.dataset.substring(0, 35) + '...' : p.dataset;
                        return `
                            <div class="performer-item">
                                <span class="performer-rank">#${i+1}</span>
                                <span class="performer-name" title="${p.dataset}">${shortName}</span>
                                <span class="performer-pnl negative">${p.pnl_pct}%</span>
                            </div>
                        `;
                    }).join('')}
                </div>
            </div>
        `;
    }
    
    html += '</div></div>'; // Close analysis-grid and tab-symbol
    
    // ========================================
    // TAB 2: TEMPORAL ANALYSIS
    // ========================================
    html += `<div class="aggregate-tab-panel ${savedTab === 'time' ? 'active' : ''}" id="aggregate-tab-time">`;
    
    if (aggregateAnalysis.deep_analysis) {
        const deep = aggregateAnalysis.deep_analysis;
        
        // Store deep analysis data for chart initialization
        window._deepAnalysisData = deep;
        
        // --- Per-Symbol Selector ---
        const hasSymbolTime = deep.by_symbol_time && Object.keys(deep.by_symbol_time).length > 0;
        if (hasSymbolTime) {
            html += `<div class="temporal-symbol-bar">
                <select id="temporal-symbol-select" class="equity-symbol-select" onchange="switchTemporalSymbol(this.value)">
                    <option value="_all">All Symbols (Aggregate)</option>
                    ${Object.keys(deep.by_symbol_time).sort().map(s => `<option value="${s}">${s}</option>`).join('')}
                </select>
            </div>`;
        }
        
        html += '<div class="analysis-grid" id="temporal-analysis-content">';
        
        // --- Render aggregate temporal content ---
        html += renderTemporalContent(deep, deep, '_all');
        
    } else {
        html += '<div class="analysis-grid">';
        html += '<div class="analysis-card"><p class="text-muted">No temporal analysis data available</p></div>';
    }
    
    html += '</div></div>'; // Close analysis-grid and tab-time
    
    // ========================================
    // TAB 3: CONDITIONS ANALYSIS
    // ========================================
    html += `<div class="aggregate-tab-panel ${savedTab === 'conditions' ? 'active' : ''}" id="aggregate-tab-conditions">`;
    html += '<div class="analysis-grid conditions-grid">';
    
    if (aggregateAnalysis.deep_analysis) {
        const deep = aggregateAnalysis.deep_analysis;
        
        // --- Condition Insights ---
        if (deep.insights && deep.insights.length > 0) {
            const condInsights = deep.insights.filter(i => ['market_regime', 'signals'].includes(i.category));
            if (condInsights.length > 0) {
                html += `<div class="analysis-card" style="grid-column: span 2;">
                    <h5><i class="fas fa-exclamation-triangle"></i> Condition-Related Insights</h5>
                    <div class="insights-alerts">
                        ${condInsights.map(insight => {
                            const icon = insight.type === 'critical' ? 'fa-exclamation-triangle' : 'fa-exclamation-circle';
                            const alertClass = insight.type === 'critical' ? 'critical' : 'warning';
                            return `<div class="insight-alert ${alertClass}"><i class="fas ${icon}"></i><span>${insight.message}</span></div>`;
                        }).join('')}
                    </div>
                </div>`;
            }
        }
        
        // --- Per-Symbol Conditional Analysis (Tabbed) ---
        {
            const hasDirection = deep.by_symbol_direction && deep.by_symbol_direction.length > 0;
            const hasRegime = deep.by_symbol_regime && deep.by_symbol_regime.length > 0;
            const hasVolatility = deep.by_symbol_volatility && deep.by_symbol_volatility.length > 0;
            const hasSignal = deep.by_symbol_signal && deep.by_symbol_signal.length > 0;
            const hasConfidence = deep.by_symbol_confidence && deep.by_symbol_confidence.length > 0;
            const hasAny = hasDirection || hasRegime || hasVolatility || hasSignal || hasConfidence;
            
            if (hasAny) {
                const symbolSubTabs = [
                    { key: 'direction', label: 'Direction', icon: 'fa-arrows-alt-h', has: hasDirection },
                    { key: 'regime', label: 'Market Regime', icon: 'fa-chart-area', has: hasRegime },
                    { key: 'volatility', label: 'Volatility', icon: 'fa-wave-square', has: hasVolatility },
                    { key: 'signal', label: 'Signal Strength', icon: 'fa-signal', has: hasSignal },
                    { key: 'confidence', label: 'Confidence', icon: 'fa-check-circle', has: hasConfidence },
                ].filter(t => t.has);
                const firstKey = symbolSubTabs[0].key;
                
                html += `
                <div class="analysis-card" style="grid-column: span 2;">
                    <h5><i class="fas fa-coins"></i> Per-Symbol Conditional Analysis</h5>
                    <div class="symbol-sub-tabs">
                        ${symbolSubTabs.map((t, i) => `
                            <button class="symbol-sub-tab ${i === 0 ? 'active' : ''}" data-subtab="${t.key}" onclick="switchSymbolSubTab('${t.key}')">
                                <i class="fas ${t.icon}"></i> ${t.label}
                            </button>
                        `).join('')}
                    </div>`;
                
                // --- Direction Sub-Tab ---
                if (hasDirection) {
                    const symbols = deep.by_symbol_direction;
                    html += `
                    <div class="symbol-sub-panel ${firstKey === 'direction' ? 'active' : ''}" id="symbol-subtab-direction">
                        <div class="table-wrapper" style="max-height: 400px; overflow-y: auto;">
                            <table class="data-table compact">
                                <thead>
                                    <tr>
                                        <th>Symbol</th>
                                        <th>Direction</th>
                                        <th>Trades</th>
                                        <th>Win Rate</th>
                                        <th>Total PnL</th>
                                        <th>Avg PnL</th>
                                        <th>Profit Factor</th>
                                    </tr>
                                </thead>
                                <tbody>
                                    ${symbols.map(s => `
                                        <tr style="border-top: 2px solid rgba(255,255,255,0.1);">
                                            <td rowspan="2" style="vertical-align: middle;"><strong>${s.symbol}</strong></td>
                                            <td><span class="badge badge-success">Long</span></td>
                                            <td>${(s.long_trades || 0).toLocaleString()}</td>
                                            <td>${s.long_win_rate || 0}%</td>
                                            <td class="${(s.long_pnl || 0) >= 0 ? 'positive' : 'negative'}">${(s.long_pnl || 0) >= 0 ? '+' : ''}${s.long_pnl || 0}%</td>
                                            <td class="${(s.long_avg_pnl || 0) >= 0 ? 'positive' : 'negative'}">${(s.long_avg_pnl || 0) >= 0 ? '+' : ''}${s.long_avg_pnl || 0}%</td>
                                            <td>${s.long_profit_factor || 0}</td>
                                        </tr>
                                        <tr>
                                            <td><span class="badge badge-danger">Short</span></td>
                                            <td>${(s.short_trades || 0).toLocaleString()}</td>
                                            <td>${s.short_win_rate || 0}%</td>
                                            <td class="${(s.short_pnl || 0) >= 0 ? 'positive' : 'negative'}">${(s.short_pnl || 0) >= 0 ? '+' : ''}${s.short_pnl || 0}%</td>
                                            <td class="${(s.short_avg_pnl || 0) >= 0 ? 'positive' : 'negative'}">${(s.short_avg_pnl || 0) >= 0 ? '+' : ''}${s.short_avg_pnl || 0}%</td>
                                            <td>${s.short_profit_factor || 0}</td>
                                        </tr>
                                    `).join('')}
                                </tbody>
                            </table>
                        </div>
                    </div>`;
                }
                
                // --- Market Regime Sub-Tab ---
                if (hasRegime) {
                    html += `
                    <div class="symbol-sub-panel ${firstKey === 'regime' ? 'active' : ''}" id="symbol-subtab-regime">
                        <div class="table-wrapper" style="max-height: 400px; overflow-y: auto;">
                            <table class="data-table compact">
                                <thead>
                                    <tr>
                                        <th>Symbol</th>
                                        <th>Regime</th>
                                        <th>Trades</th>
                                        <th>Win Rate</th>
                                        <th>Total PnL</th>
                                        <th>Avg PnL</th>
                                    </tr>
                                </thead>
                                <tbody>
                                    ${deep.by_symbol_regime.map(s => {
                                        const regimes = s.regimes || {};
                                        const regimeKeys = Object.keys(regimes);
                                        if (regimeKeys.length === 0) return '';
                                        return regimeKeys.map((r, idx) => {
                                            const d = regimes[r];
                                            return `
                                                <tr ${idx === 0 ? 'style="border-top: 2px solid rgba(255,255,255,0.1);"' : ''}>
                                                    ${idx === 0 ? `<td rowspan="${regimeKeys.length}" style="vertical-align: middle;"><strong>${s.symbol}</strong></td>` : ''}
                                                    <td>${r}</td>
                                                    <td>${(d.trades || 0).toLocaleString()}</td>
                                                    <td>${d.win_rate || 0}%</td>
                                                    <td class="${(d.total_pnl || 0) >= 0 ? 'positive' : 'negative'}">${(d.total_pnl || 0) >= 0 ? '+' : ''}${d.total_pnl || 0}%</td>
                                                    <td class="${(d.avg_pnl || 0) >= 0 ? 'positive' : 'negative'}">${(d.avg_pnl || 0) >= 0 ? '+' : ''}${d.avg_pnl || 0}%</td>
                                                </tr>
                                            `;
                                        }).join('');
                                    }).join('')}
                                </tbody>
                            </table>
                        </div>
                    </div>`;
                }
                
                // --- Volatility Sub-Tab ---
                if (hasVolatility) {
                    html += `
                    <div class="symbol-sub-panel ${firstKey === 'volatility' ? 'active' : ''}" id="symbol-subtab-volatility">
                        <div class="table-wrapper" style="max-height: 400px; overflow-y: auto;">
                            <table class="data-table compact">
                                <thead>
                                    <tr>
                                        <th>Symbol</th>
                                        <th>Volatility</th>
                                        <th>Trades</th>
                                        <th>Win Rate</th>
                                        <th>Total PnL</th>
                                    </tr>
                                </thead>
                                <tbody>
                                    ${deep.by_symbol_volatility.map(s => `
                                        <tr style="border-top: 2px solid rgba(255,255,255,0.1);">
                                            <td rowspan="2" style="vertical-align: middle;"><strong>${s.symbol}</strong></td>
                                            <td>Low</td>
                                            <td>${(s.low_trades || 0).toLocaleString()}</td>
                                            <td>${s.low_win_rate || 0}%</td>
                                            <td class="${(s.low_pnl || 0) >= 0 ? 'positive' : 'negative'}">${(s.low_pnl || 0) >= 0 ? '+' : ''}${s.low_pnl || 0}%</td>
                                        </tr>
                                        <tr>
                                            <td>High</td>
                                            <td>${(s.high_trades || 0).toLocaleString()}</td>
                                            <td>${s.high_win_rate || 0}%</td>
                                            <td class="${(s.high_pnl || 0) >= 0 ? 'positive' : 'negative'}">${(s.high_pnl || 0) >= 0 ? '+' : ''}${s.high_pnl || 0}%</td>
                                        </tr>
                                    `).join('')}
                                </tbody>
                            </table>
                        </div>
                    </div>`;
                }
                
                // --- Signal Strength Sub-Tab ---
                if (hasSignal) {
                    html += `
                    <div class="symbol-sub-panel ${firstKey === 'signal' ? 'active' : ''}" id="symbol-subtab-signal">
                        <div class="table-wrapper" style="max-height: 400px; overflow-y: auto;">
                            <table class="data-table compact">
                                <thead>
                                    <tr>
                                        <th>Symbol</th>
                                        <th>Signal</th>
                                        <th>Trades</th>
                                        <th>Win Rate</th>
                                        <th>Total PnL</th>
                                        <th>Correlation</th>
                                    </tr>
                                </thead>
                                <tbody>
                                    ${deep.by_symbol_signal.map(s => `
                                        <tr style="border-top: 2px solid rgba(255,255,255,0.1);">
                                            <td rowspan="2" style="vertical-align: middle;"><strong>${s.symbol}</strong></td>
                                            <td>Low</td>
                                            <td>${(s.low_trades || 0).toLocaleString()}</td>
                                            <td>${s.low_win_rate || 0}%</td>
                                            <td class="${(s.low_pnl || 0) >= 0 ? 'positive' : 'negative'}">${(s.low_pnl || 0) >= 0 ? '+' : ''}${s.low_pnl || 0}%</td>
                                            <td rowspan="2" style="vertical-align: middle;" class="${(s.correlation || 0) < 0 ? 'negative' : 'positive'}">${s.correlation || 0}${(s.correlation || 0) < 0 ? ' ⚠️' : ''}</td>
                                        </tr>
                                        <tr>
                                            <td>High</td>
                                            <td>${(s.high_trades || 0).toLocaleString()}</td>
                                            <td>${s.high_win_rate || 0}%</td>
                                            <td class="${(s.high_pnl || 0) >= 0 ? 'positive' : 'negative'}">${(s.high_pnl || 0) >= 0 ? '+' : ''}${s.high_pnl || 0}%</td>
                                        </tr>
                                    `).join('')}
                                </tbody>
                            </table>
                        </div>
                    </div>`;
                }
                
                // --- Confidence Sub-Tab ---
                if (hasConfidence) {
                    html += `
                    <div class="symbol-sub-panel ${firstKey === 'confidence' ? 'active' : ''}" id="symbol-subtab-confidence">
                        <div class="table-wrapper" style="max-height: 400px; overflow-y: auto;">
                            <table class="data-table compact">
                                <thead>
                                    <tr>
                                        <th>Symbol</th>
                                        <th>Confidence</th>
                                        <th>Trades</th>
                                        <th>Win Rate</th>
                                        <th>Total PnL</th>
                                        <th>Correlation</th>
                                    </tr>
                                </thead>
                                <tbody>
                                    ${deep.by_symbol_confidence.map(s => `
                                        <tr style="border-top: 2px solid rgba(255,255,255,0.1);">
                                            <td rowspan="2" style="vertical-align: middle;"><strong>${s.symbol}</strong></td>
                                            <td>Low</td>
                                            <td>${(s.low_trades || 0).toLocaleString()}</td>
                                            <td>${s.low_win_rate || 0}%</td>
                                            <td class="${(s.low_pnl || 0) >= 0 ? 'positive' : 'negative'}">${(s.low_pnl || 0) >= 0 ? '+' : ''}${s.low_pnl || 0}%</td>
                                            <td rowspan="2" style="vertical-align: middle;" class="${(s.correlation || 0) < 0 ? 'negative' : 'positive'}">${s.correlation || 0}${(s.correlation || 0) < 0 ? ' ⚠️' : ''}</td>
                                        </tr>
                                        <tr>
                                            <td>High</td>
                                            <td>${(s.high_trades || 0).toLocaleString()}</td>
                                            <td>${s.high_win_rate || 0}%</td>
                                            <td class="${(s.high_pnl || 0) >= 0 ? 'positive' : 'negative'}">${(s.high_pnl || 0) >= 0 ? '+' : ''}${s.high_pnl || 0}%</td>
                                        </tr>
                                    `).join('')}
                                </tbody>
                            </table>
                        </div>
                    </div>`;
                }
                
                html += `</div>`; // Close analysis-card
            }
        }
        
        // --- Long vs Short Direction Comparison ---
        if (deep.by_direction) {
            const dir = deep.by_direction;
            const longData = dir.long || {};
            const shortData = dir.short || {};
            const totalTrades = (longData.trades || 0) + (shortData.trades || 0);
            const longPct = totalTrades > 0 ? ((longData.trades || 0) / totalTrades * 100).toFixed(0) : 0;
            const shortPct = totalTrades > 0 ? ((shortData.trades || 0) / totalTrades * 100).toFixed(0) : 0;
            
            html += `
                <div class="analysis-card" style="grid-column: span 2;">
                    <h5><i class="fas fa-arrows-alt-h"></i> Long vs Short Trading Comparison</h5>
                    <div class="side-chart" style="margin-bottom: 15px;">
                        <div class="side-bar-container">
                            <div class="side-bar long-bar" style="width: ${longPct}%">
                                <span class="bar-label">${(longData.trades || 0).toLocaleString()} Long</span>
                            </div>
                            <div class="side-bar short-bar" style="width: ${shortPct}%">
                                <span class="bar-label">${(shortData.trades || 0).toLocaleString()} Short</span>
                            </div>
                        </div>
                    </div>
                    <table class="data-table compact">
                        <thead>
                            <tr>
                                <th>Metric</th>
                                <th style="color: #27ae60;">Long</th>
                                <th style="color: #e74c3c;">Short</th>
                                <th>Difference</th>
                            </tr>
                        </thead>
                        <tbody>
                            <tr>
                                <td>Trades</td>
                                <td>${(longData.trades || 0).toLocaleString()} (${longPct}%)</td>
                                <td>${(shortData.trades || 0).toLocaleString()} (${shortPct}%)</td>
                                <td>${((longData.trades || 0) - (shortData.trades || 0)).toLocaleString()}</td>
                            </tr>
                            <tr>
                                <td>Win Rate</td>
                                <td>${longData.win_rate || 0}%</td>
                                <td>${shortData.win_rate || 0}%</td>
                                <td class="${(longData.win_rate || 0) - (shortData.win_rate || 0) >= 0 ? 'positive' : 'negative'}">${((longData.win_rate || 0) - (shortData.win_rate || 0)).toFixed(1)}%</td>
                            </tr>
                            <tr>
                                <td>Total PnL</td>
                                <td class="${(longData.total_pnl || 0) >= 0 ? 'positive' : 'negative'}">${(longData.total_pnl || 0) >= 0 ? '+' : ''}${longData.total_pnl || 0}%</td>
                                <td class="${(shortData.total_pnl || 0) >= 0 ? 'positive' : 'negative'}">${(shortData.total_pnl || 0) >= 0 ? '+' : ''}${shortData.total_pnl || 0}%</td>
                                <td class="${(longData.total_pnl || 0) - (shortData.total_pnl || 0) >= 0 ? 'positive' : 'negative'}">${((longData.total_pnl || 0) - (shortData.total_pnl || 0)).toFixed(2)}%</td>
                            </tr>
                            <tr>
                                <td>Avg PnL</td>
                                <td class="${(longData.avg_pnl || 0) >= 0 ? 'positive' : 'negative'}">${(longData.avg_pnl || 0) >= 0 ? '+' : ''}${longData.avg_pnl || 0}%</td>
                                <td class="${(shortData.avg_pnl || 0) >= 0 ? 'positive' : 'negative'}">${(shortData.avg_pnl || 0) >= 0 ? '+' : ''}${shortData.avg_pnl || 0}%</td>
                                <td class="${(longData.avg_pnl || 0) - (shortData.avg_pnl || 0) >= 0 ? 'positive' : 'negative'}">${((longData.avg_pnl || 0) - (shortData.avg_pnl || 0)).toFixed(3)}%</td>
                            </tr>
                            <tr>
                                <td>Avg Win</td>
                                <td class="positive">${longData.avg_win || 0}%</td>
                                <td class="positive">${shortData.avg_win || 0}%</td>
                                <td>${((longData.avg_win || 0) - (shortData.avg_win || 0)).toFixed(3)}%</td>
                            </tr>
                            <tr>
                                <td>Avg Loss</td>
                                <td class="negative">${longData.avg_loss || 0}%</td>
                                <td class="negative">${shortData.avg_loss || 0}%</td>
                                <td>${((longData.avg_loss || 0) - (shortData.avg_loss || 0)).toFixed(3)}%</td>
                            </tr>
                            <tr>
                                <td>Profit Factor</td>
                                <td>${longData.profit_factor || 0}</td>
                                <td>${shortData.profit_factor || 0}</td>
                                <td>${((longData.profit_factor || 0) - (shortData.profit_factor || 0)).toFixed(2)}</td>
                            </tr>
                        </tbody>
                    </table>
                </div>
            `;
        }
        
        // --- Market Regime Performance Chart ---
        if (deep.by_market_regime && deep.by_market_regime.length > 0) {
            html += `
                <div class="analysis-card">
                    <h5><i class="fas fa-chart-area"></i> Performance by Market Regime</h5>
                    <div class="chart-container" style="height: 200px;">
                        <canvas id="marketRegimeChart"></canvas>
                    </div>
                    <div class="regime-legend" style="margin-top: 10px; font-size: 0.8rem;">
                        ${deep.by_market_regime.map(r => `
                            <span class="${r.total_pnl >= 0 ? 'positive' : 'negative'}" style="margin-right: 15px;">
                                ${r.regime}: ${r.total_pnl >= 0 ? '+' : ''}${r.total_pnl}% (${r.trades.toLocaleString()} trades)
                            </span>
                        `).join('')}
                    </div>
                </div>
            `;
        }
        
        // --- Volatility Comparison Chart ---
        if (deep.by_volatility) {
            const vol = deep.by_volatility;
            html += `
                <div class="analysis-card">
                    <h5><i class="fas fa-wave-square"></i> Volatility Analysis</h5>
                    <div class="chart-container" style="height: 180px;">
                        <canvas id="volatilityChart"></canvas>
                    </div>
                    <div class="volatility-legend" style="margin-top: 10px; display: flex; justify-content: space-around; font-size: 0.85rem;">
                        <span class="${vol.low && vol.low.total_pnl >= 0 ? 'positive' : 'negative'}">
                            Low Vol: ${vol.low ? (vol.low.total_pnl >= 0 ? '+' : '') + vol.low.total_pnl + '%' : 'N/A'} (${vol.low ? vol.low.trades.toLocaleString() : 0} trades)
                        </span>
                        <span class="${vol.high && vol.high.total_pnl >= 0 ? 'positive' : 'negative'}">
                            High Vol: ${vol.high ? (vol.high.total_pnl >= 0 ? '+' : '') + vol.high.total_pnl + '%' : 'N/A'} (${vol.high ? vol.high.trades.toLocaleString() : 0} trades)
                        </span>
                    </div>
                </div>
            `;
        }
        
        // --- Signal Strength Chart ---
        if (deep.by_signal_strength && deep.by_signal_strength.length > 0) {
            html += `
                <div class="analysis-card">
                    <h5><i class="fas fa-signal"></i> Signal Strength Analysis</h5>
                    <div class="chart-container" style="height: 180px;">
                        <canvas id="signalStrengthChart"></canvas>
                    </div>
                    ${deep.signal_pnl_correlation !== undefined ? `
                        <div class="correlation-badge ${deep.signal_pnl_correlation < 0 ? 'negative' : 'positive'}" style="margin-top: 10px;">
                            Correlation with PnL: ${deep.signal_pnl_correlation.toFixed(4)}
                            ${deep.signal_pnl_correlation < 0 ? ' ⚠️ INVERSE' : ''}
                        </div>
                    ` : ''}
                </div>
            `;
        }
        
        // --- Confidence Chart ---
        if (deep.by_confidence && deep.by_confidence.length > 0) {
            html += `
                <div class="analysis-card">
                    <h5><i class="fas fa-check-circle"></i> Confidence Analysis</h5>
                    <div class="chart-container" style="height: 180px;">
                        <canvas id="confidenceChart"></canvas>
                    </div>
                    ${deep.confidence_pnl_correlation !== undefined ? `
                        <div class="correlation-badge ${deep.confidence_pnl_correlation < 0 ? 'negative' : 'positive'}" style="margin-top: 10px;">
                            Correlation with PnL: ${deep.confidence_pnl_correlation.toFixed(4)}
                            ${deep.confidence_pnl_correlation < 0 ? ' ⚠️ INVERSE' : ''}
                        </div>
                    ` : ''}
                </div>
            `;
        }
    } else {
        html += '<div class="analysis-card"><p class="text-muted">No conditions analysis data available</p></div>';
    }
    
    html += '</div></div>'; // Close analysis-grid and tab-conditions
    
    // ========================================
    // TAB 4: DURATION ANALYSIS
    // ========================================
    html += `<div class="aggregate-tab-panel ${savedTab === 'duration' ? 'active' : ''}" id="aggregate-tab-duration">`;
    html += '<div class="analysis-grid">';
    
    // --- Dataset Duration (from metrics) ---
    if (aggregateAnalysis.by_duration) {
        const dur = aggregateAnalysis.by_duration;
        html += `
            <div class="analysis-card">
                <h5><i class="fas fa-database"></i> Performance by Dataset Duration</h5>
                <div class="duration-breakdown">
                    ${['short', 'medium', 'long'].map(key => {
                        const d = dur[key];
                        if (!d) return '';
                        return `
                            <div class="duration-item">
                                <div class="duration-label">${d.label}</div>
                                <div class="duration-count">${d.count} datasets</div>
                                <div class="duration-pnl ${d.pnl_pct >= 0 ? 'positive' : 'negative'}">${d.pnl_pct >= 0 ? '+' : ''}${d.pnl_pct}%</div>
                                <div class="duration-avg">Avg: ${d.avg_pnl_pct >= 0 ? '+' : ''}${d.avg_pnl_pct}%</div>
                            </div>
                        `;
                    }).join('')}
                </div>
            </div>
        `;
    }
    
    if (aggregateAnalysis.deep_analysis) {
        const deep = aggregateAnalysis.deep_analysis;
        
        // --- Duration Insights ---
        if (deep.insights && deep.insights.length > 0) {
            const durInsights = deep.insights.filter(i => i.category === 'duration');
            if (durInsights.length > 0) {
                html += `<div class="analysis-card" style="grid-column: span 2;">
                    <h5><i class="fas fa-exclamation-triangle"></i> Duration-Related Insights</h5>
                    <div class="insights-alerts">
                        ${durInsights.map(insight => {
                            const icon = insight.type === 'critical' ? 'fa-exclamation-triangle' : 'fa-exclamation-circle';
                            const alertClass = insight.type === 'critical' ? 'critical' : 'warning';
                            return `<div class="insight-alert ${alertClass}"><i class="fas ${icon}"></i><span>${insight.message}</span></div>`;
                        }).join('')}
                    </div>
                </div>`;
            }
        }
        
        // --- Hold Duration Chart ---
        if (deep.by_hold_duration && deep.by_hold_duration.length > 0) {
            html += `
                <div class="analysis-card" style="grid-column: span 2;">
                    <h5><i class="fas fa-hourglass-half"></i> Performance by Trade Hold Duration</h5>
                    <div class="chart-container" style="height: 250px;">
                        <canvas id="holdDurationChart"></canvas>
                    </div>
                    ${deep.duration_pnl_correlation !== undefined ? `
                        <div class="correlation-badge ${deep.duration_pnl_correlation > 0 ? 'positive' : 'negative'}" style="margin-top: 10px;">
                            Correlation with PnL: ${deep.duration_pnl_correlation.toFixed(4)}
                            ${deep.duration_pnl_correlation > 0 ? ' (Longer = Better)' : ' (Shorter = Better)'}
                        </div>
                    ` : ''}
                </div>
            `;
        }
    }
    
    html += '</div></div>'; // Close analysis-grid and tab-duration
    
    html += '</div>'; // Close analysis-section
    return html;
}

/**
 * Switch between aggregate analysis tabs
 */
function switchAggregateTab(tabName) {
    // Save tab state
    localStorage.setItem('aggregateAnalysisTab', tabName);
    
    // Update tab buttons
    document.querySelectorAll('.aggregate-tab').forEach(btn => {
        btn.classList.toggle('active', btn.dataset.tab === tabName);
    });
    
    // Update tab panels
    document.querySelectorAll('.aggregate-tab-panel').forEach(panel => {
        panel.classList.toggle('active', panel.id === `aggregate-tab-${tabName}`);
    });
    
    // Initialize charts for the active tab (if needed)
    if (tabName !== 'symbol') {
        setTimeout(() => {
            initDeepAnalysisCharts();
        }, 50);
    }
}

/**
 * Switch between per-symbol analysis sub-tabs (direction, regime, volatility, signal, confidence)
 */
function switchSymbolSubTab(tabKey) {
    // Update sub-tab buttons
    document.querySelectorAll('.symbol-sub-tab').forEach(btn => {
        btn.classList.toggle('active', btn.dataset.subtab === tabKey);
    });
    // Update sub-tab panels
    document.querySelectorAll('.symbol-sub-panel').forEach(panel => {
        panel.classList.toggle('active', panel.id === `symbol-subtab-${tabKey}`);
    });
}

/**
 * Render temporal analysis content (hour chart, day chart, heatmap) for a given data source.
 * Used for both aggregate and per-symbol views.
 */
function renderTemporalContent(data, deepRoot, symbolKey) {
    let html = '';
    const isAll = symbolKey === '_all';
    
    // --- Critical Insights (only for aggregate) ---
    if (isAll && deepRoot.insights && deepRoot.insights.length > 0) {
        const timeInsights = deepRoot.insights.filter(i => i.category === 'time');
        if (timeInsights.length > 0) {
            html += `<div class="analysis-card" style="grid-column: span 2;">
                <h5><i class="fas fa-exclamation-triangle"></i> Time-Related Insights</h5>
                <div class="insights-alerts">
                    ${timeInsights.map(insight => {
                        const icon = insight.type === 'critical' ? 'fa-exclamation-triangle' : 'fa-exclamation-circle';
                        const alertClass = insight.type === 'critical' ? 'critical' : 'warning';
                        return `<div class="insight-alert ${alertClass}"><i class="fas ${icon}"></i><span>${insight.message}</span></div>`;
                    }).join('')}
                </div>
            </div>`;
        }
    }
    
    // --- Hour of Day Performance Chart ---
    if (data.by_hour && data.by_hour.length > 0) {
        const titleSuffix = isAll ? '' : ` — ${symbolKey}`;
        html += `
            <div class="analysis-card" style="grid-column: span 2;">
                <h5><i class="fas fa-clock"></i> Performance by Hour (UTC)${titleSuffix}</h5>
                <div class="hour-summary">
                    <span class="positive">✓ Profitable hours: ${data.profitable_hours || 0}</span>
                    <span class="negative">✗ Losing hours: ${data.losing_hours || 0}</span>
                    ${data.best_hour ? `<span class="positive"><i class="fas fa-arrow-up"></i> Best: ${String(data.best_hour.hour).padStart(2,'0')}:00 (+${data.best_hour.total_pnl}%)</span>` : ''}
                    ${data.worst_hour ? `<span class="negative"><i class="fas fa-arrow-down"></i> Worst: ${String(data.worst_hour.hour).padStart(2,'0')}:00 (${data.worst_hour.total_pnl}%)</span>` : ''}
                </div>
                <div class="chart-container" style="height: 260px; margin-top: 15px;">
                    <canvas id="hourlyPnlChart"></canvas>
                </div>
            </div>
        `;
    }
    
    // --- Day of Week Performance Chart ---
    if (data.by_day_of_week && data.by_day_of_week.length > 0) {
        const titleSuffix = isAll ? '' : ` — ${symbolKey}`;
        html += `
            <div class="analysis-card" style="grid-column: span 2;">
                <h5><i class="fas fa-calendar-week"></i> Performance by Day of Week${titleSuffix}</h5>
                <div class="chart-container" style="height: 240px;">
                    <canvas id="dayOfWeekChart"></canvas>
                </div>
                ${data.best_day && data.worst_day ? `
                    <div class="best-worst-days" style="margin-top: 10px;">
                        <span class="positive">Best: ${data.best_day.day} (+${data.best_day.total_pnl}%)</span>
                        <span class="negative">Worst: ${data.worst_day.day} (${data.worst_day.total_pnl}%)</span>
                    </div>
                ` : ''}
            </div>
        `;
    }
    
    // --- Day × Hour Heatmap ---
    const heatData = data.by_day_hour || [];
    if (heatData.length > 0) {
        const dayLabels = deepRoot.day_hour_labels || ['Mon','Tue','Wed','Thu','Fri','Sat','Sun'];
        const heatLookup = {};
        let heatMin = 0, heatMax = 0;
        heatData.forEach(c => {
            heatLookup[c.day + '_' + c.hour] = c;
            if (c.avg_pnl < heatMin) heatMin = c.avg_pnl;
            if (c.avg_pnl > heatMax) heatMax = c.avg_pnl;
        });
        const heatAbs = Math.max(Math.abs(heatMin), Math.abs(heatMax), 0.01);
        const titleSuffix = isAll ? '' : ` — ${symbolKey}`;
        
        html += `
            <div class="analysis-card" style="grid-column: span 2;">
                <h5><i class="fas fa-th"></i> Day × Hour Heatmap (Avg PnL %)${titleSuffix}</h5>
                <div class="heatmap-wrapper">
                    <table class="heatmap-table">
                        <thead>
                            <tr>
                                <th></th>
                                ${Array.from({length: 24}, (_, h) => `<th>${String(h).padStart(2,'0')}</th>`).join('')}
                            </tr>
                        </thead>
                        <tbody>
                            ${dayLabels.map((day, di) => `
                                <tr>
                                    <td class="heatmap-day">${day}</td>
                                    ${Array.from({length: 24}, (_, h) => {
                                        const cell = heatLookup[di + '_' + h];
                                        if (!cell) return '<td class="heatmap-cell empty">-</td>';
                                        const intensity = Math.min(Math.abs(cell.avg_pnl) / heatAbs, 1);
                                        const alpha = 0.15 + intensity * 0.7;
                                        const bg = cell.avg_pnl >= 0 
                                            ? 'rgba(39, 174, 96, ' + alpha + ')'
                                            : 'rgba(231, 76, 60, ' + alpha + ')';
                                        return '<td class="heatmap-cell" style="background:' + bg + '" title="' + day + ' ' + String(h).padStart(2,'0') + ':00\nTrades: ' + cell.trades + '\nAvg PnL: ' + cell.avg_pnl + '%\nWin Rate: ' + cell.win_rate + '%">' + cell.avg_pnl + '</td>';
                                    }).join('')}
                                </tr>
                            `).join('')}
                        </tbody>
                    </table>
                </div>
            </div>
        `;
    }
    
    return html;
}

/**
 * Switch temporal analysis view between aggregate and per-symbol.
 */
function switchTemporalSymbol(symbolKey) {
    const deep = window._deepAnalysisData;
    if (!deep) return;
    
    const container = document.getElementById('temporal-analysis-content');
    if (!container) return;
    
    let data;
    if (symbolKey === '_all') {
        data = deep;
    } else if (deep.by_symbol_time && deep.by_symbol_time[symbolKey]) {
        data = deep.by_symbol_time[symbolKey];
    } else {
        data = deep;
    }
    
    // Store active temporal data for chart initialization
    window._activeTemporalData = data;
    
    container.innerHTML = renderTemporalContent(data, deep, symbolKey);
    
    // Re-initialize charts after DOM update
    setTimeout(() => initDeepAnalysisCharts(), 50);
}

/**
 * Initialize Deep Analysis Charts after HTML is rendered
 */
function initDeepAnalysisCharts() {
    const deep = window._deepAnalysisData;
    if (!deep) return;
    
    // Use active temporal data (per-symbol or aggregate) for hour/day charts
    const temporalData = window._activeTemporalData || deep;
    
    // Destroy any existing charts
    ['hourlyPnl', 'dayOfWeek', 'marketRegime', 'signalStrength', 'confidence', 'holdDuration', 'volatility'].forEach(name => {
        if (window._deepCharts && window._deepCharts[name]) {
            window._deepCharts[name].destroy();
        }
    });
    window._deepCharts = {};
    
    // Common chart options
    const commonOptions = {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
            legend: { display: false },
            tooltip: {
                backgroundColor: 'rgba(39, 43, 51, 0.95)',
                titleColor: '#fff',
                bodyColor: '#b0b8c4',
                borderColor: '#3a3f48',
                borderWidth: 1,
                padding: 12,
            }
        }
    };
    
    // --- 1. Hourly PnL Chart (dual axis: PnL bars + Win Rate line) ---
    const hourlyCtx = document.getElementById('hourlyPnlChart');
    if (hourlyCtx && temporalData.by_hour) {
        // Sort by hour for proper display, fill missing hours with zero
        const hourMap = {};
        temporalData.by_hour.forEach(h => { hourMap[h.hour] = h; });
        const sortedHours = Array.from({length: 24}, (_, i) => hourMap[i] || { hour: i, trades: 0, total_pnl: 0, avg_pnl: 0, win_rate: 0 });
        
        window._deepCharts.hourlyPnl = new Chart(hourlyCtx, {
            type: 'bar',
            data: {
                labels: sortedHours.map(h => `${String(h.hour).padStart(2, '0')}:00`),
                datasets: [
                    {
                        label: 'Total PnL %',
                        data: sortedHours.map(h => h.total_pnl),
                        backgroundColor: sortedHours.map(h => h.total_pnl >= 0 ? 'rgba(39, 174, 96, 0.65)' : 'rgba(231, 76, 60, 0.65)'),
                        borderColor: sortedHours.map(h => h.total_pnl >= 0 ? '#27ae60' : '#e74c3c'),
                        borderWidth: 1,
                        borderRadius: 3,
                        yAxisID: 'y',
                        order: 2
                    },
                    {
                        label: 'Win Rate %',
                        data: sortedHours.map(h => h.win_rate),
                        type: 'line',
                        borderColor: '#f39c12',
                        backgroundColor: 'rgba(243, 156, 18, 0.1)',
                        borderWidth: 2,
                        pointRadius: 2,
                        pointBackgroundColor: '#f39c12',
                        tension: 0.3,
                        fill: false,
                        yAxisID: 'y1',
                        order: 1
                    }
                ]
            },
            options: {
                ...commonOptions,
                plugins: {
                    ...commonOptions.plugins,
                    legend: { display: true, position: 'top', labels: { boxWidth: 12, padding: 15, color: '#9ca3af', font: { size: 11 } } },
                    tooltip: {
                        ...commonOptions.plugins.tooltip,
                        callbacks: {
                            title: ctx => ctx[0].label,
                            afterBody: ctx => {
                                const h = sortedHours[ctx[0].dataIndex];
                                return [`Trades: ${h.trades.toLocaleString()}`, `Avg PnL: ${h.avg_pnl}%`];
                            }
                        }
                    }
                },
                scales: {
                    x: { grid: { display: false }, ticks: { font: { size: 10 } } },
                    y: {
                        position: 'left',
                        grid: { color: 'rgba(58, 63, 72, 0.3)' },
                        ticks: { callback: v => v + '%', font: { size: 10 } },
                        title: { display: true, text: 'PnL %', color: '#9ca3af', font: { size: 11 } }
                    },
                    y1: {
                        position: 'right',
                        min: 0,
                        max: 100,
                        grid: { display: false },
                        ticks: { callback: v => v + '%', font: { size: 10 } },
                        title: { display: true, text: 'Win Rate %', color: '#f39c12', font: { size: 11 } }
                    }
                }
            }
        });
    }
    
    // --- 2. Day of Week Chart (dual axis: PnL bars + Win Rate line) ---
    const dowCtx = document.getElementById('dayOfWeekChart');
    if (dowCtx && temporalData.by_day_of_week) {
        // Fill all 7 days, sorted by day number
        const dayNames = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'];
        const dowMap = {};
        temporalData.by_day_of_week.forEach(d => { dowMap[d.day_num] = d; });
        const sortedDays = Array.from({length: 7}, (_, i) => dowMap[i] || { day: dayNames[i], day_num: i, trades: 0, total_pnl: 0, avg_pnl: 0, win_rate: 0 });
        
        window._deepCharts.dayOfWeek = new Chart(dowCtx, {
            type: 'bar',
            data: {
                labels: sortedDays.map(d => d.day.substring(0, 3)),
                datasets: [
                    {
                        label: 'Total PnL %',
                        data: sortedDays.map(d => d.total_pnl),
                        backgroundColor: sortedDays.map(d => d.total_pnl >= 0 ? 'rgba(39, 174, 96, 0.65)' : 'rgba(231, 76, 60, 0.65)'),
                        borderColor: sortedDays.map(d => d.total_pnl >= 0 ? '#27ae60' : '#e74c3c'),
                        borderWidth: 1,
                        borderRadius: 4,
                        yAxisID: 'y',
                        order: 2
                    },
                    {
                        label: 'Win Rate %',
                        data: sortedDays.map(d => d.win_rate),
                        type: 'line',
                        borderColor: '#f39c12',
                        backgroundColor: 'rgba(243, 156, 18, 0.1)',
                        borderWidth: 2,
                        pointRadius: 4,
                        pointBackgroundColor: '#f39c12',
                        tension: 0.3,
                        fill: false,
                        yAxisID: 'y1',
                        order: 1
                    }
                ]
            },
            options: {
                ...commonOptions,
                plugins: {
                    ...commonOptions.plugins,
                    legend: { display: true, position: 'top', labels: { boxWidth: 12, padding: 15, color: '#9ca3af', font: { size: 11 } } },
                    tooltip: {
                        ...commonOptions.plugins.tooltip,
                        callbacks: {
                            title: ctx => sortedDays[ctx[0].dataIndex].day,
                            afterBody: ctx => {
                                const d = sortedDays[ctx[0].dataIndex];
                                return [`Trades: ${d.trades.toLocaleString()}`, `Avg PnL: ${d.avg_pnl}%`];
                            }
                        }
                    }
                },
                scales: {
                    x: { grid: { display: false } },
                    y: {
                        position: 'left',
                        grid: { color: 'rgba(58, 63, 72, 0.3)' },
                        ticks: { callback: v => v + '%' },
                        title: { display: true, text: 'PnL %', color: '#9ca3af', font: { size: 11 } }
                    },
                    y1: {
                        position: 'right',
                        min: 0,
                        max: 100,
                        grid: { display: false },
                        ticks: { callback: v => v + '%' },
                        title: { display: true, text: 'Win Rate %', color: '#f39c12', font: { size: 11 } }
                    }
                }
            }
        });
    }
    
    // --- 3. Market Regime Chart (Horizontal Bar) ---
    const regimeCtx = document.getElementById('marketRegimeChart');
    if (regimeCtx && deep.by_market_regime) {
        window._deepCharts.marketRegime = new Chart(regimeCtx, {
            type: 'bar',
            data: {
                labels: deep.by_market_regime.map(r => r.regime.charAt(0).toUpperCase() + r.regime.slice(1)),
                datasets: [{
                    label: 'PnL %',
                    data: deep.by_market_regime.map(r => r.total_pnl),
                    backgroundColor: deep.by_market_regime.map(r => r.total_pnl >= 0 ? 'rgba(39, 174, 96, 0.7)' : 'rgba(231, 76, 60, 0.7)'),
                    borderColor: deep.by_market_regime.map(r => r.total_pnl >= 0 ? '#27ae60' : '#e74c3c'),
                    borderWidth: 1,
                    borderRadius: 4,
                }]
            },
            options: {
                ...commonOptions,
                indexAxis: 'y',
                scales: {
                    x: {
                        grid: { color: 'rgba(58, 63, 72, 0.3)' },
                        ticks: { callback: v => v + '%' }
                    },
                    y: { grid: { display: false } }
                },
                plugins: {
                    ...commonOptions.plugins,
                    tooltip: {
                        ...commonOptions.plugins.tooltip,
                        callbacks: {
                            label: ctx => {
                                const r = deep.by_market_regime[ctx.dataIndex];
                                return [
                                    `PnL: ${r.total_pnl >= 0 ? '+' : ''}${r.total_pnl}%`,
                                    `Trades: ${r.trades.toLocaleString()}`,
                                    `Win Rate: ${r.win_rate}%`
                                ];
                            }
                        }
                    }
                }
            }
        });
    }
    
    // --- 4. Signal Strength Chart ---
    const signalCtx = document.getElementById('signalStrengthChart');
    if (signalCtx && deep.by_signal_strength) {
        window._deepCharts.signalStrength = new Chart(signalCtx, {
            type: 'bar',
            data: {
                labels: deep.by_signal_strength.map(s => s.quartile),
                datasets: [{
                    label: 'PnL %',
                    data: deep.by_signal_strength.map(s => s.total_pnl),
                    backgroundColor: deep.by_signal_strength.map(s => s.total_pnl >= 0 ? 'rgba(52, 152, 219, 0.7)' : 'rgba(231, 76, 60, 0.7)'),
                    borderColor: deep.by_signal_strength.map(s => s.total_pnl >= 0 ? '#3498db' : '#e74c3c'),
                    borderWidth: 1,
                    borderRadius: 4,
                }]
            },
            options: {
                ...commonOptions,
                scales: {
                    x: { grid: { display: false } },
                    y: {
                        grid: { color: 'rgba(58, 63, 72, 0.3)' },
                        ticks: { callback: v => v + '%' }
                    }
                },
                plugins: {
                    ...commonOptions.plugins,
                    tooltip: {
                        ...commonOptions.plugins.tooltip,
                        callbacks: {
                            label: ctx => {
                                const s = deep.by_signal_strength[ctx.dataIndex];
                                return [
                                    `PnL: ${s.total_pnl >= 0 ? '+' : ''}${s.total_pnl}%`,
                                    `Trades: ${s.trades.toLocaleString()}`,
                                    `Win Rate: ${s.win_rate}%`
                                ];
                            }
                        }
                    }
                }
            }
        });
    }
    
    // --- 5. Confidence Chart ---
    const confCtx = document.getElementById('confidenceChart');
    if (confCtx && deep.by_confidence) {
        window._deepCharts.confidence = new Chart(confCtx, {
            type: 'bar',
            data: {
                labels: deep.by_confidence.map(c => c.quartile),
                datasets: [{
                    label: 'PnL %',
                    data: deep.by_confidence.map(c => c.total_pnl),
                    backgroundColor: deep.by_confidence.map(c => c.total_pnl >= 0 ? 'rgba(155, 89, 182, 0.7)' : 'rgba(231, 76, 60, 0.7)'),
                    borderColor: deep.by_confidence.map(c => c.total_pnl >= 0 ? '#9b59b6' : '#e74c3c'),
                    borderWidth: 1,
                    borderRadius: 4,
                }]
            },
            options: {
                ...commonOptions,
                scales: {
                    x: { grid: { display: false } },
                    y: {
                        grid: { color: 'rgba(58, 63, 72, 0.3)' },
                        ticks: { callback: v => v + '%' }
                    }
                },
                plugins: {
                    ...commonOptions.plugins,
                    tooltip: {
                        ...commonOptions.plugins.tooltip,
                        callbacks: {
                            label: ctx => {
                                const c = deep.by_confidence[ctx.dataIndex];
                                return [
                                    `PnL: ${c.total_pnl >= 0 ? '+' : ''}${c.total_pnl}%`,
                                    `Trades: ${c.trades.toLocaleString()}`,
                                    `Win Rate: ${c.win_rate}%`
                                ];
                            }
                        }
                    }
                }
            }
        });
    }
    
    // --- 6. Hold Duration Chart ---
    const durationCtx = document.getElementById('holdDurationChart');
    if (durationCtx && deep.by_hold_duration) {
        window._deepCharts.holdDuration = new Chart(durationCtx, {
            type: 'bar',
            data: {
                labels: deep.by_hold_duration.map(d => d.bin),
                datasets: [{
                    label: 'PnL %',
                    data: deep.by_hold_duration.map(d => d.total_pnl),
                    backgroundColor: deep.by_hold_duration.map(d => d.total_pnl >= 0 ? 'rgba(46, 204, 113, 0.7)' : 'rgba(231, 76, 60, 0.7)'),
                    borderColor: deep.by_hold_duration.map(d => d.total_pnl >= 0 ? '#2ecc71' : '#e74c3c'),
                    borderWidth: 1,
                    borderRadius: 4,
                }]
            },
            options: {
                ...commonOptions,
                scales: {
                    x: { grid: { display: false } },
                    y: {
                        grid: { color: 'rgba(58, 63, 72, 0.3)' },
                        ticks: { callback: v => v + '%' }
                    }
                },
                plugins: {
                    ...commonOptions.plugins,
                    tooltip: {
                        ...commonOptions.plugins.tooltip,
                        callbacks: {
                            label: ctx => {
                                const d = deep.by_hold_duration[ctx.dataIndex];
                                return [
                                    `PnL: ${d.total_pnl >= 0 ? '+' : ''}${d.total_pnl}%`,
                                    `Trades: ${d.trades.toLocaleString()}`,
                                    `Win Rate: ${d.win_rate}%`
                                ];
                            }
                        }
                    }
                }
            }
        });
    }
    
    // --- 7. Volatility Chart (Doughnut) ---
    const volCtx = document.getElementById('volatilityChart');
    if (volCtx && deep.by_volatility) {
        const vol = deep.by_volatility;
        const lowPnl = vol.low ? vol.low.total_pnl : 0;
        const highPnl = vol.high ? vol.high.total_pnl : 0;
        
        window._deepCharts.volatility = new Chart(volCtx, {
            type: 'bar',
            data: {
                labels: ['Low Volatility', 'High Volatility'],
                datasets: [{
                    label: 'PnL %',
                    data: [lowPnl, highPnl],
                    backgroundColor: [
                        lowPnl >= 0 ? 'rgba(39, 174, 96, 0.7)' : 'rgba(231, 76, 60, 0.7)',
                        highPnl >= 0 ? 'rgba(39, 174, 96, 0.7)' : 'rgba(231, 76, 60, 0.7)'
                    ],
                    borderColor: [
                        lowPnl >= 0 ? '#27ae60' : '#e74c3c',
                        highPnl >= 0 ? '#27ae60' : '#e74c3c'
                    ],
                    borderWidth: 1,
                    borderRadius: 4,
                }]
            },
            options: {
                ...commonOptions,
                scales: {
                    x: { grid: { display: false } },
                    y: {
                        grid: { color: 'rgba(58, 63, 72, 0.3)' },
                        ticks: { callback: v => v + '%' }
                    }
                },
                plugins: {
                    ...commonOptions.plugins,
                    tooltip: {
                        ...commonOptions.plugins.tooltip,
                        callbacks: {
                            label: ctx => {
                                const v = ctx.dataIndex === 0 ? vol.low : vol.high;
                                if (!v) return 'N/A';
                                return [
                                    `PnL: ${v.total_pnl >= 0 ? '+' : ''}${v.total_pnl}%`,
                                    `Trades: ${v.trades.toLocaleString()}`,
                                    `Win Rate: ${v.win_rate}%`
                                ];
                            }
                        }
                    }
                }
            }
        });
    }
}

/**
 * Build Strategy Parameters Section (Collapsible)
 * Shows the backtest configuration parameters used
 */
function buildStrategyParametersSection(params) {
    if (!params || Object.keys(params).length === 0) {
        return '';
    }
    
    // Check if collapsed state is saved
    const isCollapsed = localStorage.getItem('strategyParamsCollapsed') !== 'false';
    
    let html = `
        <div class="strategy-params-section ${isCollapsed ? 'collapsed' : ''}" id="strategy-params-section">
            <div class="strategy-params-header" onclick="toggleStrategyParams()">
                <h4>
                    <i class="fas fa-cogs"></i> Strategy Parameters
                    <span class="toggle-icon"><i class="fas fa-chevron-${isCollapsed ? 'down' : 'up'}"></i></span>
                </h4>
            </div>
            <div class="strategy-params-content" style="${isCollapsed ? 'display: none;' : ''}">
                <div class="params-grid">
    `;
    
    // Volume Analyzer
    if (params.volume_analyzer) {
        const va = params.volume_analyzer;
        html += `
            <div class="params-card">
                <h5><i class="fas fa-chart-bar"></i> Volume Analyzer</h5>
                <div class="params-list">
                    <div class="param-row">
                        <span class="param-label">Volume Surge Threshold</span>
                        <span class="param-value">${va.volume_surge_threshold || 2.0}x</span>
                    </div>
                    <div class="param-row">
                        <span class="param-label">Imbalance Threshold</span>
                        <span class="param-value">${va.imbalance_threshold || 0.3}</span>
                    </div>
                    <div class="param-row">
                        <span class="param-label">Institutional Threshold</span>
                        <span class="param-value">${va.institutional_threshold || 5.0}x</span>
                    </div>
                </div>
            </div>
        `;
    }
    
    // Signal Generation
    if (params.signal_generation) {
        const sg = params.signal_generation;
        html += `
            <div class="params-card">
                <h5><i class="fas fa-signal"></i> Signal Generation</h5>
                <div class="params-list">
                    <div class="param-row">
                        <span class="param-label">Base Threshold</span>
                        <span class="param-value">${sg.base_threshold || 0.3}</span>
                    </div>
                    <div class="param-row">
                        <span class="param-label">Confidence Threshold</span>
                        <span class="param-value">${sg.confidence_threshold || 0.2}</span>
                    </div>
                    <div class="param-row">
                        <span class="param-label">Volume Veto</span>
                        <span class="param-value">${sg.volume_veto_threshold || -0.7}</span>
                    </div>
                    <div class="param-row">
                        <span class="param-label">Min Volume Confirm</span>
                        <span class="param-value">${sg.min_volume_confirmation_threshold || 0.3}</span>
                    </div>
                </div>
            </div>
        `;
    }
    
    // Signal Weights
    if (params.signal_weights) {
        const sw = params.signal_weights;
        html += `
            <div class="params-card">
                <h5><i class="fas fa-balance-scale"></i> Signal Weights</h5>
                <div class="params-list">
                    <div class="param-row">
                        <span class="param-label">Orderbook</span>
                        <span class="param-value">${((sw.ob_weight || 0.25) * 100).toFixed(0)}%</span>
                    </div>
                    <div class="param-row">
                        <span class="param-label">Volume Signal</span>
                        <span class="param-value">${((sw.volume_signal_weight || 0.25) * 100).toFixed(0)}%</span>
                    </div>
                    <div class="param-row">
                        <span class="param-label">Volume Confirm</span>
                        <span class="param-value">${((sw.volume_confirmation_weight || 0.25) * 100).toFixed(0)}%</span>
                    </div>
                    <div class="param-row">
                        <span class="param-label">Velocity</span>
                        <span class="param-value">${((sw.velocity_weight || 0.25) * 100).toFixed(0)}%</span>
                    </div>
                </div>
            </div>
        `;
    }
    
    // TP/SL
    if (params.tp_sl) {
        const tp = params.tp_sl;
        html += `
            <div class="params-card">
                <h5><i class="fas fa-crosshairs"></i> TP/SL Configuration</h5>
                <div class="params-list">
                    <div class="param-row">
                        <span class="param-label">Dynamic TP/SL</span>
                        <span class="param-value ${tp.use_dynamic_tp_sl ? 'positive' : ''}">${tp.use_dynamic_tp_sl ? 'Yes' : 'No'}</span>
                    </div>
                    <div class="param-row">
                        <span class="param-label">Target R:R Ratio</span>
                        <span class="param-value highlight">${tp.target_rr_ratio || 1.5}:1</span>
                    </div>
                    <div class="param-row">
                        <span class="param-label">Static SL</span>
                        <span class="param-value">${((tp.static_stop_loss_pct || 0.002) * 100).toFixed(2)}%</span>
                    </div>
                    <div class="param-row">
                        <span class="param-label">Static TP</span>
                        <span class="param-value">${((tp.static_take_profit_pct || 0.005) * 100).toFixed(2)}%</span>
                    </div>
                    <div class="param-row">
                        <span class="param-label">Trailing Stop</span>
                        <span class="param-value">${tp.enable_trailing_stop ? 'Enabled' : 'Disabled'}</span>
                    </div>
                </div>
            </div>
        `;
    }
    
    // Market Regime R:R
    if (params.market_regime_rr) {
        const rr = params.market_regime_rr;
        html += `
            <div class="params-card">
                <h5><i class="fas fa-chart-area"></i> Market Regime R:R</h5>
                <div class="params-list">
                    <div class="param-row">
                        <span class="param-label">Trending</span>
                        <span class="param-value">${rr.trending_rr_ratio || 1.5}:1</span>
                    </div>
                    <div class="param-row">
                        <span class="param-label">Normal</span>
                        <span class="param-value">${rr.normal_rr_ratio || 1.5}:1</span>
                    </div>
                    <div class="param-row">
                        <span class="param-label">Ranging</span>
                        <span class="param-value">${rr.ranging_rr_ratio || 1.5}:1</span>
                    </div>
                </div>
            </div>
        `;
    }
    
    // Fees
    if (params.fees) {
        const fees = params.fees;
        html += `
            <div class="params-card">
                <h5><i class="fas fa-percentage"></i> Trading Fees</h5>
                <div class="params-list">
                    <div class="param-row">
                        <span class="param-label">Maker Fee</span>
                        <span class="param-value">${((fees.maker_fee_rate || 0) * 100).toFixed(4)}%</span>
                    </div>
                    <div class="param-row">
                        <span class="param-label">Taker Fee</span>
                        <span class="param-value">${((fees.taker_fee_rate || 0.001) * 100).toFixed(4)}%</span>
                    </div>
                </div>
            </div>
        `;
    }
    
    // Latency
    if (params.latency) {
        const lat = params.latency;
        html += `
            <div class="params-card">
                <h5><i class="fas fa-clock"></i> Latency Simulation</h5>
                <div class="params-list">
                    <div class="param-row">
                        <span class="param-label">Enabled</span>
                        <span class="param-value ${lat.enabled ? 'positive' : ''}">${lat.enabled ? 'Yes' : 'No'}</span>
                    </div>
                    <div class="param-row">
                        <span class="param-label">Execution Latency</span>
                        <span class="param-value">${lat.execution_latency_ms || 100}ms</span>
                    </div>
                    <div class="param-row">
                        <span class="param-label">Jitter</span>
                        <span class="param-value">±${lat.latency_jitter_ms || 50}ms</span>
                    </div>
                </div>
            </div>
        `;
    }
    
    // Capital
    if (params.capital) {
        html += `
            <div class="params-card">
                <h5><i class="fas fa-dollar-sign"></i> Capital</h5>
                <div class="params-list">
                    <div class="param-row">
                        <span class="param-label">Initial Capital</span>
                        <span class="param-value">$${(params.capital.initial_capital || 10000).toLocaleString()}</span>
                    </div>
                </div>
            </div>
        `;
    }
    
    html += `
                </div>
            </div>
        </div>
    `;
    
    return html;
}

/**
 * Toggle strategy parameters section collapse/expand
 */
function toggleStrategyParams() {
    const section = document.getElementById('strategy-params-section');
    const content = section.querySelector('.strategy-params-content');
    const icon = section.querySelector('.toggle-icon i');
    
    if (section.classList.contains('collapsed')) {
        section.classList.remove('collapsed');
        content.style.display = 'block';
        icon.classList.remove('fa-chevron-down');
        icon.classList.add('fa-chevron-up');
        localStorage.setItem('strategyParamsCollapsed', 'false');
    } else {
        section.classList.add('collapsed');
        content.style.display = 'none';
        icon.classList.remove('fa-chevron-up');
        icon.classList.add('fa-chevron-down');
        localStorage.setItem('strategyParamsCollapsed', 'true');
    }
}

// Build comprehensive analysis section HTML
function buildAnalysisSection(analysis) {
    if (!analysis || Object.keys(analysis).length === 0) {
        return '<div class="analysis-section"><p class="text-muted">No analysis data available</p></div>';
    }
    
    let html = '<div class="analysis-section">';
    html += '<h4 style="margin-bottom: 15px;"><i class="fas fa-chart-pie"></i> Trade Analysis</h4>';
    
    // Use a grid layout for analysis cards
    html += '<div class="analysis-grid">';
    
    // --- 1. Long vs Short Performance ---
    if (analysis.by_side) {
        const long = analysis.by_side.long || {};
        const short = analysis.by_side.short || {};
        const totalTrades = (long.count || 0) + (short.count || 0);
        const longPct = totalTrades > 0 ? ((long.count || 0) / totalTrades * 100).toFixed(0) : 0;
        const shortPct = totalTrades > 0 ? ((short.count || 0) / totalTrades * 100).toFixed(0) : 0;
        
        html += `
            <div class="analysis-card">
                <h5><i class="fas fa-arrows-alt-h"></i> Long vs Short</h5>
                
                <!-- Visual Bar Chart -->
                <div class="side-chart">
                    <div class="side-bar-container">
                        <div class="side-bar long-bar" style="width: ${longPct}%">
                            <span class="bar-label">${long.count || 0}</span>
                        </div>
                        <div class="side-bar short-bar" style="width: ${shortPct}%">
                            <span class="bar-label">${short.count || 0}</span>
                        </div>
                    </div>
                    <div class="side-legend">
                        <span class="legend-item"><span class="legend-dot long"></span> Long ${longPct}%</span>
                        <span class="legend-item"><span class="legend-dot short"></span> Short ${shortPct}%</span>
                    </div>
                </div>
                
                <div class="comparison-table" style="margin-top: 12px;">
                    <div class="comparison-row header">
                        <span></span>
                        <span class="positive">Long</span>
                        <span class="negative">Short</span>
                    </div>
                    <div class="comparison-row">
                        <span>Win Rate</span>
                        <span>${long.win_rate || 0}%</span>
                        <span>${short.win_rate || 0}%</span>
                    </div>
                    <div class="comparison-row">
                        <span>Total PnL</span>
                        <span class="${long.total_pnl >= 0 ? 'positive' : 'negative'}">${long.total_pnl >= 0 ? '+' : ''}${long.total_pnl || 0}%</span>
                        <span class="${short.total_pnl >= 0 ? 'positive' : 'negative'}">${short.total_pnl >= 0 ? '+' : ''}${short.total_pnl || 0}%</span>
                    </div>
                    <div class="comparison-row">
                        <span>Avg PnL</span>
                        <span class="${long.avg_pnl >= 0 ? 'positive' : 'negative'}">${long.avg_pnl >= 0 ? '+' : ''}${long.avg_pnl || 0}%</span>
                        <span class="${short.avg_pnl >= 0 ? 'positive' : 'negative'}">${short.avg_pnl >= 0 ? '+' : ''}${short.avg_pnl || 0}%</span>
                    </div>
                </div>
            </div>
        `;
    }
    
    // --- 2. Win/Loss Analysis ---
    if (analysis.win_loss) {
        const wl = analysis.win_loss;
        const totalTrades = (wl.win_count || 0) + (wl.loss_count || 0);
        const winPct = totalTrades > 0 ? ((wl.win_count || 0) / totalTrades * 100) : 0;
        const lossPct = totalTrades > 0 ? ((wl.loss_count || 0) / totalTrades * 100) : 0;
        
        html += `
            <div class="analysis-card">
                <h5><i class="fas fa-balance-scale"></i> Win/Loss Analysis</h5>
                
                <!-- Donut Chart -->
                <div class="donut-chart-container">
                    <div class="donut-chart" style="--win-pct: ${winPct}; --loss-pct: ${lossPct};">
                        <div class="donut-center">
                            <span class="donut-value">${winPct.toFixed(0)}%</span>
                            <span class="donut-label">Win Rate</span>
                        </div>
                    </div>
                    <div class="donut-legend">
                        <div class="legend-item"><span class="legend-dot win"></span> Wins: ${wl.win_count || 0}</div>
                        <div class="legend-item"><span class="legend-dot loss"></span> Losses: ${wl.loss_count || 0}</div>
                    </div>
                </div>
                
                <div class="stat-grid" style="margin-top: 12px;">
                    <div class="stat-item">
                        <span class="stat-label">Avg Win</span>
                        <span class="stat-value positive">+${wl.avg_win || 0}%</span>
                    </div>
                    <div class="stat-item">
                        <span class="stat-label">Avg Loss</span>
                        <span class="stat-value negative">${wl.avg_loss || 0}%</span>
                    </div>
                    <div class="stat-item">
                        <span class="stat-label">Win/Loss</span>
                        <span class="stat-value">${wl.win_loss_ratio || 0}</span>
                    </div>
                </div>
                <div class="stat-grid" style="margin-top: 10px;">
                    <div class="stat-item">
                        <span class="stat-label">Best Trade</span>
                        <span class="stat-value positive">+${wl.max_win || 0}%</span>
                    </div>
                    <div class="stat-item">
                        <span class="stat-label">Worst Trade</span>
                        <span class="stat-value negative">${wl.max_loss || 0}%</span>
                    </div>
                    <div class="stat-item">
                        <span class="stat-label">Expectancy</span>
                        <span class="stat-value ${wl.expectancy >= 0 ? 'positive' : 'negative'}">${wl.expectancy >= 0 ? '+' : ''}${wl.expectancy || 0}%</span>
                    </div>
                </div>
                <div class="stat-grid" style="margin-top: 10px;">
                    <div class="stat-item">
                        <span class="stat-label">Max Win Streak</span>
                        <span class="stat-value positive">${wl.max_win_streak || 0}</span>
                    </div>
                    <div class="stat-item">
                        <span class="stat-label">Max Loss Streak</span>
                        <span class="stat-value negative">${wl.max_loss_streak || 0}</span>
                    </div>
                    <div class="stat-item"></div>
                </div>
            </div>
        `;
    }
    
    // --- 3. Exit Reason Breakdown ---
    if (analysis.by_exit_reason) {
        html += `
            <div class="analysis-card">
                <h5><i class="fas fa-door-open"></i> Exit Reasons</h5>
                <div class="breakdown-list">
                    ${Object.entries(analysis.by_exit_reason).map(([reason, data]) => `
                        <div class="breakdown-item">
                            <div class="breakdown-header">
                                <span class="breakdown-label">${formatExitReason(reason)}</span>
                                <span class="breakdown-count">${data.count} (${data.pct_of_total}%)</span>
                            </div>
                            <div class="breakdown-bar">
                                <div class="breakdown-fill ${data.total_pnl >= 0 ? 'positive' : 'negative'}" style="width: ${data.pct_of_total}%"></div>
                            </div>
                            <div class="breakdown-stats">
                                <span>Total: <span class="${data.total_pnl >= 0 ? 'positive' : 'negative'}">${data.total_pnl >= 0 ? '+' : ''}${data.total_pnl}%</span></span>
                                <span>Avg: <span class="${data.avg_pnl >= 0 ? 'positive' : 'negative'}">${data.avg_pnl >= 0 ? '+' : ''}${data.avg_pnl}%</span></span>
                            </div>
                        </div>
                    `).join('')}
                </div>
            </div>
        `;
    }
    
    // --- 4. Hold Duration Analysis ---
    if (analysis.hold_duration) {
        const hd = analysis.hold_duration;
        html += `
            <div class="analysis-card">
                <h5><i class="fas fa-clock"></i> Hold Duration</h5>
                <div class="stat-grid">
                    <div class="stat-item">
                        <span class="stat-label">Average</span>
                        <span class="stat-value">${formatDuration(hd.avg || 0)}</span>
                    </div>
                    <div class="stat-item">
                        <span class="stat-label">Median</span>
                        <span class="stat-value">${formatDuration(hd.median || 0)}</span>
                    </div>
                    <div class="stat-item">
                        <span class="stat-label">Shortest</span>
                        <span class="stat-value">${formatDuration(hd.min || 0)}</span>
                    </div>
                </div>
                <div class="stat-grid" style="margin-top: 10px;">
                    <div class="stat-item">
                        <span class="stat-label">Longest</span>
                        <span class="stat-value">${formatDuration(hd.max || 0)}</span>
                    </div>
                    <div class="stat-item">
                        <span class="stat-label">Avg Win</span>
                        <span class="stat-value positive">${formatDuration(hd.avg_win_duration || 0)}</span>
                    </div>
                    <div class="stat-item">
                        <span class="stat-label">Avg Loss</span>
                        <span class="stat-value negative">${formatDuration(hd.avg_loss_duration || 0)}</span>
                    </div>
                </div>
            </div>
        `;
    }
    
    // --- 5. Risk Analysis ---
    if (analysis.risk) {
        const risk = analysis.risk;
        const dist = risk.pnl_distribution || {};
        html += `
            <div class="analysis-card">
                <h5><i class="fas fa-shield-alt"></i> Risk Analysis</h5>
                <div class="stat-grid">
                    <div class="stat-item">
                        <span class="stat-label">PnL Volatility</span>
                        <span class="stat-value">${risk.volatility || 0}%</span>
                    </div>
                    <div class="stat-item">
                        <span class="stat-label">Skewness</span>
                        <span class="stat-value ${risk.skewness > 0 ? 'positive' : risk.skewness < 0 ? 'negative' : ''}">${risk.skewness || 0}</span>
                    </div>
                    <div class="stat-item">
                        <span class="stat-label">Profitable %</span>
                        <span class="stat-value">${risk.positive_pct || 0}%</span>
                    </div>
                </div>
                ${dist ? `
                <div class="pnl-distribution">
                    <div class="dist-label">PnL Distribution</div>
                    <div class="dist-bars">
                        <div class="dist-bar negative" title="Large Loss (<-0.1%)">
                            <span class="dist-count">${dist.large_loss || 0}</span>
                        </div>
                        <div class="dist-bar small-negative" title="Small Loss (-0.1% to 0%)">
                            <span class="dist-count">${dist.small_loss || 0}</span>
                        </div>
                        <div class="dist-bar small-positive" title="Small Win (0% to 0.1%)">
                            <span class="dist-count">${dist.small_win || 0}</span>
                        </div>
                        <div class="dist-bar positive" title="Large Win (>0.1%)">
                            <span class="dist-count">${dist.large_win || 0}</span>
                        </div>
                    </div>
                    <div class="dist-labels">
                        <span>&lt;-0.1%</span>
                        <span>-0.1~0%</span>
                        <span>0~0.1%</span>
                        <span>&gt;0.1%</span>
                    </div>
                </div>
                ` : ''}
            </div>
        `;
    }
    
    // --- 6. Market Regime Analysis ---
    if (analysis.by_market_regime && Object.keys(analysis.by_market_regime).length > 0) {
        html += `
            <div class="analysis-card">
                <h5><i class="fas fa-chart-line"></i> By Market Regime</h5>
                <div class="breakdown-list">
                    ${Object.entries(analysis.by_market_regime).map(([regime, data]) => `
                        <div class="breakdown-item">
                            <div class="breakdown-header">
                                <span class="breakdown-label">${regime.charAt(0).toUpperCase() + regime.slice(1)}</span>
                                <span class="breakdown-count">${data.count} trades</span>
                            </div>
                            <div class="breakdown-stats">
                                <span>Win Rate: ${data.win_rate}%</span>
                                <span>PnL: <span class="${data.total_pnl >= 0 ? 'positive' : 'negative'}">${data.total_pnl >= 0 ? '+' : ''}${data.total_pnl}%</span></span>
                            </div>
                        </div>
                    `).join('')}
                </div>
            </div>
        `;
    }
    
    // --- 7. Volatility Analysis ---
    if (analysis.by_volatility) {
        const vol = analysis.by_volatility;
        html += `
            <div class="analysis-card">
                <h5><i class="fas fa-wave-square"></i> By Volatility</h5>
                <div class="comparison-table">
                    <div class="comparison-row header">
                        <span></span>
                        <span>Low Vol</span>
                        <span>High Vol</span>
                    </div>
                    <div class="comparison-row">
                        <span>Trades</span>
                        <span>${vol.low_volatility?.count || 0}</span>
                        <span>${vol.high_volatility?.count || 0}</span>
                    </div>
                    <div class="comparison-row">
                        <span>Win Rate</span>
                        <span>${vol.low_volatility?.win_rate || 0}%</span>
                        <span>${vol.high_volatility?.win_rate || 0}%</span>
                    </div>
                    <div class="comparison-row">
                        <span>Total PnL</span>
                        <span class="${(vol.low_volatility?.total_pnl || 0) >= 0 ? 'positive' : 'negative'}">${(vol.low_volatility?.total_pnl || 0) >= 0 ? '+' : ''}${vol.low_volatility?.total_pnl || 0}%</span>
                        <span class="${(vol.high_volatility?.total_pnl || 0) >= 0 ? 'positive' : 'negative'}">${(vol.high_volatility?.total_pnl || 0) >= 0 ? '+' : ''}${vol.high_volatility?.total_pnl || 0}%</span>
                    </div>
                </div>
                <div class="stat-item" style="margin-top: 10px;">
                    <span class="stat-label">Avg Market Volatility</span>
                    <span class="stat-value">${vol.avg_volatility || 0}%</span>
                </div>
            </div>
        `;
    }
    
    // --- 8. Signal Strength Analysis ---
    if (analysis.signals) {
        const sig = analysis.signals;
        html += `
            <div class="analysis-card">
                <h5><i class="fas fa-signal"></i> Signal Analysis</h5>
                <div class="stat-grid">
                    ${sig.combined_strength ? `
                    <div class="stat-item">
                        <span class="stat-label">Avg Signal Strength</span>
                        <span class="stat-value">${(sig.combined_strength.avg * 100).toFixed(1)}%</span>
                    </div>
                    ` : ''}
                    ${sig.confidence ? `
                    <div class="stat-item">
                        <span class="stat-label">Avg Confidence</span>
                        <span class="stat-value">${(sig.confidence.avg * 100).toFixed(1)}%</span>
                    </div>
                    ` : ''}
                    ${sig.strength_pnl_correlation !== undefined ? `
                    <div class="stat-item">
                        <span class="stat-label">Strength-PnL Correlation</span>
                        <span class="stat-value ${sig.strength_pnl_correlation > 0 ? 'positive' : sig.strength_pnl_correlation < 0 ? 'negative' : ''}">${sig.strength_pnl_correlation}</span>
                    </div>
                    ` : ''}
                </div>
            </div>
        `;
    }
    
    html += '</div></div>';
    
    return html;
}

// Format exit reason for display
function formatExitReason(reason) {
    const reasonMap = {
        'take_profit': 'Take Profit',
        'stop_loss': 'Stop Loss',
        'trailing_stop': 'Trailing Stop',
        'signal_exit': 'Signal Exit',
        'timeout': 'Timeout',
        'end_of_data': 'End of Data'
    };
    return reasonMap[reason] || reason.replace(/_/g, ' ').replace(/\b\w/g, l => l.toUpperCase());
}

async function loadDataOverview() {
    const tbody = document.getElementById('data-files-body');
    
    // Show loading state
    if (tbody) {
        tbody.innerHTML = `
            <tr style="border: none;">
                <td colspan="6" style="text-align: center; padding: 40px; border: none;">
                    <i class="fas fa-spinner fa-spin" style="font-size: 2rem; color: var(--primary);"></i>
                    <p style="margin-top: 10px; margin-bottom: 0; color: var(--text-muted);">Loading data files...</p>
                </td>
            </tr>
        `;
    }
    
    try {
        const stats = await api.getDataStats();
        
        document.getElementById('backtest-files').textContent = stats.backtesting_sets?.files || 0;
        document.getElementById('backtest-symbols').textContent = stats.backtesting_sets?.description || '-';
        document.getElementById('orderbook-files').textContent = stats.orderbook?.files || 0;
        document.getElementById('orderbook-symbols').textContent = stats.orderbook?.description || '-';
        document.getElementById('trades-files').textContent = stats.trades?.files || 0;
        document.getElementById('trades-symbols').textContent = stats.trades?.description || '-';
        
        // Load file list
        const files = await api.listDataFiles();
        
        // Store all files for pagination
        window.allDataFiles = [
            ...files.backtesting_sets.map(f => ({ ...f, type: 'Backtesting' })),
            ...files.orderbook.map(f => ({ ...f, type: 'Orderbook' })),
            ...files.trades.map(f => ({ ...f, type: 'Trades' })),
        ];
        window.dataCurrentPage = 1;
        window.dataPageSize = parseInt(document.getElementById('data-page-size')?.value || 25);
        window.dataFilterType = 'all';
        window.dataSortColumn = null;
        window.dataSortDirection = 'asc';
        window.selectedDataFiles = new Set(); // Track selected files across pages
        
        // Setup filter change handler
        const filterSelect = document.getElementById('data-filter');
        if (filterSelect) {
            filterSelect.onchange = () => {
                window.dataFilterType = filterSelect.value;
                window.dataCurrentPage = 1;
                displayDataFilesPage();
            };
        }
        
        // Setup select all checkbox handler
        const selectAllCheckbox = document.getElementById('select-all-data');
        if (selectAllCheckbox) {
            selectAllCheckbox.onchange = () => {
                const filteredFiles = getFilteredDataFiles();
                if (selectAllCheckbox.checked) {
                    // Select all filtered files
                    filteredFiles.forEach(f => window.selectedDataFiles.add(f.path || f.name));
                } else {
                    // Unselect all filtered files
                    filteredFiles.forEach(f => window.selectedDataFiles.delete(f.path || f.name));
                }
                displayDataFilesPage();
            };
        }
        
        displayDataFilesPage();
        
    } catch (error) {
        console.error('Failed to load data overview:', error);
        const tbody = document.getElementById('data-files-body');
        if (tbody) {
            tbody.innerHTML = `
                <tr>
                    <td colspan="6" style="text-align: center; padding: 40px;">
                        <div class="empty-state">
                            <i class="fas fa-exclamation-triangle" style="color: var(--danger);"></i>
                            <h4>Failed to Load Data</h4>
                            <p>Error: ${error.message || 'Unknown error'}</p>
                        </div>
                    </td>
                </tr>
            `;
        }
    }
}

function getFilteredDataFiles() {
    if (!window.allDataFiles) return [];
    
    let files = window.dataFilterType === 'all' 
        ? [...window.allDataFiles] 
        : window.allDataFiles.filter(f => f.type.toLowerCase() === window.dataFilterType);
    
    // Apply sorting if set
    if (window.dataSortColumn) {
        files.sort((a, b) => {
            let valA, valB;
            
            switch (window.dataSortColumn) {
                case 'name':
                    valA = (a.name || '').toLowerCase();
                    valB = (b.name || '').toLowerCase();
                    break;
                case 'type':
                    valA = (a.type || '').toLowerCase();
                    valB = (b.type || '').toLowerCase();
                    break;
                case 'size':
                    // Parse size like "123.4 MB" to number
                    valA = parseFloat((a.size || '0').replace(/[^0-9.]/g, '')) || 0;
                    valB = parseFloat((b.size || '0').replace(/[^0-9.]/g, '')) || 0;
                    break;
                case 'records':
                    valA = a.records || 0;
                    valB = b.records || 0;
                    break;
                default:
                    return 0;
            }
            
            if (valA < valB) return window.dataSortDirection === 'asc' ? -1 : 1;
            if (valA > valB) return window.dataSortDirection === 'asc' ? 1 : -1;
            return 0;
        });
    }
    
    return files;
}

function sortDataFiles(column) {
    // Toggle direction if same column, otherwise set to ascending
    if (window.dataSortColumn === column) {
        window.dataSortDirection = window.dataSortDirection === 'asc' ? 'desc' : 'asc';
    } else {
        window.dataSortColumn = column;
        window.dataSortDirection = 'asc';
    }
    
    // Update sort indicators
    updateSortIndicators();
    
    // Reset to first page and redisplay
    window.dataCurrentPage = 1;
    displayDataFilesPage();
}

function updateSortIndicators() {
    const columns = ['name', 'type', 'size', 'records'];
    
    columns.forEach(col => {
        const indicator = document.getElementById(`sort-indicator-${col}`);
        if (indicator) {
            if (window.dataSortColumn === col) {
                indicator.textContent = window.dataSortDirection === 'asc' ? '▲' : '▼';
                indicator.style.opacity = '1';
            } else {
                indicator.textContent = '';
                indicator.style.opacity = '0.3';
            }
        }
    });
}

function displayDataFilesPage() {
    const tbody = document.getElementById('data-files-body');
    if (!tbody) return;
    
    const filteredFiles = getFilteredDataFiles();
    const totalFiles = filteredFiles.length;
    const pageSize = window.dataPageSize || 25;
    const totalPages = Math.max(1, Math.ceil(totalFiles / pageSize));
    
    // Ensure current page is valid
    if (window.dataCurrentPage > totalPages) window.dataCurrentPage = totalPages;
    if (window.dataCurrentPage < 1) window.dataCurrentPage = 1;
    
    const startIndex = (window.dataCurrentPage - 1) * pageSize;
    const endIndex = Math.min(startIndex + pageSize, totalFiles);
    const pageFiles = filteredFiles.slice(startIndex, endIndex);
    
    if (totalFiles === 0) {
        tbody.innerHTML = `
            <tr>
                <td colspan="6" style="text-align: center; padding: 40px;">
                    <div class="empty-state">
                        <i class="fas fa-folder-open"></i>
                        <h4>No Data Files Found</h4>
                        <p>Use the data collection scripts to download data</p>
                    </div>
                </td>
            </tr>
        `;
    } else {
        tbody.innerHTML = pageFiles.map(file => {
            const fileKey = file.path || file.name;
            const isChecked = window.selectedDataFiles?.has(fileKey) ? 'checked' : '';
            return `
            <tr>
                <td><input type="checkbox" name="select_file" value="${fileKey}" ${isChecked} onchange="toggleDataFileSelection('${fileKey.replace(/'/g, "\\'")}')"></td>
                <td title="${file.path || file.name}">${file.name}</td>
                <td style="text-align: center;"><span class="badge">${file.type}</span></td>
                <td style="text-align: right;">${file.size}</td>
                <td style="text-align: right;">${file.records?.toLocaleString() || '-'}</td>
                <td style="text-align: center;">
                    <button class="btn btn-sm btn-outline" onclick="viewFileInfo('${file.path || file.name}')">
                        <i class="fas fa-eye"></i>
                    </button>
                </td>
            </tr>
        `}).join('');
    }
    
    // Update select all checkbox state
    updateSelectAllCheckbox();
    
    // Update pagination controls
    updateDataPaginationControls(startIndex, endIndex, totalFiles, totalPages);
}

function toggleDataFileSelection(fileKey) {
    if (!window.selectedDataFiles) window.selectedDataFiles = new Set();
    
    if (window.selectedDataFiles.has(fileKey)) {
        window.selectedDataFiles.delete(fileKey);
    } else {
        window.selectedDataFiles.add(fileKey);
    }
    updateSelectAllCheckbox();
}

function updateSelectAllCheckbox() {
    const selectAllCheckbox = document.getElementById('select-all-data');
    if (!selectAllCheckbox) return;
    
    const filteredFiles = getFilteredDataFiles();
    const selectedCount = filteredFiles.filter(f => window.selectedDataFiles?.has(f.path || f.name)).length;
    
    if (selectedCount === 0) {
        selectAllCheckbox.checked = false;
        selectAllCheckbox.indeterminate = false;
    } else if (selectedCount === filteredFiles.length) {
        selectAllCheckbox.checked = true;
        selectAllCheckbox.indeterminate = false;
    } else {
        selectAllCheckbox.checked = false;
        selectAllCheckbox.indeterminate = true;
    }
}

function updateDataPaginationControls(startIndex, endIndex, totalFiles, totalPages) {
    const pageInfo = document.getElementById('data-page-info');
    const pageNumber = document.getElementById('data-page-number');
    const paginationDiv = document.getElementById('data-pagination');
    
    if (pageInfo) {
        if (totalFiles === 0) {
            pageInfo.textContent = 'No files';
        } else {
            pageInfo.textContent = `Showing ${startIndex + 1}-${endIndex} of ${totalFiles}`;
        }
    }
    
    if (pageNumber) {
        pageNumber.textContent = `${window.dataCurrentPage} / ${totalPages}`;
    }
    
    // Enable/disable buttons
    if (paginationDiv) {
        const buttons = paginationDiv.querySelectorAll('.pagination-buttons .btn');
        const isFirstPage = window.dataCurrentPage <= 1;
        const isLastPage = window.dataCurrentPage >= totalPages;
        
        buttons[0].disabled = isFirstPage; // First
        buttons[1].disabled = isFirstPage; // Prev
        buttons[2].disabled = isLastPage;  // Next
        buttons[3].disabled = isLastPage;  // Last
    }
}

function changeDataPage(direction) {
    const filteredFiles = getFilteredDataFiles();
    const totalPages = Math.max(1, Math.ceil(filteredFiles.length / (window.dataPageSize || 25)));
    
    switch (direction) {
        case 'first':
            window.dataCurrentPage = 1;
            break;
        case 'prev':
            window.dataCurrentPage = Math.max(1, window.dataCurrentPage - 1);
            break;
        case 'next':
            window.dataCurrentPage = Math.min(totalPages, window.dataCurrentPage + 1);
            break;
        case 'last':
            window.dataCurrentPage = totalPages;
            break;
    }
    
    displayDataFilesPage();
}

function changeDataPageSize() {
    const select = document.getElementById('data-page-size');
    if (select) {
        window.dataPageSize = parseInt(select.value);
        window.dataCurrentPage = 1; // Reset to first page
        displayDataFilesPage();
    }
}

function displayDataFiles(files) {
    // Legacy function - redirect to new pagination system
    window.allDataFiles = [
        ...files.backtesting_sets.map(f => ({ ...f, type: 'Backtesting' })),
        ...files.orderbook.map(f => ({ ...f, type: 'Orderbook' })),
        ...files.trades.map(f => ({ ...f, type: 'Trades' })),
    ];
    window.dataCurrentPage = 1;
    window.dataPageSize = parseInt(document.getElementById('data-page-size')?.value || 25);
    window.dataFilterType = 'all';
    displayDataFilesPage();
}

// ========================
// Backend Status
// ========================

async function checkBackendStatus() {
    const statusEl = document.getElementById('backend-status');
    const statusDot = document.querySelector('.status-dot');
    
    try {
        const result = await api.checkHealth();
        
        if (result.online) {
            if (statusEl) {
                statusEl.textContent = 'Online';
                statusEl.className = 'value status-badge online';
            }
            if (statusDot) statusDot.style.background = '#27ae60';
        } else {
            if (statusEl) {
                statusEl.textContent = 'Offline';
                statusEl.className = 'value status-badge offline';
            }
            if (statusDot) statusDot.style.background = '#e74c3c';
        }
    } catch (error) {
        // Silently handle - don't log to console
        if (statusEl) {
            statusEl.textContent = 'Offline';
            statusEl.className = 'value status-badge offline';
        }
        if (statusDot) statusDot.style.background = '#e74c3c';
    }
}

// ========================
// Settings
// ========================

function loadSettings() {
    const saved = localStorage.getItem('quanttrader_settings');
    if (saved) {
        Object.assign(appState.settings, JSON.parse(saved));
        
        // Migrate old localhost:8000 settings to use current origin
        if (appState.settings.apiHost && appState.settings.apiHost.includes('localhost')) {
            appState.settings.apiHost = ''; // Reset to use current origin
            saveSettings(); // Persist the fix
        }
        
        // Apply settings - use current origin if apiHost is empty
        const effectiveApiHost = appState.settings.apiHost || window.location.origin;
        api.setBaseUrl(effectiveApiHost);
        api.setTimeout(appState.settings.apiTimeout * 1000);
        
        // Fill form fields
        const form = document.getElementById('settings-form');
        if (form) {
            form.querySelector('#api-host').value = appState.settings.apiHost || window.location.origin;
            form.querySelector('#api-timeout').value = appState.settings.apiTimeout;
            form.querySelector('#decimal-places').value = appState.settings.decimalPlaces;
        }
    }
}

function saveSettings() {
    localStorage.setItem('quanttrader_settings', JSON.stringify(appState.settings));
}

function resetSettings() {
    appState.settings = {
        apiHost: '', // Empty means use current origin
        apiTimeout: 60,
        decimalPlaces: 4,
        autoRefresh: true,
    };
    
    const form = document.getElementById('settings-form');
    form.reset();
    
    saveSettings();
    showToast('Settings reset to defaults', 'info');
}

// ========================
// Proxy Settings
// ========================

/**
 * Toggle proxy settings visibility
 */
function toggleProxySettings() {
    const enabled = document.getElementById('proxy-enabled').checked;
    const settingsGroup = document.getElementById('proxy-settings-group');
    settingsGroup.style.display = enabled ? 'block' : 'none';
}

/**
 * Load proxy configuration from backend
 */
async function loadProxyConfig() {
    try {
        const response = await fetch(`${API_BASE}/api/proxy/config`);
        if (response.ok) {
            const config = await response.json();
            
            // Convert URL format to simple format for display
            document.getElementById('proxy-enabled').checked = config.enabled;
            document.getElementById('http-proxy').value = convertProxyToSimpleFormat(config.http_proxy) || '';
            document.getElementById('https-proxy').value = convertProxyToSimpleFormat(config.https_proxy) || '';
            document.getElementById('socks-proxy').value = config.socks_proxy || '';
            
            toggleProxySettings();
            
            // Sync WebSocket mode dropdown
            const wsMode = document.getElementById('ws-connection-mode');
            if (wsMode) {
                wsMode.value = config.enabled ? 'proxy' : 'direct';
            }
        }
    } catch (error) {
        console.error('Failed to load proxy config:', error);
    }
}

// Store all symbols for search filtering
let allSymbols = { futures: [], spot: [] };

/**
 * Load available trading symbols from backend
 */
async function loadSymbols() {
    const hiddenInput = document.getElementById('live-market-symbol');
    const resultsContainer = document.getElementById('symbol-search-results');
    
    if (!hiddenInput || !resultsContainer) return;
    
    try {
        const response = await fetch(`${API_BASE}/api/symbols`);
        if (response.ok) {
            const data = await response.json();
            
            // Log any errors from backend
            if (data.futures_error) {
                console.error('Futures symbols error:', data.futures_error);
            }
            if (data.spot_error) {
                console.error('Spot symbols error:', data.spot_error);
            }
            
            if (data.status === 'success' && (data.futuresCount > 0 || data.spotCount > 0)) {
                // Store symbols for filtering
                allSymbols.futures = data.futures || [];
                allSymbols.spot = data.spot || [];
                
                // Render the initial symbol list
                renderSymbolResults('');
                
                // Set default to futures:BTCUSDT
                hiddenInput.value = 'futures:BTCUSDT';
                marketState.symbol = 'BTCUSDT';
                marketState.market = 'futures';
                updateSelectedSymbolDisplay('BTCUSDT', 'futures');
                
                console.log(`Loaded ${data.futuresCount} futures + ${data.spotCount} spot symbols`);
                
                // Initialize search functionality
                initSymbolSearch();
                
                // Auto-connect to market data after symbols are loaded
                autoConnectWebSocket();
            } else {
                // No symbols loaded - check for errors
                const errorMsg = data.futures_error || data.spot_error || 'No symbols returned';
                console.warn('Symbols API issue:', errorMsg, data);
                throw new Error(`No symbols loaded: ${errorMsg}`);
            }
        } else {
            console.warn('Symbols API response not OK:', response.status);
            throw new Error(`Symbols API response not OK: ${response.status}`);
        }
        
    } catch (error) {
        console.error('Failed to load symbols:', error);
        // Fallback to basic symbols
        allSymbols.futures = [
            { symbol: 'BTCUSDT', baseAsset: 'BTC', quoteAsset: 'USDT', market: 'futures' },
            { symbol: 'ETHUSDT', baseAsset: 'ETH', quoteAsset: 'USDT', market: 'futures' }
        ];
        allSymbols.spot = [
            { symbol: 'BTCUSDT', baseAsset: 'BTC', quoteAsset: 'USDT', market: 'spot' },
            { symbol: 'ETHUSDT', baseAsset: 'ETH', quoteAsset: 'USDT', market: 'spot' }
        ];
        
        renderSymbolResults('');
        initSymbolSearch();
        
        marketState.market = 'futures';
        marketState.symbol = 'BTCUSDT';
        updateSelectedSymbolDisplay('BTCUSDT', 'futures');
        
        // Auto-connect even with fallback symbols
        autoConnectWebSocket();
    }
}

/**
 * Initialize symbol search functionality
 */
function initSymbolSearch() {
    const trigger = document.getElementById('symbol-search-trigger');
    const dropdown = document.getElementById('symbol-search-dropdown');
    const searchInput = document.getElementById('symbol-search-input');
    
    if (!trigger || !dropdown || !searchInput) return;
    
    // Toggle dropdown on trigger click
    trigger.addEventListener('click', (e) => {
        e.stopPropagation();
        const isOpen = dropdown.classList.contains('show');
        
        if (isOpen) {
            closeSymbolDropdown();
        } else {
            openSymbolDropdown();
        }
    });
    
    // Filter symbols on search input
    searchInput.addEventListener('input', (e) => {
        renderSymbolResults(e.target.value);
    });
    
    // Prevent dropdown close when clicking inside
    dropdown.addEventListener('click', (e) => {
        e.stopPropagation();
    });
    
    // Close dropdown when clicking outside
    document.addEventListener('click', (e) => {
        if (!trigger.contains(e.target) && !dropdown.contains(e.target)) {
            closeSymbolDropdown();
        }
    });
    
    // Keyboard navigation
    searchInput.addEventListener('keydown', (e) => {
        if (e.key === 'Escape') {
            closeSymbolDropdown();
        } else if (e.key === 'Enter') {
            const firstOption = dropdown.querySelector('.symbol-option');
            if (firstOption) {
                firstOption.click();
            }
        }
    });
}

/**
 * Open the symbol dropdown
 */
function openSymbolDropdown() {
    const trigger = document.getElementById('symbol-search-trigger');
    const dropdown = document.getElementById('symbol-search-dropdown');
    const searchInput = document.getElementById('symbol-search-input');
    
    trigger.classList.add('active');
    dropdown.classList.add('show');
    searchInput.value = '';
    searchInput.focus();
    renderSymbolResults('');
}

/**
 * Close the symbol dropdown
 */
function closeSymbolDropdown() {
    const trigger = document.getElementById('symbol-search-trigger');
    const dropdown = document.getElementById('symbol-search-dropdown');
    
    trigger.classList.remove('active');
    dropdown.classList.remove('show');
}

/**
 * Render symbol results based on search query
 */
function renderSymbolResults(query) {
    const resultsContainer = document.getElementById('symbol-search-results');
    if (!resultsContainer) return;
    
    const normalizedQuery = query.toLowerCase().trim();
    
    // Filter symbols
    const filteredFutures = allSymbols.futures.filter(s => 
        s.symbol.toLowerCase().includes(normalizedQuery) ||
        s.baseAsset.toLowerCase().includes(normalizedQuery)
    );
    
    const filteredSpot = allSymbols.spot.filter(s => 
        s.symbol.toLowerCase().includes(normalizedQuery) ||
        s.baseAsset.toLowerCase().includes(normalizedQuery)
    );
    
    // Build HTML
    let html = '';
    
    if (filteredFutures.length === 0 && filteredSpot.length === 0) {
        html = '<div class="symbol-no-results">No symbols found</div>';
    } else {
        // Futures section
        if (filteredFutures.length > 0) {
            html += '<div class="symbol-group-header">⚡ Futures</div>';
            // Limit display to first 50 for performance, but show all if searching
            const displayFutures = normalizedQuery ? filteredFutures.slice(0, 100) : filteredFutures.slice(0, 50);
            displayFutures.forEach(s => {
                const isSelected = marketState.symbol === s.symbol && marketState.market === 'futures';
                html += `
                    <div class="symbol-option ${isSelected ? 'selected' : ''}" 
                         data-value="futures:${s.symbol}" 
                         data-symbol="${s.symbol}" 
                         data-market="futures"
                         onclick="selectSymbol('${s.symbol}', 'futures')">
                        <span class="symbol-name">${s.symbol}</span>
                        <span class="symbol-market futures">Futures</span>
                    </div>
                `;
            });
            if (filteredFutures.length > displayFutures.length) {
                html += `<div class="symbol-no-results" style="font-size: 0.8rem;">+${filteredFutures.length - displayFutures.length} more. Type to search...</div>`;
            }
        }
        
        // Spot section
        if (filteredSpot.length > 0) {
            html += '<div class="symbol-group-header">💰 Spot</div>';
            const displaySpot = normalizedQuery ? filteredSpot.slice(0, 100) : filteredSpot.slice(0, 50);
            displaySpot.forEach(s => {
                const isSelected = marketState.symbol === s.symbol && marketState.market === 'spot';
                html += `
                    <div class="symbol-option ${isSelected ? 'selected' : ''}" 
                         data-value="spot:${s.symbol}" 
                         data-symbol="${s.symbol}" 
                         data-market="spot"
                         onclick="selectSymbol('${s.symbol}', 'spot')">
                        <span class="symbol-name">${s.symbol}</span>
                        <span class="symbol-market spot">Spot</span>
                    </div>
                `;
            });
            if (filteredSpot.length > displaySpot.length) {
                html += `<div class="symbol-no-results" style="font-size: 0.8rem;">+${filteredSpot.length - displaySpot.length} more. Type to search...</div>`;
            }
        }
    }
    
    resultsContainer.innerHTML = html;
}

/**
 * Select a symbol from the dropdown
 */
function selectSymbol(symbol, market) {
    const hiddenInput = document.getElementById('live-market-symbol');
    
    // Update hidden input
    hiddenInput.value = `${market}:${symbol}`;
    
    // Update display
    updateSelectedSymbolDisplay(symbol, market);
    
    // Close dropdown
    closeSymbolDropdown();
    
    // Trigger symbol change
    changeMarketSymbol(`${market}:${symbol}`);
}

/**
 * Update the selected symbol display
 */
function updateSelectedSymbolDisplay(symbol, market) {
    const display = document.getElementById('selected-symbol-display');
    if (display) {
        display.innerHTML = `<span>${symbol}</span> <small style="color: ${market === 'futures' ? 'var(--warning)' : 'var(--success)'}; margin-left: 5px;">${market === 'futures' ? '⚡' : '💰'}</small>`;
    }
}

/**
 * Convert proxy format from host:port:user:pass to http://user:pass@host:port
 */
function convertProxyFormat(proxy) {
    if (!proxy) return '';
    
    // Already in URL format
    if (proxy.startsWith('http://') || proxy.startsWith('https://') || proxy.startsWith('socks')) {
        return proxy;
    }
    
    // Parse host:port:user:pass format
    const parts = proxy.split(':');
    if (parts.length === 4) {
        const [host, port, user, pass] = parts;
        return `http://${user}:${pass}@${host}:${port}`;
    } else if (parts.length === 2) {
        // Just host:port without auth
        const [host, port] = parts;
        return `http://${host}:${port}`;
    }
    
    // Return as-is if format not recognized
    return proxy;
}

/**
 * Convert proxy from URL format back to host:port:user:pass for display
 */
function convertProxyToSimpleFormat(proxyUrl) {
    if (!proxyUrl) return '';
    
    // Already in simple format
    if (!proxyUrl.startsWith('http://') && !proxyUrl.startsWith('https://')) {
        return proxyUrl;
    }
    
    try {
        // Parse http://user:pass@host:port
        const match = proxyUrl.match(/^https?:\/\/(?:([^:]+):([^@]+)@)?([^:]+):(\d+)/);
        if (match) {
            const [, user, pass, host, port] = match;
            if (user && pass) {
                return `${host}:${port}:${user}:${pass}`;
            } else {
                return `${host}:${port}`;
            }
        }
    } catch (e) {
        console.error('Failed to parse proxy URL:', e);
    }
    
    return proxyUrl;
}

/**
 * Save proxy configuration to backend
 */
async function saveProxyConfig() {
    // Convert from simple format to URL format
    const httpProxy = convertProxyFormat(document.getElementById('http-proxy').value.trim());
    const httpsProxy = convertProxyFormat(document.getElementById('https-proxy').value.trim());
    const socksProxy = document.getElementById('socks-proxy').value.trim();
    
    const config = {
        enabled: document.getElementById('proxy-enabled').checked,
        http_proxy: httpProxy,
        https_proxy: httpsProxy,
        socks_proxy: socksProxy,
    };
    
    try {
        const response = await fetch(`${API_BASE}/api/proxy/config`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(config)
        });
        
        if (response.ok) {
            showToast('Proxy settings saved', 'success');
            
            // Update dashboard mode selector
            const wsModeSelect = document.getElementById('ws-mode-select');
            if (wsModeSelect) {
                wsModeSelect.value = config.enabled ? 'proxy' : 'direct';
                marketState.connectionMode = config.enabled ? 'proxy' : 'direct';
            }
        } else {
            showToast('Failed to save proxy settings', 'error');
        }
    } catch (error) {
        console.error('Failed to save proxy config:', error);
        showToast('Failed to save proxy settings', 'error');
    }
}

/**
 * Test proxy connection
 */
async function testProxyConnection() {
    const resultEl = document.getElementById('proxy-test-result');
    resultEl.innerHTML = '<i class="fas fa-spinner fa-spin"></i> Testing...';
    resultEl.className = 'proxy-test-result testing';
    
    // First save the config
    await saveProxyConfig();
    
    try {
        const response = await fetch(`${API_BASE}/api/proxy/test`);
        const result = await response.json();
        
        if (result.status === 'success') {
            resultEl.innerHTML = '<i class="fas fa-check-circle"></i> Connected!';
            resultEl.className = 'proxy-test-result success';
            showToast('Proxy connection successful!', 'success');
        } else {
            resultEl.innerHTML = `<i class="fas fa-times-circle"></i> ${result.message}`;
            resultEl.className = 'proxy-test-result error';
            showToast(`Proxy test failed: ${result.message}`, 'error');
        }
    } catch (error) {
        resultEl.innerHTML = '<i class="fas fa-times-circle"></i> Connection failed';
        resultEl.className = 'proxy-test-result error';
        showToast('Failed to test proxy connection', 'error');
    }
}

// ========================
// Theme
// ========================

function applyTheme(theme) {
    appState.theme = theme;
    
    if (theme === 'auto') {
        const prefersDark = window.matchMedia('(prefers-color-scheme: dark)').matches;
        document.documentElement.setAttribute('data-theme', prefersDark ? 'dark' : 'light');
    } else {
        document.documentElement.setAttribute('data-theme', theme);
    }
    
    localStorage.setItem('quanttrader_theme', theme);
}

// ========================
// Modal
// ========================

function openModal(title, content, footer = '') {
    const modal = document.getElementById('modal');
    document.getElementById('modal-title').textContent = title;
    document.getElementById('modal-body').innerHTML = content;
    document.getElementById('modal-footer').innerHTML = footer;
    modal.classList.add('active');
}

function closeModal() {
    document.getElementById('modal').classList.remove('active');
}

// ========================
// Toast Notifications
// ========================

function showToast(message, type = 'info') {
    const container = document.getElementById('toast-container');
    
    const icons = {
        success: 'fa-check-circle',
        error: 'fa-times-circle',
        warning: 'fa-exclamation-triangle',
        info: 'fa-info-circle',
    };
    
    const toast = document.createElement('div');
    toast.className = `toast ${type}`;
    toast.innerHTML = `
        <i class="fas ${icons[type]}"></i>
        <span class="toast-message">${message}</span>
        <button class="toast-close" onclick="this.parentElement.remove()">
            <i class="fas fa-times"></i>
        </button>
    `;
    
    container.appendChild(toast);
    
    // Auto remove after 5 seconds
    setTimeout(() => {
        toast.style.animation = 'toastSlideIn 0.3s ease reverse';
        setTimeout(() => toast.remove(), 300);
    }, 5000);
}

// ========================
// Utility Functions
// ========================

function formatDuration(seconds) {
    if (!seconds || seconds === 0) return '0s';
    seconds = Math.round(seconds);
    if (seconds < 60) return `${seconds}s`;
    if (seconds < 3600) return `${Math.floor(seconds / 60)}m ${seconds % 60}s`;
    return `${Math.floor(seconds / 3600)}h ${Math.floor((seconds % 3600) / 60)}m`;
}

function formatTimestamp(timestamp) {
    if (!timestamp) return 'N/A';
    // Handle Unix timestamp (seconds or milliseconds)
    if (typeof timestamp === 'number') {
        // If timestamp is in seconds (less than year 3000 in ms)
        if (timestamp < 100000000000) {
            timestamp = timestamp * 1000;
        }
        return new Date(timestamp).toLocaleString();
    }
    // Handle ISO string
    return new Date(timestamp).toLocaleString();
}

function formatParamName(name) {
    return name.replace(/_/g, ' ')
        .replace(/\b\w/g, c => c.toUpperCase());
}

function resetForm() {
    document.getElementById('backtest-form').reset();
    initSliderSync();
    showToast('Form reset to defaults', 'info');
}

function saveConfig() {
    const form = document.getElementById('backtest-form');
    const formData = new FormData(form);
    const config = Object.fromEntries(formData.entries());
    
    const name = prompt('Enter configuration name:', 'my_config');
    if (name) {
        localStorage.setItem(`config_${name}`, JSON.stringify(config));
        showToast(`Configuration "${name}" saved!`, 'success');
    }
}

function loadConfig() {
    const configs = [];
    for (let i = 0; i < localStorage.length; i++) {
        const key = localStorage.key(i);
        if (key.startsWith('config_')) {
            configs.push(key.replace('config_', ''));
        }
    }
    
    if (configs.length === 0) {
        showToast('No saved configurations found', 'warning');
        return;
    }
    
    const content = `
        <select id="config-select" class="form-control">
            ${configs.map(c => `<option value="${c}">${c}</option>`).join('')}
        </select>
    `;
    
    const footer = `
        <button class="btn btn-outline" onclick="closeModal()">Cancel</button>
        <button class="btn btn-primary" onclick="applyConfig()">Load</button>
    `;
    
    openModal('Load Configuration', content, footer);
}

function applyConfig() {
    const select = document.getElementById('config-select');
    const name = select.value;
    const config = JSON.parse(localStorage.getItem(`config_${name}`));
    
    if (config) {
        const form = document.getElementById('backtest-form');
        Object.entries(config).forEach(([key, value]) => {
            const input = form.querySelector(`[name="${key}"]`);
            if (input) {
                if (input.type === 'checkbox') {
                    input.checked = value === 'on';
                } else if (input.type === 'radio') {
                    const radio = form.querySelector(`[name="${key}"][value="${value}"]`);
                    if (radio) radio.checked = true;
                } else {
                    input.value = value;
                }
            }
        });
        
        initSliderSync();
        closeModal();
        showToast(`Configuration "${name}" loaded!`, 'success');
    }
}

function showOptimizationProgress() {
    // Show progress card, keep results card visible
    const progressCard = document.getElementById('optimization-progress-card');
    const resultsContainer = document.getElementById('optimization-results');
    
    if (progressCard) {
        progressCard.style.display = 'block';
    }
    
    // Reset progress UI
    document.getElementById('opt-current-trial').textContent = '0';
    document.getElementById('opt-total-trials').textContent = '0';
    document.getElementById('opt-best-objective').textContent = '-';
    document.getElementById('opt-elapsed-time').textContent = '0:00';
    document.getElementById('opt-progress-bar').style.width = '0%';
    document.getElementById('opt-progress-pct').textContent = '0';
    
    // Clear and init log
    const logContainer = document.getElementById('optimization-log');
    logContainer.innerHTML = '';
    addOptimizationLog('Optimization started...', 'info');
    
    // Store start time
    appState.optimizationStartTime = Date.now();
    
    // Start elapsed time updater
    if (appState.elapsedTimeInterval) {
        clearInterval(appState.elapsedTimeInterval);
    }
    appState.elapsedTimeInterval = setInterval(updateElapsedTime, 1000);
    
    // Show loading state in results
    resultsContainer.innerHTML = `
        <div class="empty-state">
            <i class="fas fa-spinner fa-spin"></i>
            <h4>Optimization in Progress</h4>
            <p>Results will appear here when complete</p>
        </div>
    `;
}

function updateElapsedTime() {
    if (!appState.optimizationStartTime) return;
    
    const elapsed = Math.floor((Date.now() - appState.optimizationStartTime) / 1000);
    const minutes = Math.floor(elapsed / 60);
    const seconds = elapsed % 60;
    const elapsedStr = `${minutes}:${seconds.toString().padStart(2, '0')}`;
    
    const elapsedEl = document.getElementById('opt-elapsed-time');
    if (elapsedEl) {
        elapsedEl.textContent = elapsedStr;
    }
}

function updateOptimizationProgress(progressData) {
    // progressData can be a number (percentage) or an object with details
    if (typeof progressData === 'number') {
        const progressBar = document.getElementById('opt-progress-bar');
        const progressPct = document.getElementById('opt-progress-pct');
        if (progressBar) progressBar.style.width = `${progressData}%`;
        if (progressPct) progressPct.textContent = progressData.toFixed(0);
    } else if (typeof progressData === 'object') {
        // Update with detailed progress info
        const { current_trial, total_trials, best_objective, progress_pct, message } = progressData;
        
        if (current_trial !== undefined) {
            document.getElementById('opt-current-trial').textContent = current_trial;
        }
        if (total_trials !== undefined) {
            document.getElementById('opt-total-trials').textContent = total_trials;
        }
        if (best_objective !== undefined) {
            const objStr = typeof best_objective === 'number' ? best_objective.toFixed(4) : best_objective;
            document.getElementById('opt-best-objective').textContent = objStr;
        }
        if (progress_pct !== undefined) {
            document.getElementById('opt-progress-bar').style.width = `${progress_pct}%`;
            document.getElementById('opt-progress-pct').textContent = progress_pct.toFixed(0);
        }
        if (message) {
            addOptimizationLog(message, 'trial');
        }
    }
}

// Track last optimization log message to prevent duplicates
let lastOptimizationLogMessage = '';

function addOptimizationLog(message, type = 'info') {
    const logContainer = document.getElementById('optimization-log');
    if (!logContainer) return;
    
    // Skip duplicate messages (except for important types)
    if (type === 'trial' && message === lastOptimizationLogMessage) {
        return;
    }
    lastOptimizationLogMessage = message;
    
    const timestamp = new Date().toLocaleTimeString('en-US', { hour12: false });
    
    const entry = document.createElement('div');
    entry.className = `log-entry ${type}`;
    entry.innerHTML = `<span class="timestamp">[${timestamp}]</span> ${message}`;
    
    logContainer.appendChild(entry);
    
    // Auto-scroll to bottom
    logContainer.scrollTop = logContainer.scrollHeight;
}

function clearOptimizationLog() {
    const logContainer = document.getElementById('optimization-log');
    if (logContainer) {
        logContainer.innerHTML = '<div class="log-entry info">Log cleared</div>';
    }
    // Reset duplicate message tracker
    lastOptimizationLogMessage = '';
}

function hideOptimizationProgress(status = 'completed') {
    // Stop elapsed time updater
    if (appState.elapsedTimeInterval) {
        clearInterval(appState.elapsedTimeInterval);
        appState.elapsedTimeInterval = null;
    }
    
    // Clear polling interval
    if (appState.optimizationPollInterval) {
        clearInterval(appState.optimizationPollInterval);
        appState.optimizationPollInterval = null;
    }
    
    // Update status
    const stopBtn = document.getElementById('stop-optimization-btn');
    
    if (stopBtn) {
        stopBtn.style.display = 'none';
    }
    
    if (status === 'completed') {
        addOptimizationLog('Optimization completed successfully!', 'success');
    } else if (status === 'failed') {
        addOptimizationLog('Optimization failed!', 'error');
    } else if (status === 'stopped') {
        addOptimizationLog('Optimization stopped by user.', 'warning');
    }
    
    // Reset run button
    const runBtn = document.getElementById('run-optimization-btn');
    if (runBtn) {
        runBtn.disabled = false;
        runBtn.innerHTML = '<i class="fas fa-play"></i> Run';
    }
    
    // Keep progress card visible for a moment, then hide
    setTimeout(() => {
        const progressCard = document.getElementById('optimization-progress-card');
        if (progressCard) {
            progressCard.style.display = 'none';
        }
    }, 2000);
}

/**
 * Stop the running optimization
 */
async function stopOptimization() {
    if (!appState.optimizationTask) {
        showToast('No optimization running', 'warning');
        return;
    }
    
    const stopBtn = document.getElementById('stop-optimization-btn');
    if (stopBtn) {
        stopBtn.disabled = true;
        stopBtn.innerHTML = '<i class="fas fa-spinner fa-spin"></i> Stopping...';
    }
    
    addOptimizationLog('Stopping optimization...', 'warning');
    
    try {
        const apiBase = appState.settings.apiHost || window.location.origin;
        const response = await fetch(`${apiBase}/api/optimization/cancel/${appState.optimizationTask}`, {
            method: 'POST'
        });
        
        if (response.ok) {
            hideOptimizationProgress('stopped');
            showToast('Optimization stopped', 'info');
        } else {
            throw new Error('Failed to stop optimization');
        }
    } catch (error) {
        console.error('Error stopping optimization:', error);
        addOptimizationLog('Failed to stop: ' + error.message, 'error');
        
        // Still try to clean up locally
        hideOptimizationProgress('stopped');
    }
    
    appState.optimizationTask = null;
}

/**
 * Reset optimization form to default values
 */
function resetOptForm() {
    const form = document.getElementById('optimization-form');
    if (!form) return;
    
    // Reset form to default values
    form.reset();
    
    // Re-check default checkboxes for parameters
    const defaultParams = ['target_rr_ratio', 'static_stop_loss_pct', 'static_take_profit_pct'];
    form.querySelectorAll('input[name="optimize_params"]').forEach(checkbox => {
        checkbox.checked = defaultParams.includes(checkbox.value);
    });
    
    // Reset specific default values that might not be restored by form.reset()
    const defaults = {
        'opt_iterations': 50,
        'opt_population': 20,
        'opt_method': 'bayesian',
        'opt_metric': 'sharpe_ratio',
        'wf_folds': 3,
        'wf_train_ratio': 0.7
    };
    
    Object.entries(defaults).forEach(([id, value]) => {
        const element = document.getElementById(id);
        if (element) element.value = value;
    });
    
    showToast('Form reset to defaults', 'info');
}

function exportTrades() {
    showToast('Exporting trades...', 'info');
    // Implementation depends on current results
}

function refreshResults() {
    loadResultsList();
    showToast('Results refreshed', 'info');
}

function scanData() {
    showToast('Scanning for data files...', 'info');
    loadDataOverview();
}

function downloadSelectedFiles() {
    if (!window.selectedDataFiles || window.selectedDataFiles.size === 0) {
        showToast('Please select at least one file to download', 'warning');
        return;
    }
    
    // Get selected file info from the global selection
    const selectedFiles = window.allDataFiles?.filter(f => 
        window.selectedDataFiles.has(f.path || f.name)
    ) || [];
    
    if (selectedFiles.length === 0) {
        showToast('No valid files selected', 'warning');
        return;
    }
    
    // Download files using fetch + blob approach
    showToast(`Downloading ${selectedFiles.length} file(s)...`, 'info');
    
    async function downloadFile(file) {
        const typeMap = {
            'Backtesting': 'backtesting_sets',
            'Orderbook': 'orderbook',
            'Trades': 'trades'
        };
        const category = typeMap[file.type] || 'backtesting_sets';
        const downloadUrl = `${api.baseUrl}/api/data/download?path=${encodeURIComponent(file.path)}&category=${encodeURIComponent(category)}`;
        
        try {
            const response = await fetch(downloadUrl);
            if (!response.ok) throw new Error('Download failed: ' + response.status);
            
            const blob = await response.blob();
            if (blob.size === 0) {
                throw new Error('Empty file received');
            }
            
            const url = window.URL.createObjectURL(blob);
            const a = document.createElement('a');
            a.style.display = 'none';
            a.href = url;
            a.download = file.name;
            document.body.appendChild(a);
            a.click();
            
            setTimeout(() => {
                window.URL.revokeObjectURL(url);
                if (a.parentNode) {
                    document.body.removeChild(a);
                }
            }, 1000);
            
            return true;
        } catch (error) {
            showToast(`Failed to download ${file.name}: ${error.message}`, 'danger');
            return false;
        }
    }
    
    // Download files sequentially
    (async () => {
        let successCount = 0;
        for (const file of selectedFiles) {
            const success = await downloadFile(file);
            if (success) successCount++;
            await new Promise(resolve => setTimeout(resolve, 1000));
        }
        if (successCount > 0) {
            showToast(`${successCount} file(s) downloaded`, 'success');
        }
    })();
}

function viewFileInfo(filename) {
    openModal('Data File Details', '<div style="text-align: center; padding: 40px; overflow: hidden;"><i class="fas fa-spinner fa-spin" style="font-size: 1.5rem; margin-bottom: 10px; display: block; color: var(--primary);"></i> Loading file information...</div>');
    
    // Determine category from filename or stored data
    let category = 'backtesting_sets';
    if (window.allDataFiles) {
        const file = window.allDataFiles.find(f => f.path === filename || f.name === filename);
        if (file) {
            const typeMap = {
                'Backtesting': 'backtesting_sets',
                'Orderbook': 'orderbook',
                'Trades': 'trades'
            };
            category = typeMap[file.type] || 'backtesting_sets';
        }
    }
    
    // Fetch file info from API
    fetch(`${api.baseUrl}/api/data/file-info?path=${encodeURIComponent(filename)}&category=${encodeURIComponent(category)}`)
        .then(response => {
            if (!response.ok) throw new Error('Failed to load file info');
            return response.json();
        })
        .then(info => {
            let html = '<div class="file-info-details">';
            
            // Basic info
            html += '<div class="file-info-section">';
            html += '<h4><i class="fas fa-info-circle"></i> Basic Information</h4>';
            html += '<table class="file-info-table">';
            html += `<tr><td>Name:</td><td>${info.name}</td></tr>`;
            html += `<tr><td>Category:</td><td>${info.category}</td></tr>`;
            if (info.exchange) html += `<tr><td>Exchange:</td><td>${info.exchange}</td></tr>`;
            if (info.market) html += `<tr><td>Market:</td><td>${info.market}</td></tr>`;
            if (info.symbol) html += `<tr><td>Symbol:</td><td>${info.symbol}</td></tr>`;
            html += `<tr><td>Size:</td><td>${info.size}</td></tr>`;
            html += `<tr><td>Format:</td><td>${info.extension}</td></tr>`;
            if (info.records) html += `<tr><td>Records:</td><td>${info.records.toLocaleString()}</td></tr>`;
            html += '</table>';
            
            // Add dataset switcher if multiple datasets exist
            if (info.all_datasets && info.all_datasets.length > 1) {
                html += '<div class="dataset-switcher" style="margin-top: 10px;">';
                html += '<label style="font-size: 0.85rem; color: var(--text-muted);">Switch dataset: </label>';
                info.all_datasets.forEach(ds => {
                    const isActive = ds === info.dataset_used;
                    html += `<button class="btn btn-sm ${isActive ? 'btn-primary' : 'btn-outline'}" 
                        onclick="viewFileInfoDataset('${filename}', '${category}', '${ds}')" 
                        style="margin-left: 5px;">${ds}</button>`;
                });
                html += '</div>';
            }
            html += '</div>';
            
            // Date range
            if (info.date_range) {
                html += '<div class="file-info-section">';
                html += '<h4><i class="fas fa-calendar"></i> Date Range</h4>';
                html += '<table class="file-info-table">';
                html += `<tr><td>Start:</td><td>${info.date_range.start}</td></tr>`;
                html += `<tr><td>End:</td><td>${info.date_range.end}</td></tr>`;
                html += '</table></div>';
            }
            
            // Data Table Section
            if (info.preview && info.preview.length > 0) {
                html += '<div class="file-info-section file-data-section">';
                html += `<h4><i class="fas fa-table"></i> Data (${info.preview.length} of ${info.records?.toLocaleString() || '?'} rows)</h4>`;
                html += '<div class="file-data-table-wrapper">';
                html += '<table class="file-data-table">';
                html += '<thead><tr>';
                const columnNames = Object.keys(info.preview[0]);
                columnNames.forEach(key => {
                    html += `<th>${key}</th>`;
                });
                html += '</tr></thead><tbody>';
                info.preview.forEach(row => {
                    html += '<tr>';
                    columnNames.forEach(key => {
                        let val = row[key];
                        let displayVal = val;
                        // Don't format IDs, timestamps, or other large integers with commas
                        const noFormatColumns = ['timestamp', 'time', 'local_timestamp', 'id', 'order_id', 'trade_id', 'first_update_id', 'last_update_id', 'agg_trade_id'];
                        if (typeof val === 'number') {
                            if (noFormatColumns.includes(key.toLowerCase()) || val > 1000000000) {
                                // Large numbers (likely timestamps or IDs) - no formatting
                                displayVal = val.toString();
                            } else {
                                displayVal = val.toLocaleString(undefined, {maximumFractionDigits: 8});
                            }
                        } else if (val === null || val === undefined) {
                            displayVal = '-';
                        }
                        html += `<td title="${displayVal}">${displayVal}</td>`;
                    });
                    html += '</tr>';
                });
                html += '</tbody></table></div></div>';
            } else if (info.records === null || info.records === 0) {
                html += '<div class="file-info-section">';
                html += '<h4><i class="fas fa-table"></i> Data Preview</h4>';
                html += '<p style="color: var(--text-muted);">No data could be loaded from this file.</p>';
                if (info.read_error) {
                    html += `<p style="color: var(--warning); font-size: 0.85rem;"><i class="fas fa-exclamation-circle"></i> ${info.read_error}</p>`;
                }
                if (info.datasets && info.datasets.length > 0) {
                    html += `<p style="font-size: 0.85rem;">Datasets found: ${info.datasets.join(', ')}</p>`;
                }
                html += '</div>';
            }
            
            // Error
            if (info.error) {
                html += '<div class="file-info-section file-info-error">';
                html += `<h4><i class="fas fa-exclamation-triangle"></i> Error</h4>`;
                html += `<p>${info.error}</p></div>`;
            }
            
            html += '</div>';
            
            // Update modal content
            const modalBody = document.querySelector('.modal-content .modal-body');
            if (modalBody) {
                modalBody.innerHTML = html;
            }
        })
        .catch(error => {
            const modalBody = document.querySelector('.modal-content .modal-body');
            if (modalBody) {
                modalBody.innerHTML = `
                    <div class="file-info-error">
                        <i class="fas fa-exclamation-triangle"></i>
                        <p>Failed to load file information: ${error.message}</p>
                    </div>
                `;
            }
        });
}

function viewFileInfoDataset(filename, category, dataset) {
    // Only update the data table section, keep other content
    const dataSection = document.querySelector('.file-data-section');
    const dateRangeSection = document.querySelectorAll('.file-info-section')[1]; // Date range is second section
    
    // Update button states immediately
    const buttons = document.querySelectorAll('.dataset-switcher .btn');
    buttons.forEach(btn => {
        if (btn.textContent.trim() === dataset) {
            btn.classList.remove('btn-outline');
            btn.classList.add('btn-primary');
        } else {
            btn.classList.remove('btn-primary');
            btn.classList.add('btn-outline');
        }
    });
    
    // Show loading in data section
    if (dataSection) {
        dataSection.innerHTML = `
            <h4><i class="fas fa-table"></i> Data</h4>
            <p style="text-align: center; padding: 20px;"><i class="fas fa-spinner fa-spin" style="color: var(--primary);"></i> Loading ${dataset} data...</p>
        `;
    }
    
    // Fetch file info with specific dataset
    fetch(`${api.baseUrl}/api/data/file-info?path=${encodeURIComponent(filename)}&category=${encodeURIComponent(category)}&dataset=${encodeURIComponent(dataset)}`)
        .then(response => {
            if (!response.ok) throw new Error('Failed to load file info');
            return response.json();
        })
        .then(info => {
            // Update records count in basic info
            const recordsRow = document.querySelector('.file-info-table tr:last-child td:last-child');
            if (recordsRow && info.records) {
                recordsRow.textContent = info.records.toLocaleString();
            }
            
            // Update date range section
            if (dateRangeSection && info.date_range) {
                dateRangeSection.innerHTML = `
                    <h4><i class="fas fa-calendar"></i> Date Range</h4>
                    <table class="file-info-table">
                        <tr><td>Start:</td><td>${info.date_range.start}</td></tr>
                        <tr><td>End:</td><td>${info.date_range.end}</td></tr>
                    </table>
                `;
            }
            
            // Update data table section
            if (dataSection) {
                if (info.preview && info.preview.length > 0) {
                    let html = `<h4><i class="fas fa-table"></i> Data (${info.preview.length} of ${info.records?.toLocaleString() || '?'} rows)</h4>`;
                    html += '<div class="file-data-table-wrapper">';
                    html += '<table class="file-data-table">';
                    html += '<thead><tr>';
                    const columnNames = Object.keys(info.preview[0]);
                    columnNames.forEach(key => {
                        html += `<th>${key}</th>`;
                    });
                    html += '</tr></thead><tbody>';
                    info.preview.forEach(row => {
                        html += '<tr>';
                        columnNames.forEach(key => {
                            let val = row[key];
                            let displayVal = val;
                            const noFormatColumns = ['timestamp', 'time', 'local_timestamp', 'id', 'order_id', 'trade_id', 'first_update_id', 'last_update_id', 'agg_trade_id'];
                            if (typeof val === 'number') {
                                if (noFormatColumns.includes(key.toLowerCase()) || val > 1000000000) {
                                    displayVal = val.toString();
                                } else {
                                    displayVal = val.toLocaleString(undefined, {maximumFractionDigits: 8});
                                }
                            } else if (val === null || val === undefined) {
                                displayVal = '-';
                            }
                            html += `<td title="${displayVal}">${displayVal}</td>`;
                        });
                        html += '</tr>';
                    });
                    html += '</tbody></table></div>';
                    dataSection.innerHTML = html;
                } else {
                    dataSection.innerHTML = `
                        <h4><i class="fas fa-table"></i> Data</h4>
                        <p style="color: var(--text-muted); text-align: center; padding: 20px;">No data available for this dataset.</p>
                    `;
                }
            }
        })
        .catch(error => {
            if (dataSection) {
                dataSection.innerHTML = `
                    <h4><i class="fas fa-table"></i> Data</h4>
                    <p style="color: var(--danger); text-align: center; padding: 20px;">
                        <i class="fas fa-exclamation-triangle"></i> Failed to load: ${error.message}
                    </p>
                `;
            }
        });
}

function applyBestParams() {
    showToast('Best parameters applied to backtest form!', 'success');
    navigateTo('backtest');
}

function exportOptimizationResults() {
    showToast('Exporting optimization results...', 'info');
}

// ========================
// Market Data & WebSocket
// ========================

// Market data state
const marketState = {
    symbol: 'BTCUSDT',
    market: 'futures', // 'futures' or 'spot'
    ws: null,
    connected: false,
    connectionMode: 'direct', // 'direct' or 'proxy'
    isSymbolSwitching: false, // Flag to ignore messages during symbol switch
    connectionNotificationShown: false, // Flag to show connection toast only once
    trades: [],
    tradesDisplayLimit: 30, // Initial display limit
    tradesStorageLimit: 500, // Max trades to keep in memory
    isLoadingMoreTrades: false, // Prevent multiple scroll triggers
    orderbook: { bids: [], asks: [] },
    indicators: {},
    lastUpdate: null,
    tradesPerMinute: 0,
    buyVolume: 0,
    sellVolume: 0,
    // Signal chart data
    signalChart: null,
    signalLineSeries: null,
    signalMarkerSeries: null,
    priceHistory: [], // {time, price}
    signalPoints: [], // All signal points for line chart
    signalMarkers: [], // {time, position, color, shape, text}
    signalHistory: [], // Complete signal data with all calculations {time, price, signal, ...apiResult}
    lastSignal: null, // 'BUY', 'SELL', 'NEUTRAL', or null
    lastDirectionalSignal: null, // Last BUY or SELL signal (for marker tracking)
    canPlotSameDirection: false, // Only allow 2nd same-direction after a direction change
    signalThreshold: 0.6, // Threshold for generating signals
    signalChartPeriod: 5, // Time period in minutes for signal chart display (0 = all)
    allSignalPoints: [], // All signal points stored (not filtered)
    allSignalMarkers: [], // All signal markers stored (not filtered)
    allSignalHistory: [], // All signal history stored (not filtered)
    connectionAttemptMode: 'direct', // Track which mode we're trying
    autoConnectRetried: false, // Track if we've already retried with proxy
    disconnectToastShown: false, // Prevent duplicate disconnect toasts
    indicatorInterval: null, // Interval for indicator calculation
    klineUpdateInterval: null, // Interval for kline chart auto-update
};

// ========================
// Chart Data Persistence (localStorage)
// ========================

const CHART_STORAGE_KEYS = {
    signalPoints: 'qt_signalPoints',
    signalMarkers: 'qt_signalMarkers',
    signalHistory: 'qt_signalHistory',
    lastSymbol: 'qt_lastSymbol',
};

/**
 * Save chart data to localStorage
 */
function saveChartData() {
    try {
        // Save signal chart data (use allSignalPoints for persistence)
        const allPoints = marketState.allSignalPoints || marketState.signalPoints || [];
        if (allPoints.length > 0) {
            // Keep last 2000 points to avoid localStorage limits
            const pointsToSave = allPoints.slice(-2000);
            localStorage.setItem(CHART_STORAGE_KEYS.signalPoints, JSON.stringify(pointsToSave));
        }
        const allMarkers = marketState.allSignalMarkers || marketState.signalMarkers || [];
        if (allMarkers.length > 0) {
            localStorage.setItem(CHART_STORAGE_KEYS.signalMarkers, JSON.stringify(allMarkers));
        }
        
        // Save signal history with complete calculation data
        const allHistory = marketState.allSignalHistory || [];
        if (allHistory.length > 0) {
            // Keep last 2000 entries to avoid localStorage limits
            const historyToSave = allHistory.slice(-2000);
            localStorage.setItem(CHART_STORAGE_KEYS.signalHistory, JSON.stringify(historyToSave));
        }
        
        // Save current symbol for validation on load
        localStorage.setItem(CHART_STORAGE_KEYS.lastSymbol, marketState.symbol);
    } catch (e) {
        console.warn('[ChartPersistence] Failed to save chart data:', e);
    }
}

/**
 * Load chart data from localStorage
 */
function loadChartData() {
    try {
        const savedSymbol = localStorage.getItem(CHART_STORAGE_KEYS.lastSymbol);
        
        // Only load if same symbol (data wouldn't make sense across different symbols)
        if (savedSymbol && savedSymbol === marketState.symbol) {
            // Load signal chart data
            const savedPoints = localStorage.getItem(CHART_STORAGE_KEYS.signalPoints);
            if (savedPoints) {
                const points = JSON.parse(savedPoints);
                marketState.signalPoints = points;
                marketState.allSignalPoints = [...points]; // Also populate allSignalPoints
                console.log(`[ChartPersistence] Loaded ${marketState.signalPoints.length} signal points`);
            }
            
            const savedMarkers = localStorage.getItem(CHART_STORAGE_KEYS.signalMarkers);
            if (savedMarkers) {
                const markers = JSON.parse(savedMarkers);
                marketState.signalMarkers = markers;
                marketState.allSignalMarkers = [...markers]; // Also populate allSignalMarkers
                console.log(`[ChartPersistence] Loaded ${marketState.signalMarkers.length} signal markers`);
            }
            
            // Load signal history with complete calculation data
            const savedSignalHistory = localStorage.getItem(CHART_STORAGE_KEYS.signalHistory);
            if (savedSignalHistory) {
                const history = JSON.parse(savedSignalHistory);
                marketState.signalHistory = history;
                marketState.allSignalHistory = [...history];
                console.log(`[ChartPersistence] Loaded ${marketState.signalHistory.length} signal history entries`);
            }
            
        } else if (savedSymbol && savedSymbol !== marketState.symbol) {
            console.log(`[ChartPersistence] Symbol changed (${savedSymbol} -> ${marketState.symbol}), clearing saved data`);
            clearChartData();
        }
    } catch (e) {
        console.warn('[ChartPersistence] Failed to load chart data:', e);
    }
}

/**
 * Clear saved chart data from localStorage
 */
function clearChartData() {
    try {
        Object.values(CHART_STORAGE_KEYS).forEach(key => {
            localStorage.removeItem(key);
        });
        console.log('[ChartPersistence] Cleared saved chart data');
    } catch (e) {
        console.warn('[ChartPersistence] Failed to clear chart data:', e);
    }
}

/**
 * Restore chart data to the chart after initialization
 */
function restoreChartData() {
    // Restore signal chart
    if (marketState.signalLineSeries && marketState.allSignalPoints && marketState.allSignalPoints.length > 0) {
        // Apply time filter which will set the data based on selected period
        applySignalChartTimeFilter();
        marketState.signalChart.timeScale().scrollToRealTime();
        console.log('[ChartPersistence] Restored signal chart data');
    }
    
}

/**
 * Auto-connect to WebSocket - tries direct first, then falls back to proxy
 * For regions with IP blocking, set preferProxyMode = true
 */
const preferProxyMode = true; // Set to true for regions with Binance IP blocking

function autoConnectWebSocket() {
    console.log('[WebSocket] Auto-connecting to market data...');
    
    if (preferProxyMode) {
        // Skip direct mode, go straight to proxy for blocked regions
        marketState.connectionMode = 'proxy';
        marketState.autoConnectRetried = true; // Mark as already tried direct
        console.log('[WebSocket] Using proxy mode (preferProxyMode enabled)');
    } else {
        marketState.connectionMode = 'direct';
        marketState.autoConnectRetried = false;
    }
    
    connectWebSocket();
}

/**
 * Set WebSocket connection mode (internal use)
 */
function setWebSocketMode(mode) {
    marketState.connectionMode = mode;
    
    // If connected, reconnect with new mode
    if (marketState.connected) {
        disconnectWebSocket();
        setTimeout(() => connectWebSocket(), 500);
    }
}

/**
 * Change market symbol
 */
function changeMarketSymbol(value) {
    // Value format: "market:symbol" (e.g., "futures:BTCUSDT" or "spot:BTCUSDT")
    const [market, symbol] = value.includes(':') ? value.split(':') : ['futures', value];
    
    console.log(`[Symbol] Changing from ${marketState.symbol} to ${symbol} (${market})`);
    
    // Mark as switching to ignore any pending messages from old connection
    marketState.isSymbolSwitching = true;
    
    // Disconnect first if connected
    if (marketState.ws) {
        marketState.ws.close(1000, 'Symbol change');
        marketState.ws = null;
    }
    
    // Update symbol AFTER disconnecting
    marketState.market = market;
    marketState.symbol = symbol;
    
    // Reset all market data to prevent mixing old and new symbol data
    marketState.trades = [];
    marketState.orderbook = { bids: [], asks: [] };
    marketState.buyVolume = 0;
    marketState.sellVolume = 0;
    marketState.tradesDisplayLimit = 30; // Reset display limit
    marketState.autoConnectRetried = false; // Reset fallback flag for new symbol
    // Note: connectionMode will be set by autoConnectWebSocket based on preferProxyMode
    marketState.indicators = {};
    marketState.lastUpdate = null;
    marketState.connected = false;
    marketState.messageCount = 0; // Reset message counter for debugging
    
    // Reset signal chart
    resetSignalChart();
    
    // Clear displays (with null checks)
    const orderbookAsks = document.getElementById('orderbook-asks');
    const orderbookBids = document.getElementById('orderbook-bids');
    const tradesFeed = document.getElementById('trades-feed');
    if (orderbookAsks) orderbookAsks.innerHTML = '<div class="orderbook-empty">Waiting for data...</div>';
    if (orderbookBids) orderbookBids.innerHTML = '<div class="orderbook-empty">Waiting for data...</div>';
    if (tradesFeed) tradesFeed.innerHTML = '<div class="trades-empty">Waiting for trades...</div>';
    
    // Reset ticker display (with null checks - element ID is 'ticker-price' not 'current-price')
    const tickerPrice = document.getElementById('ticker-price');
    const tickerOpen = document.getElementById('ticker-open');
    const tickerChange = document.getElementById('ticker-change');
    const tickerHigh = document.getElementById('ticker-high');
    const tickerLow = document.getElementById('ticker-low');
    const tickerVolume = document.getElementById('ticker-volume');
    const orderbookMidPrice = document.getElementById('orderbook-mid-price');
    
    if (tickerPrice) tickerPrice.textContent = '---';
    if (tickerOpen) tickerOpen.textContent = '---';
    if (tickerChange) tickerChange.textContent = '0.00%';
    if (tickerHigh) tickerHigh.textContent = '---';
    if (tickerLow) tickerLow.textContent = '---';
    if (tickerVolume) tickerVolume.textContent = '---';
    if (orderbookMidPrice) orderbookMidPrice.textContent = '---';
    
    // Update connection status display
    const statusEl = document.getElementById('ws-status');
    if (statusEl) {
        statusEl.innerHTML = '<i class="fas fa-circle"></i> <span>Disconnected</span>';
        statusEl.className = 'connection-status';
    }
    
    // Stop any running intervals
    if (marketState.indicatorInterval) {
        clearInterval(marketState.indicatorInterval);
        marketState.indicatorInterval = null;
    }
    if (marketState.klineUpdateInterval) {
        clearInterval(marketState.klineUpdateInterval);
        marketState.klineUpdateInterval = null;
    }
    
    // Update kline chart with new symbol
    updateKlineChart();
    
    // Connect to new symbol after a short delay to ensure cleanup
    setTimeout(() => {
        marketState.isSymbolSwitching = false;
        console.log(`[Symbol] Connecting to ${marketState.symbol} (${marketState.market})...`);
        autoConnectWebSocket();
    }, 300);
    
    showToast(`Switching to ${symbol} (${market})...`, 'info');
}

/**
 * Toggle WebSocket connection
 */
function toggleWebSocket() {
    if (marketState.connected) {
        disconnectWebSocket();
    } else {
        connectWebSocket();
    }
}

/**
 * Connect to market data WebSocket
 */
function connectWebSocket() {
    const symbol = marketState.symbol;
    const market = marketState.market || 'futures';
    const symbolLower = symbol.toLowerCase();
    const statusEl = document.getElementById('ws-status');
    const mode = marketState.connectionMode;
    
    // Update status to connecting
    statusEl.innerHTML = '<i class="fas fa-circle"></i> <span>Connecting...</span>';
    statusEl.className = 'connection-status connecting';
    
    try {
        let wsUrl;
        
        if (mode === 'proxy') {
            // Connect via backend WebSocket proxy (include kline interval)
            const wsProtocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
            const host = window.location.host || 'localhost:8000';
            wsUrl = `${wsProtocol}//${host}/ws/market/${market}/${symbol}?kline_interval=${klineInterval}`;
            console.log(`[WebSocket] Connecting via proxy (${market}):`, wsUrl);
        } else {
            // Direct connection to Binance (including kline stream)
            const klineStream = `${symbolLower}@kline_${klineInterval}`;
            if (market === 'spot') {
                wsUrl = `wss://stream.binance.com:9443/stream?streams=${symbolLower}@trade/${symbolLower}@depth20/${symbolLower}@ticker/${klineStream}`;
            } else {
                wsUrl = `wss://fstream.binance.com/stream?streams=${symbolLower}@trade/${symbolLower}@depth20/${symbolLower}@ticker/${klineStream}`;
            }
            console.log(`[WebSocket] Connecting directly (${market}):`, wsUrl);
        }
        
        marketState.ws = new WebSocket(wsUrl);
        
        marketState.ws.onopen = () => {
            console.log('[WebSocket] Connected successfully');
            marketState.connected = true;
            marketState.disconnectToastShown = false; // Reset for next disconnect
            const modeLabel = mode === 'proxy' ? 'Proxy' : 'Direct';
            statusEl.innerHTML = `<i class="fas fa-circle"></i> <span>Connected (${modeLabel})</span>`;
            statusEl.className = 'connection-status connected';
            
            // Only show toast once per connection session (not on reconnects)
            if (!marketState.connectionNotificationShown) {
                showToast(`Connected to market data (${modeLabel})`, 'success');
                marketState.connectionNotificationShown = true;
            }
            
            // Start calculating indicators
            startIndicatorCalculation();
        };
        
        marketState.ws.onmessage = (event) => {
            console.log('[WebSocket] Raw message received, length:', event.data.length);
            
            try {
                const data = JSON.parse(event.data);
                console.log('[WebSocket] Parsed data type:', data.type || 'market data');
                
                // Handle proxy status messages
                if (data.type === 'status') {
                    console.log('[WebSocket] Proxy status:', data.message);
                    return;
                }
                if (data.type === 'error') {
                    console.error('[WebSocket] Proxy error:', data.message);
                    showToast(`Proxy error: ${data.message}`, 'error');
                    return;
                }
                
                handleWebSocketMessage(data);
            } catch (e) {
                console.error('[WebSocket] Failed to parse message:', e, event.data.substring(0, 100));
            }
        };
        
        marketState.ws.onclose = (event) => {
            console.log('[WebSocket] Connection closed. Code:', event.code, 'Reason:', event.reason);
            
            // If direct connection failed and we haven't retried with proxy yet, try proxy
            if (mode === 'direct' && !marketState.autoConnectRetried && event.code !== 1000) {
                console.log('[WebSocket] Direct connection failed, trying proxy...');
                marketState.autoConnectRetried = true;
                marketState.connectionMode = 'proxy';
                handleDisconnect();
                setTimeout(() => connectWebSocket(), 500);
                return;
            }
            
            handleDisconnect();
            // Show toast only once per disconnect event (prevent duplicates from onclose + onerror)
            if (event.code !== 1000 && !marketState.disconnectToastShown) {
                marketState.disconnectToastShown = true;
                showToast(`Connection closed: ${event.reason || 'Server disconnected'}`, 'warning');
            }
        };
        
        marketState.ws.onerror = (error) => {
            console.error('[WebSocket] Error:', error);
            
            // If direct connection errored and we haven't retried with proxy yet, try proxy
            if (mode === 'direct' && !marketState.autoConnectRetried) {
                console.log('[WebSocket] Direct connection error, will fallback to proxy...');
                // Don't immediately retry - let onclose handle it
                return;
            }
            
            handleDisconnect();
            // Show toast only once per disconnect event (prevent duplicates from onclose + onerror)
            if (!marketState.disconnectToastShown) {
                marketState.disconnectToastShown = true;
                showToast('Connection error - check browser console for details', 'error');
            }
        };
        
    } catch (error) {
        console.error('[WebSocket] Failed to connect:', error);
        
        // If direct connection failed and we haven't retried with proxy yet, try proxy
        if (mode === 'direct' && !marketState.autoConnectRetried) {
            console.log('[WebSocket] Direct connection exception, trying proxy...');
            marketState.autoConnectRetried = true;
            marketState.connectionMode = 'proxy';
            setTimeout(() => connectWebSocket(), 500);
            return;
        }
        
        // Show toast only once per disconnect event (prevent duplicates)
        if (!marketState.disconnectToastShown) {
            marketState.disconnectToastShown = true;
            showToast('Failed to connect: ' + error.message, 'error');
        }
    }
}

/**
 * Disconnect WebSocket
 */
function disconnectWebSocket() {
    if (marketState.ws) {
        marketState.ws.close();
        marketState.ws = null;
    }
    // Reset notification flag so it shows on next manual connect
    marketState.connectionNotificationShown = false;
    handleDisconnect();
}

/**
 * Handle disconnect
 */
function handleDisconnect() {
    marketState.connected = false;
    const statusEl = document.getElementById('ws-status');
    
    statusEl.innerHTML = '<i class="fas fa-circle"></i> <span>Disconnected</span>';
    statusEl.className = 'connection-status';
    
    // Stop indicator calculation
    if (marketState.indicatorInterval) {
        clearInterval(marketState.indicatorInterval);
        marketState.indicatorInterval = null;
    }
    
    // Stop kline auto-update
    if (marketState.klineUpdateInterval) {
        clearInterval(marketState.klineUpdateInterval);
        marketState.klineUpdateInterval = null;
    }
}

/**
 * Handle incoming WebSocket message
 */
function handleWebSocketMessage(data) {
    // Ignore messages if we're switching symbols
    if (marketState.isSymbolSwitching) {
        console.log('[WebSocket] Ignoring message during symbol switch');
        return;
    }
    
    // Log all messages for debugging (first 10)
    if (!marketState.messageCount) marketState.messageCount = 0;
    if (marketState.messageCount < 10) {
        console.log(`[WebSocket] Message #${marketState.messageCount + 1}:`, JSON.stringify(data).substring(0, 200));
        marketState.messageCount++;
    }
    
    // Handle different message formats
    let stream, payload;
    
    if (data.stream && data.data) {
        // Standard Binance format: { stream: "...", data: {...} }
        stream = data.stream;
        payload = data.data;
    } else if (data.e) {
        // Direct event format: { e: "trade", ... }
        stream = data.e;
        payload = data;
    } else if (data.s) {
        // Ticker format directly
        stream = '@ticker';
        payload = data;
    } else {
        console.log('[WebSocket] Unknown message format:', data);
        return;
    }
    
    // Verify the message is for our current symbol (ignore stale messages from old connections)
    // Note: stream format is like 'btcusdt@trade' or 'btcusdt@depth20' (1000ms updates)
    // payload.s contains the symbol in uppercase for trade/ticker messages
    let messageSymbol = '';
    if (payload.s) {
        messageSymbol = payload.s.toUpperCase();
    } else if (stream) {
        // Extract symbol from stream name (e.g., 'btcusdt@trade' -> 'BTCUSDT')
        const streamParts = stream.split('@');
        if (streamParts[0]) {
            messageSymbol = streamParts[0].toUpperCase();
        }
    }
    
    if (messageSymbol && messageSymbol !== marketState.symbol.toUpperCase()) {
        console.log(`[WebSocket] Ignoring stale message for ${messageSymbol} (current: ${marketState.symbol})`);
        return;
    }
    
    if (stream.includes('@trade') || stream === 'trade') {
        handleTradeUpdate(payload);
    } else if (stream.includes('@depth') || stream === 'depthUpdate') {
        handleOrderbookUpdate(payload);
    } else if (stream.includes('@ticker') || stream === '24hrTicker') {
        handleTickerUpdate(payload);
    } else if (stream.includes('@kline') || stream === 'kline') {
        handleKlineUpdate(payload);
    }
    
    marketState.lastUpdate = Date.now();
    const updateEl = document.getElementById('signals-last-update');
    if (updateEl) {
        updateEl.textContent = `Last: ${new Date().toLocaleTimeString()}`;
    }
}

/**
 * Handle trade update
 */
function handleTradeUpdate(trade) {
    const isBuy = !trade.m; // m = true means seller is market maker (so buyer is taker)
    const price = parseFloat(trade.p);
    const amount = parseFloat(trade.q);
    const time = new Date(trade.T);
    
    // Store current price for real-time P&L updates
    marketState.currentPrice = price;
    
    // Add to trades array
    marketState.trades.unshift({
        time,
        price,
        amount,
        isBuy,
        value: price * amount
    });
    
    // Keep only last N trades (storage limit)
    if (marketState.trades.length > marketState.tradesStorageLimit) {
        marketState.trades.pop();
    }
    
    // Update volume tracking
    if (isBuy) {
        marketState.buyVolume += amount;
    } else {
        marketState.sellVolume += amount;
    }
    
    // Update trades feed display
    updateTradesFeed();
}

/**
 * Update trades feed display
 */
function updateTradesFeed() {
    const container = document.getElementById('trades-feed');
    if (!container) return;
    
    const displayLimit = marketState.tradesDisplayLimit;
    const totalTrades = marketState.trades.length;
    const trades = marketState.trades.slice(0, displayLimit);
    
    if (trades.length === 0) {
        container.innerHTML = '<div class="trades-empty">Waiting for trades...</div>';
        return;
    }
    
    const tradesHtml = trades.map(t => `
        <div class="trade-row ${t.isBuy ? 'buy' : 'sell'}">
            <span class="time">${t.time.toLocaleTimeString()}</span>
            <span class="price">${formatPrice(t.price)}</span>
            <span class="amount">${t.amount.toFixed(4)}</span>
            <span class="side">${t.isBuy ? 'BUY' : 'SELL'}</span>
        </div>
    `).join('');
    
    // Add scroll loading indicator if there are more trades
    const hasMore = totalTrades > displayLimit;
    const scrollIndicatorHtml = hasMore ? `
        <div class="scroll-load-indicator" id="scroll-load-indicator">
            <i class="fas fa-spinner fa-spin"></i> Scroll for more...
        </div>
    ` : (totalTrades >= marketState.tradesStorageLimit ? `
        <div class="scroll-load-indicator end">
            <i class="fas fa-check-circle"></i> All ${totalTrades} trades loaded
        </div>
    ` : '');
    
    container.innerHTML = tradesHtml + scrollIndicatorHtml;
    
    // Update trades count
    const countEl = document.getElementById('trades-count');
    if (countEl) countEl.textContent = `${displayLimit}/${totalTrades} trades`;
    
    // Update volume metrics
    const buyVolEl = document.getElementById('buy-volume');
    const sellVolEl = document.getElementById('sell-volume');
    const ratioEl = document.getElementById('volume-ratio');
    
    if (buyVolEl) buyVolEl.textContent = marketState.buyVolume.toFixed(2);
    if (sellVolEl) sellVolEl.textContent = marketState.sellVolume.toFixed(2);
    
    const totalVol = marketState.buyVolume + marketState.sellVolume;
    const ratio = totalVol > 0 ? (marketState.buyVolume / totalVol * 100).toFixed(1) : 50;
    if (ratioEl) ratioEl.textContent = `${ratio}%`;
}

/**
 * Load more trades - increases the display limit (triggered by scroll)
 */
function loadMoreTrades() {
    if (marketState.isLoadingMoreTrades) return;
    
    const totalTrades = marketState.trades.length;
    const currentLimit = marketState.tradesDisplayLimit;
    
    // Don't load if already showing all trades
    if (currentLimit >= totalTrades) return;
    
    marketState.isLoadingMoreTrades = true;
    
    // Small delay for visual feedback
    setTimeout(() => {
        marketState.tradesDisplayLimit = Math.min(
            currentLimit + 30,
            marketState.tradesStorageLimit
        );
        updateTradesFeed();
        marketState.isLoadingMoreTrades = false;
    }, 150);
}

/**
 * Initialize infinite scroll for trades feed
 */
function initTradesInfiniteScroll() {
    const container = document.getElementById('trades-feed');
    if (!container) return;
    
    container.addEventListener('scroll', function() {
        // Check if scrolled near bottom (within 50px)
        const scrollTop = container.scrollTop;
        const scrollHeight = container.scrollHeight;
        const clientHeight = container.clientHeight;
        
        if (scrollTop + clientHeight >= scrollHeight - 50) {
            loadMoreTrades();
        }
    });
}

/**
 * Reset trades display limit (call when changing symbols)
 */
function resetTradesDisplay() {
    marketState.tradesDisplayLimit = 30;
    marketState.isLoadingMoreTrades = false;
}

/**
 * Handle orderbook update
 */
function handleOrderbookUpdate(book) {
    // Handle both formats: futures uses 'b'/'a', spot uses 'bids'/'asks'
    const bidsData = book.b || book.bids;
    const asksData = book.a || book.asks;
    
    if (!bidsData || !asksData) {
        console.warn('[Orderbook] Invalid data format:', book);
        return;
    }
    
    marketState.orderbook.bids = bidsData.map(([price, amount]) => ({
        price: parseFloat(price),
        amount: parseFloat(amount)
    }));
    
    marketState.orderbook.asks = asksData.map(([price, amount]) => ({
        price: parseFloat(price),
        amount: parseFloat(amount)
    }));
    
    updateOrderbookDisplay();
}

/**
 * Update orderbook display
 */
function updateOrderbookDisplay() {
    const { bids, asks } = marketState.orderbook;
    
    if (bids.length === 0 || asks.length === 0) return;
    
    // Calculate totals for depth bars
    const maxBidTotal = bids.reduce((sum, b) => sum + b.amount, 0);
    const maxAskTotal = asks.reduce((sum, a) => sum + a.amount, 0);
    const maxTotal = Math.max(maxBidTotal, maxAskTotal);
    
    // Render asks (reversed)
    let askTotal = 0;
    const asksHtml = asks.slice(0, 20).reverse().map(a => {
        askTotal += a.amount;
        const width = (askTotal / maxTotal * 100).toFixed(1);
        return `
            <div class="orderbook-row ask" style="--depth: ${width}%">
                <span>${formatPrice(a.price)}</span>
                <span>${a.amount.toFixed(4)}</span>
                <span>${askTotal.toFixed(4)}</span>
            </div>
        `;
    }).join('');
    
    // Render bids
    let bidTotal = 0;
    const bidsHtml = bids.slice(0, 20).map(b => {
        bidTotal += b.amount;
        const width = (bidTotal / maxTotal * 100).toFixed(1);
        return `
            <div class="orderbook-row bid" style="--depth: ${width}%">
                <span>${formatPrice(b.price)}</span>
                <span>${b.amount.toFixed(4)}</span>
                <span>${bidTotal.toFixed(4)}</span>
            </div>
        `;
    }).join('');
    
    document.getElementById('orderbook-asks').innerHTML = asksHtml;
    document.getElementById('orderbook-bids').innerHTML = bidsHtml;
    
    // Calculate mid price and spread
    const bestBid = bids[0]?.price || 0;
    const bestAsk = asks[0]?.price || 0;
    const midPrice = (bestBid + bestAsk) / 2;
    const spread = bestAsk - bestBid;
    const spreadPct = midPrice > 0 ? (spread / midPrice * 100) : 0;
    
    document.getElementById('orderbook-mid-price').textContent = formatPrice(midPrice);
    document.getElementById('orderbook-spread').textContent = `Spread: ${spread.toFixed(2)} (${spreadPct.toFixed(4)}%)`;
    
    // Calculate orderbook metrics
    const totalBidVol = bids.reduce((sum, b) => sum + b.amount, 0);
    const totalAskVol = asks.reduce((sum, a) => sum + a.amount, 0);
    const bidAskRatio = totalAskVol > 0 ? (totalBidVol / totalAskVol).toFixed(2) : '--';
    const imbalance = ((totalBidVol - totalAskVol) / (totalBidVol + totalAskVol) * 100).toFixed(1);
    
    document.getElementById('bid-ask-ratio').textContent = bidAskRatio;
    document.getElementById('orderbook-imbalance').textContent = `${imbalance}%`;
}

/**
 * Handle ticker update
 */
function handleTickerUpdate(ticker) {
    const price = parseFloat(ticker.c);
    const open = parseFloat(ticker.o);
    const change = parseFloat(ticker.P);
    const high = parseFloat(ticker.h);
    const low = parseFloat(ticker.l);
    const volume = parseFloat(ticker.v);
    
    const priceEl = document.getElementById('ticker-price');
    const changeEl = document.getElementById('ticker-change');
    
    priceEl.textContent = formatPrice(price);
    priceEl.className = `ticker-value ${change >= 0 ? 'positive' : 'negative'}`;
    
    changeEl.textContent = `${change >= 0 ? '+' : ''}${change.toFixed(2)}%`;
    changeEl.className = `ticker-value ${change >= 0 ? 'positive' : 'negative'}`;
    
    document.getElementById('ticker-open').textContent = formatPrice(open);
    document.getElementById('ticker-high').textContent = formatPrice(high);
    document.getElementById('ticker-low').textContent = formatPrice(low);
    document.getElementById('ticker-volume').textContent = formatVolume(volume);
    
    // Update signal chart with last price
    updateSignalChart(price);
}

/**
 * Start indicator calculation interval
 */
function startIndicatorCalculation() {
    // Calculate indicators every second
    marketState.indicatorInterval = setInterval(calculateIndicators, 1000);
    
    // Auto-update kline chart every 15 seconds
    if (marketState.klineUpdateInterval) {
        clearInterval(marketState.klineUpdateInterval);
    }
    marketState.klineUpdateInterval = setInterval(updateKlineDataIncremental, 15000);
    
    // Also load kline data immediately when connected
    loadKlineData();
}

/**
 * Calculate trading indicators
 */
function calculateIndicators() {
    const trades = marketState.trades;
    const { bids, asks } = marketState.orderbook;
    
    if (trades.length < 5) return;
    
    // Calculate volume surge (current vs average)
    const recentVolume = trades.slice(0, 10).reduce((sum, t) => sum + t.amount, 0);
    const avgVolume = trades.reduce((sum, t) => sum + t.amount, 0) / trades.length * 10;
    const volumeSurge = avgVolume > 0 ? recentVolume / avgVolume : 1;
    
    // Trade imbalance
    const recentBuys = trades.slice(0, 20).filter(t => t.isBuy).length;
    const tradeImbalance = (recentBuys / Math.min(20, trades.length) - 0.5) * 2;
    
    // Large trade detection
    const avgTradeSize = trades.reduce((sum, t) => sum + t.amount, 0) / trades.length;
    const largeTrades = trades.slice(0, 20).filter(t => t.amount > avgTradeSize * 3).length;
    const largeTradeRatio = largeTrades / Math.min(20, trades.length);
    
    // Orderbook imbalance
    const totalBidVol = bids.reduce((sum, b) => sum + b.amount, 0);
    const totalAskVol = asks.reduce((sum, a) => sum + a.amount, 0);
    const bookImbalance = (totalBidVol - totalAskVol) / (totalBidVol + totalAskVol);
    
    // Volatility (price range of recent trades)
    const prices = trades.slice(0, 20).map(t => t.price);
    const maxPrice = Math.max(...prices);
    const minPrice = Math.min(...prices);
    const avgPrice = prices.reduce((a, b) => a + b, 0) / prices.length;
    const volatility = avgPrice > 0 ? (maxPrice - minPrice) / avgPrice * 100 : 0;
    
    // Spread percentage
    const bestBid = bids[0]?.price || 0;
    const bestAsk = asks[0]?.price || 0;
    const spreadPct = bestBid > 0 ? (bestAsk - bestBid) / bestBid * 100 : 0;
    
    // Calculate signal strength (-1 to 1)
    const signalStrength = (
        tradeImbalance * 0.3 +
        bookImbalance * 0.3 +
        (volumeSurge > 1.5 ? 0.2 : 0) * Math.sign(tradeImbalance) +
        (largeTradeRatio > 0.1 ? 0.2 : 0) * Math.sign(tradeImbalance)
    );
    
    // Update indicator displays
    updateIndicatorDisplay('volume-surge', volumeSurge.toFixed(2), Math.min(volumeSurge / 3 * 100, 100));
    updateIndicatorDisplay('trade-imbalance', `${(tradeImbalance * 100).toFixed(1)}%`, (tradeImbalance + 1) * 50);
    updateIndicatorDisplay('institutional', largeTrades.toString(), largeTradeRatio * 100);
    updateIndicatorDisplay('large-trade', `${(largeTradeRatio * 100).toFixed(1)}%`, largeTradeRatio * 100);
    
    updateIndicatorDisplay('book-imbalance', `${(bookImbalance * 100).toFixed(1)}%`, (bookImbalance + 1) * 50);
    updateIndicatorDisplay('bid-depth', totalBidVol.toFixed(2), Math.min(totalBidVol / (totalBidVol + totalAskVol) * 100, 100));
    updateIndicatorDisplay('ask-depth', totalAskVol.toFixed(2), Math.min(totalAskVol / (totalBidVol + totalAskVol) * 100, 100));
    updateIndicatorDisplay('spread-pct', `${spreadPct.toFixed(4)}%`, Math.min(spreadPct * 1000, 100));
    
    updateIndicatorDisplay('volatility', `${volatility.toFixed(3)}%`, Math.min(volatility * 10, 100));
    updateIndicatorDisplay('ev', signalStrength > 0 ? 'Positive' : signalStrength < 0 ? 'Negative' : 'Neutral', (signalStrength + 1) * 50);
    updateIndicatorDisplay('rr-ratio', '2.0', 66);
    
    // Market state with CSS classes
    const stateEl = document.getElementById('ind-market-state');
    stateEl.classList.remove('trending', 'ranging', 'volatile');
    stateEl.style.background = '';
    stateEl.style.color = '';
    
    if (volatility > 0.5) {
        stateEl.textContent = 'VOLATILE';
        stateEl.classList.add('volatile');
    } else if (Math.abs(tradeImbalance) > 0.3) {
        stateEl.textContent = 'TRENDING';
        stateEl.classList.add('trending');
    } else {
        stateEl.textContent = 'RANGING';
        stateEl.classList.add('ranging');
    }
    
    // Note: Signal direction and gauge are now updated by updateSignalDisplay() 
    // which uses the backend API for accurate strategy-based signals
    // The old simple signalStrength-based logic has been removed
    
    // Update trades rate
    const oneMinAgo = Date.now() - 60000;
    const recentTradesCount = trades.filter(t => t.time.getTime() > oneMinAgo).length;
    document.getElementById('ticker-trades-rate').textContent = recentTradesCount.toString();
}

/**
 * Update indicator display
 */
function updateIndicatorDisplay(name, value, barPercent) {
    const valueEl = document.getElementById(`ind-${name}`);
    const barEl = document.getElementById(`ind-${name}-bar`);
    
    if (valueEl) valueEl.textContent = value;
    if (barEl) barEl.style.width = `${Math.max(0, Math.min(100, barPercent))}%`;
}

/**
 * Format price based on symbol
 */
function formatPrice(price) {
    if (price >= 1000) return price.toFixed(2);
    if (price >= 1) return price.toFixed(4);
    return price.toFixed(6);
}

/**
 * Format volume with K/M suffix
 */
function formatVolume(volume) {
    if (volume >= 1000000) return (volume / 1000000).toFixed(2) + 'M';
    if (volume >= 1000) return (volume / 1000).toFixed(2) + 'K';
    return volume.toFixed(2);
}

// ========================
// Kline Chart
// ========================

let klineChart = null;
let klineSeries = null;
let volumeSeries = null;
let klineInterval = '15m';

/**
 * Lightweight Charts displays timestamps as UTC.
 * To show local timezone, we shift timestamps by the browser's UTC offset.
 * This makes the chart render local times without needing a timezone plugin.
 */
const LOCAL_TZ_OFFSET_SEC = -new Date().getTimezoneOffset() * 60;

/** Shift a UTC unix timestamp (seconds) so Lightweight Charts displays it as local time */
function toLocalChartTime(utcSec) {
    return utcSec + LOCAL_TZ_OFFSET_SEC;
}

/** Reverse the shift to get back the real UTC timestamp (for tooltips, API calls, etc.) */
function fromLocalChartTime(chartSec) {
    return chartSec - LOCAL_TZ_OFFSET_SEC;
}

/**
 * Initialize Kline Chart
 */
function initKlineChart() {
    const container = document.getElementById('kline-chart-container');
    if (!container || typeof LightweightCharts === 'undefined') {
        console.warn('Kline chart container or library not found');
        return;
    }
    
    // Clear previous chart
    container.innerHTML = '';
    
    // Create tooltip element
    const tooltip = document.createElement('div');
    tooltip.id = 'kline-tooltip';
    tooltip.className = 'kline-tooltip';
    tooltip.style.display = 'none';
    container.appendChild(tooltip);
    
    // Create chart with enhanced dark theme
    klineChart = LightweightCharts.createChart(container, {
        width: container.clientWidth,
        height: container.clientHeight || 500,
        layout: {
            background: { type: 'solid', color: 'transparent' },
            textColor: '#9ca3af',
            fontFamily: "'Segoe UI', -apple-system, BlinkMacSystemFont, 'Roboto', sans-serif",
            fontSize: 12,
        },
        grid: {
            vertLines: { color: 'rgba(255, 255, 255, 0.04)', style: 1 },
            horzLines: { color: 'rgba(255, 255, 255, 0.04)', style: 1 },
        },
        crosshair: {
            mode: LightweightCharts.CrosshairMode.Normal,
            vertLine: {
                color: 'rgba(52, 152, 219, 0.5)',
                width: 1,
                style: 2,
                labelBackgroundColor: '#3498db',
            },
            horzLine: {
                color: 'rgba(52, 152, 219, 0.5)',
                width: 1,
                style: 2,
                labelBackgroundColor: '#3498db',
            },
        },
        rightPriceScale: {
            borderColor: 'rgba(255, 255, 255, 0.1)',
            scaleMargins: {
                top: 0.1,
                bottom: 0.2,
            },
        },
        timeScale: {
            borderColor: 'rgba(255, 255, 255, 0.1)',
            timeVisible: true,
            secondsVisible: false,
            barSpacing: 12,
            minBarSpacing: 4,
            rightOffset: 5,
        },
        handleScroll: {
            mouseWheel: true,
            pressedMouseMove: true,
            horzTouchDrag: true,
            vertTouchDrag: false,
        },
        handleScale: {
            axisPressedMouseMove: true,
            mouseWheel: true,
            pinch: true,
        },
    });
    
    // Add candlestick series with enhanced styling
    // Default precision 2 is suitable for most assets; loadKlineData() adjusts dynamically
    klineSeries = klineChart.addCandlestickSeries({
        upColor: '#10b981',
        downColor: '#ef4444',
        borderUpColor: '#10b981',
        borderDownColor: '#ef4444',
        wickUpColor: '#10b981',
        wickDownColor: '#ef4444',
        borderVisible: true,
        priceFormat: {
            type: 'price',
            precision: 2,
            minMove: 0.01,
        },
    });
    
    // Add volume series with gradient effect
    volumeSeries = klineChart.addHistogramSeries({
        color: '#3b82f6',
        priceFormat: {
            type: 'volume',
        },
        priceScaleId: 'volume',
        scaleMargins: {
            top: 0.85,
            bottom: 0,
        },
    });
    
    // Configure volume price scale
    klineChart.priceScale('volume').applyOptions({
        scaleMargins: {
            top: 0.85,
            bottom: 0,
        },
        borderVisible: false,
    });
    
    // Add crosshair move handler for tooltip
    const klineContainer = container; // Store reference for closure
    klineChart.subscribeCrosshairMove((param) => {
        const tooltip = document.getElementById('kline-tooltip');
        if (!tooltip) {
            console.warn('Kline tooltip element not found');
            return;
        }
        
        // Hide tooltip if no data point or mouse left chart
        if (!param || !param.time || param.point === undefined || 
            param.point.x < 0 || param.point.y < 0) {
            tooltip.style.display = 'none';
            return;
        }
        
        // Get candlestick data
        const candleData = param.seriesData.get(klineSeries);
        const volumeData = param.seriesData.get(volumeSeries);
        
        if (!candleData) {
            tooltip.style.display = 'none';
            return;
        }
        
        // Format time — reverse the local tz shift to get real UTC, then display as local
        const date = new Date(fromLocalChartTime(param.time) * 1000);
        const timeStr = date.toLocaleString();

        // Calculate price change
        const change = candleData.close - candleData.open;
        const changePct = ((change / candleData.open) * 100).toFixed(2);
        const isUp = change >= 0;
        
        // Format volume
        const volume = volumeData ? volumeData.value : 0;
        const volumeStr = volume >= 1000000 ? `${(volume / 1000000).toFixed(2)}M` :
                          volume >= 1000 ? `${(volume / 1000).toFixed(2)}K` :
                          volume.toFixed(2);
        
        // Build tooltip content
        tooltip.innerHTML = `
            <div class="kline-tooltip-header">
                <span class="kline-tooltip-time">${timeStr}</span>
            </div>
            <div class="kline-tooltip-body">
                <div class="kline-tooltip-row">
                    <span class="label">Open</span>
                    <span class="value">${candleData.open.toFixed(2)}</span>
                </div>
                <div class="kline-tooltip-row">
                    <span class="label">High</span>
                    <span class="value high">${candleData.high.toFixed(2)}</span>
                </div>
                <div class="kline-tooltip-row">
                    <span class="label">Low</span>
                    <span class="value low">${candleData.low.toFixed(2)}</span>
                </div>
                <div class="kline-tooltip-row">
                    <span class="label">Close</span>
                    <span class="value">${candleData.close.toFixed(2)}</span>
                </div>
                <div class="kline-tooltip-row">
                    <span class="label">Change</span>
                    <span class="value ${isUp ? 'up' : 'down'}">${isUp ? '+' : ''}${change.toFixed(2)} (${isUp ? '+' : ''}${changePct}%)</span>
                </div>
                <div class="kline-tooltip-row">
                    <span class="label">Volume</span>
                    <span class="value">${volumeStr}</span>
                </div>
            </div>
        `;
        
        // Position tooltip relative to container
        let left = param.point.x + 15;
        let top = param.point.y + 15;
        
        // Show tooltip first to get its dimensions
        tooltip.style.display = 'block';
        const tooltipRect = tooltip.getBoundingClientRect();
        const containerWidth = klineContainer.clientWidth;
        const containerHeight = klineContainer.clientHeight;
        
        // Keep tooltip within container bounds
        if (left + tooltipRect.width > containerWidth - 10) {
            left = param.point.x - tooltipRect.width - 15;
        }
        if (top + tooltipRect.height > containerHeight - 10) {
            top = param.point.y - tooltipRect.height - 15;
        }
        if (left < 10) left = 10;
        if (top < 10) top = 10;
        
        tooltip.style.left = `${left}px`;
        tooltip.style.top = `${top}px`;
    });
    
    // Handle resize
    const resizeObserver = new ResizeObserver(entries => {
        if (klineChart) {
            const { width, height } = entries[0].contentRect;
            klineChart.resize(width, Math.max(height, 300));
        }
    });
    resizeObserver.observe(container);
    
    // Load initial data
    loadKlineData();
}

/**
 * Initialize Signal Price Chart
 */
function initSignalChart() {
    const container = document.getElementById('signal-price-chart');
    if (!container || typeof LightweightCharts === 'undefined') {
        console.warn('Signal chart container or library not found');
        return;
    }
    
    // Clear previous chart
    container.innerHTML = '';
    
    // Create tooltip element for signal markers
    const signalTooltip = document.createElement('div');
    signalTooltip.id = 'signal-marker-tooltip';
    signalTooltip.className = 'signal-marker-tooltip';
    signalTooltip.style.display = 'none';
    container.appendChild(signalTooltip);
    
    // Create chart with dark theme - use container's actual height
    const containerHeight = container.clientHeight || 130;
    marketState.signalChart = LightweightCharts.createChart(container, {
        width: container.clientWidth,
        height: containerHeight,
        layout: {
            background: { type: 'solid', color: 'transparent' },
            textColor: '#9ca3af',
        },
        grid: {
            vertLines: { color: 'rgba(255, 255, 255, 0.03)' },
            horzLines: { color: 'rgba(255, 255, 255, 0.03)' },
        },
        crosshair: {
            mode: LightweightCharts.CrosshairMode.Normal,
        },
        rightPriceScale: {
            borderColor: 'rgba(255, 255, 255, 0.1)',
        },
        timeScale: {
            borderColor: 'rgba(255, 255, 255, 0.1)',
            timeVisible: true,
            secondsVisible: true,
            fixLeftEdge: false,
            fixRightEdge: false,
            rightOffset: 5,
            barSpacing: 10,
            minBarSpacing: 5,
        },
        localization: {
            priceFormatter: (price) => price.toFixed(2),
        },
        handleScroll: {
            mouseWheel: true,
            pressedMouseMove: true,
            horzTouchDrag: true,
            vertTouchDrag: false,
        },
        handleScale: {
            axisPressedMouseMove: true,
            mouseWheel: true,
            pinch: true,
        },
    });
    
    // Add line series for price with tooltip
    marketState.signalLineSeries = marketState.signalChart.addLineSeries({
        color: '#3b82f6',
        lineWidth: 2,
        crosshairMarkerVisible: true,
        crosshairMarkerRadius: 6,
        lastValueVisible: true,
        priceLineVisible: true,
    });
    
    // Subscribe to crosshair move for tooltip and marker details
    marketState.signalChart.subscribeCrosshairMove((param) => {
        const legendEl = document.querySelector('.signal-chart-title');
        const tooltipEl = document.getElementById('signal-marker-tooltip');
        
        if (!legendEl) return;
        
        // If no crosshair position or no data, reset to default title and hide tooltip
        if (!param || !param.time || !param.seriesData) {
            legendEl.textContent = 'Price & Signals';
            if (tooltipEl) tooltipEl.style.display = 'none';
            return;
        }
        
        const data = param.seriesData.get(marketState.signalLineSeries);
        if (data) {
            const price = data.value;
            const time = new Date(fromLocalChartTime(param.time) * 1000);
            const timeStr = time.toLocaleString();
            // Update tooltip display in legend area
            legendEl.textContent = `Price: ${price.toFixed(2)} | ${timeStr}`;
            
            // Check if this time matches a marker (BUY/SELL entry)
            // Use currently displayed markers (filtered by time period)
            const currentMarkers = marketState.signalMarkers || marketState.allSignalMarkers || [];
            
            // Find marker within 2 second tolerance (timestamps might be slightly off)
            const marker = currentMarkers.find(m => Math.abs(m.time - param.time) < 2);
            
            if (marker && tooltipEl) {
                console.log(`[Tooltip] Found marker at time ${param.time}:`, marker);
                
                // Find corresponding signal history entry (check both filtered and all)
                const history = marketState.signalHistory || marketState.allSignalHistory || [];
                const allHistory = marketState.allSignalHistory || [];
                
                // Try to find in current history first, then all history
                let historyEntry = history.find(h => Math.abs(h.time - marker.time) < 2);
                if (!historyEntry) {
                    historyEntry = allHistory.find(h => Math.abs(h.time - marker.time) < 2);
                }
                
                console.log(`[Tooltip] Found history entry:`, historyEntry ? 'YES' : 'NO');
                
                if (historyEntry) {
                    // Show detailed tooltip
                    showSignalMarkerTooltip(tooltipEl, marker, historyEntry, param.point);
                } else {
                    // No history entry, create minimal entry from marker data
                    const minimalEntry = {
                        time: marker.time,
                        price: price,
                        signal: marker.text,
                        strength: 0,
                        confidence: 0,
                        combined_score: 0,
                        orderbook_signal: 0,
                        volume_signal: 0,
                        volume_confirmation: 0,
                        velocity_direction: 0,
                        volume_surge: 0,
                        volume_imbalance: 0,
                        institutional_activity: 0,
                        large_trade_ratio: 0,
                        book_imbalance: 0,
                        bid_depth: 0,
                        ask_depth: 0,
                        spread_pct: 0,
                        volatility: 0,
                        dynamic_threshold: 0,
                        market_regime: 'unknown',
                        rr_ratio: 0,
                        upward_move_prob: 0.5,
                        avg_price_move_pct: 0,
                        levels_per_minute: 0,
                        price_change_per_level: 0,
                        velocity_magnitude: 0,
                        ask_consumed: 0,
                        bid_consumed: 0,
                        avg_trade_size: 0,
                        volume_volatility: 0,
                        volume_signals_count: 0,
                        active_volume_signals: [],
                        reason: 'Historical data not available'
                    };
                    showSignalMarkerTooltip(tooltipEl, marker, minimalEntry, param.point);
                }
            } else if (tooltipEl) {
                tooltipEl.style.display = 'none';
            }
        } else {
            // No data at this position, reset to default
            legendEl.textContent = 'Price & Signals';
            if (tooltipEl) tooltipEl.style.display = 'none';
        }
    });
    
    // Also add click handler to show tooltip on marker click
    marketState.signalChart.subscribeClick((param) => {
        if (!param || !param.time) return;
        
        const tooltipEl = document.getElementById('signal-marker-tooltip');
        if (!tooltipEl) return;
        
        const currentMarkers = marketState.signalMarkers || marketState.allSignalMarkers || [];
        const marker = currentMarkers.find(m => Math.abs(m.time - param.time) < 2);
        
        if (marker) {
            console.log(`[Tooltip] CLICKED on marker at ${param.time}:`, marker);
            
            const data = param.seriesData?.get(marketState.signalLineSeries);
            const price = data?.value || 0;
            
            const allHistory = marketState.allSignalHistory || [];
            let historyEntry = allHistory.find(h => Math.abs(h.time - marker.time) < 2);
            
            if (historyEntry) {
                showSignalMarkerTooltip(tooltipEl, marker, historyEntry, param.point);
                // Keep tooltip visible for 5 seconds after click
                setTimeout(() => {
                    tooltipEl.style.display = 'none';
                }, 5000);
            }
        }
    });
    
    // Handle resize - use container height
    const resizeObserver = new ResizeObserver(entries => {
        if (marketState.signalChart) {
            const { width, height } = entries[0].contentRect;
            marketState.signalChart.resize(width, height || 130);
        }
    });
    resizeObserver.observe(container);
    
    console.log('[SignalChart] Initialized');
}

/**
 * Show detailed tooltip for signal marker (BUY/SELL)
 */
function showSignalMarkerTooltip(tooltipEl, marker, historyEntry, point) {
    const signalClass = marker.text === 'BUY' ? 'buy' : 'sell';
    const signalIcon = marker.text === 'BUY' ? '🔼' : '🔽';
    
    // Format values with appropriate precision
    const formatVal = (val, decimals = 4) => {
        if (val === undefined || val === null) return '--';
        return typeof val === 'number' ? val.toFixed(decimals) : val;
    };
    
    // Format score with color indicator
    const formatScore = (val, decimals = 4) => {
        const num = parseFloat(val) || 0;
        const formatted = num.toFixed(decimals);
        const colorClass = num > 0.1 ? 'positive' : (num < -0.1 ? 'negative' : 'neutral');
        return `<span class="${colorClass}">${num >= 0 ? '+' : ''}${formatted}</span>`;
    };
    
    // Format active signals list
    const activeSignals = Array.isArray(historyEntry.active_volume_signals) && historyEntry.active_volume_signals.length > 0
        ? historyEntry.active_volume_signals.map(s => `<span class="signal-tag">${s}</span>`).join(' ')
        : '<span class="neutral">None</span>';
    
    const html = `
        <div class="tooltip-header ${signalClass}">
            <span class="tooltip-signal">${marker.text}</span>
            <span class="tooltip-time">${new Date(historyEntry.time * 1000).toLocaleString()}</span>
        </div>
        <div class="tooltip-body">
            <div class="tooltip-section">
                <div class="tooltip-row"><span>Price:</span><span>${formatVal(historyEntry.price, 2)}</span></div>
                <div class="tooltip-row"><span>Strength:</span><span>${formatVal(historyEntry.strength)}</span></div>
                <div class="tooltip-row"><span>Confidence:</span><span>${formatVal(historyEntry.confidence)}</span></div>
                <div class="tooltip-row"><span>Combined Score:</span>${formatScore(historyEntry.combined_score)}</div>
                <div class="tooltip-row"><span>Orderbook:</span>${formatScore(historyEntry.orderbook_signal)}</div>
                <div class="tooltip-row"><span>Volume:</span>${formatScore(historyEntry.volume_signal)}</div>
                <div class="tooltip-row"><span>Confirmation:</span>${formatScore(historyEntry.volume_confirmation)}</div>
                <div class="tooltip-row"><span>Velocity:</span>${formatScore(historyEntry.velocity_direction)}</div>
            </div>
            ${historyEntry.reason ? `<div class="tooltip-reason">${historyEntry.reason}</div>` : ''}
        </div>
    `;
    
    tooltipEl.innerHTML = html;
    tooltipEl.style.display = 'block';
    
    // Position tooltip near the marker but ensure it stays visible
    const chartContainer = document.getElementById('signal-price-chart');
    if (chartContainer && point) {
        const containerRect = chartContainer.getBoundingClientRect();
        
        // Get actual tooltip dimensions after setting content
        requestAnimationFrame(() => {
            const tooltipRect = tooltipEl.getBoundingClientRect();
            
            // Position above or below the point based on available space
            let left = point.x - tooltipRect.width / 2;
            let top = point.y - tooltipRect.height - 20;
            
            // Keep within container bounds
            if (left < 5) left = 5;
            if (left + tooltipRect.width > containerRect.width - 5) {
                left = containerRect.width - tooltipRect.width - 5;
            }
            
            // If tooltip goes above container, show below the point
            if (top < 5) {
                top = point.y + 25;
            }
            
            // Ensure tooltip doesn't go below container
            if (top + tooltipRect.height > containerRect.height - 5) {
                top = Math.max(5, containerRect.height - tooltipRect.height - 5);
            }
            
            tooltipEl.style.left = `${left}px`;
            tooltipEl.style.top = `${top}px`;
            
            console.log(`[Tooltip] Positioned at left=${left}, top=${top}, container=${containerRect.width}x${containerRect.height}`);
        });
    } else {
        // Fallback positioning if no point data
        tooltipEl.style.left = '50%';
        tooltipEl.style.top = '10px';
        tooltipEl.style.transform = 'translateX(-50%)';
    }
}

/**
 * Update signal display panel with API results
 */
function updateSignalDisplay(signal, strength, confidence, apiResult) {
    // Update direction label
    const directionEl = document.getElementById('signal-direction');
    if (directionEl) {
        directionEl.textContent = signal;
        directionEl.className = 'signal-direction-label';
        if (signal === 'BUY') {
            directionEl.classList.add('buy');
        } else if (signal === 'SELL') {
            directionEl.classList.add('sell');
        } else {
            // HOLD signal
            directionEl.classList.add('hold');
        }
    }
    
    // Update gauge (vertical gauge - use bottom position based on combined score)
    const gaugeEl = document.getElementById('signal-gauge-fill');
    if (gaugeEl && apiResult) {
        // combined_score is [-1, 1], convert to [0, 100] for gauge position
        const gaugePos = (apiResult.combined_score + 1) * 50;
        gaugeEl.style.bottom = `${gaugePos}%`;
    }
    
    // Update combined score display
    const scoreEl = document.getElementById('signal-score');
    if (scoreEl && apiResult) {
        const score = apiResult.combined_score;
        const scoreText = score >= 0 ? `+${score.toFixed(2)}` : score.toFixed(2);
        scoreEl.textContent = `Score: ${scoreText}`;
        scoreEl.className = 'signal-score-label';
        if (score > 0.1) {
            scoreEl.classList.add('positive');
        } else if (score < -0.1) {
            scoreEl.classList.add('negative');
        }
    } else if (scoreEl) {
        scoreEl.textContent = 'Score: --';
        scoreEl.className = 'signal-score-label';
    }
    
    // Update reason display
    const reasonEl = document.getElementById('signal-reason');
    if (reasonEl && apiResult) {
        reasonEl.textContent = apiResult.reason || '--';
        reasonEl.title = apiResult.reason || '';
    } else if (reasonEl) {
        reasonEl.textContent = '--';
    }
    
    // Update live signal component bars
    if (apiResult) {
        updateLiveSignalBars(apiResult);
    }
    
    // Update all indicator panels with strategy data
    if (apiResult) {
        updateStrategyIndicators(apiResult);
    }
}

/**
 * Update live signal component bars (similar to Paper Trading's Current Signal section)
 */
function updateLiveSignalBars(apiResult) {
    // Signal Components (bidirectional: -1 to +1)
    updateSignalBar('live-orderbook-bar', 'live-orderbook-value', apiResult.orderbook_signal || 0);
    updateSignalBar('live-volume-bar', 'live-volume-value', apiResult.volume_signal || 0);
    updateSignalBar('live-confirmation-bar', 'live-confirmation-value', apiResult.volume_confirmation || 0, true);
    
    // Signal Metrics (positive only: 0 to 1)
    const strength = apiResult.strength || 0;
    updateSignalBar('live-strength-bar', 'live-strength-value', strength, true);
    
    const confidence = apiResult.confidence || 0;
    updateSignalBar('live-confidence-bar', 'live-confidence-value', confidence, true);
    
    // Threshold bar (0 to 1 range, display as percentage of max threshold 0.6)
    const threshold = apiResult.dynamic_threshold || 0;
    const thresholdNormalized = Math.min(threshold / 0.6, 1.0);
    updateSignalBar('live-threshold-bar', 'live-threshold-value', thresholdNormalized, true);
    const thresholdEl = document.getElementById('live-threshold-value');
    if (thresholdEl) thresholdEl.textContent = threshold.toFixed(3);
}

/**
 * Update all indicator panels with data from the backend strategy
 */
function updateStrategyIndicators(apiResult) {
    // === Volume Indicators ===
    
    // Volume Surge (ratio, 1.0 = normal, >2.0 = surge)
    const surgePct = Math.min(apiResult.volume_surge / 3 * 100, 100);
    updateIndicatorDisplay('volume-surge', 
        apiResult.volume_surge > 0 ? `${apiResult.volume_surge.toFixed(1)}x` : '--', 
        surgePct);
    
    // Trade Imbalance (from -1 to 1) - show actual value, not text
    const imbalancePct = (apiResult.volume_imbalance + 1) * 50;
    updateIndicatorDisplay('trade-imbalance', 
        apiResult.volume_imbalance !== undefined ? apiResult.volume_imbalance.toFixed(3) : '--',
        imbalancePct);
    
    // Volume Volatility (std/mean ratio)
    const volVolPct = Math.min(apiResult.volume_volatility * 100, 100);
    updateIndicatorDisplay('vol-volatility', 
        apiResult.volume_volatility > 0 ? `${(apiResult.volume_volatility * 100).toFixed(0)}%` : '--',
        volVolPct);
    
    // Large Trade Ratio (0 to 1)
    updateIndicatorDisplay('large-trade', 
        `${(apiResult.large_trade_ratio * 100).toFixed(0)}%`,
        apiResult.large_trade_ratio * 100);
    
    // === Orderbook Indicators ===
    
    // Book Imbalance (from -1 to 1) - show actual value, not text
    const bookImbalancePct = (apiResult.book_imbalance + 1) * 50;
    updateIndicatorDisplay('book-imbalance',
        apiResult.book_imbalance !== undefined ? apiResult.book_imbalance.toFixed(3) : '--',
        bookImbalancePct);
    
    // Levels consumed per minute
    const levelsMinPct = Math.min(apiResult.levels_per_minute / 10 * 100, 100);
    updateIndicatorDisplay('levels-min',
        apiResult.levels_per_minute > 0 ? apiResult.levels_per_minute.toFixed(1) : '--',
        levelsMinPct);
    
    // Spread
    updateIndicatorDisplay('spread-pct',
        `${apiResult.spread_pct.toFixed(4)}%`,
        Math.min(apiResult.spread_pct * 1000, 100));
    
    // Price change per level consumed
    const pctLevelPct = Math.min(apiResult.price_change_per_level / 0.1 * 100, 100);
    updateIndicatorDisplay('pct-level',
        apiResult.price_change_per_level > 0 ? `${apiResult.price_change_per_level.toFixed(4)}%` : '--',
        pctLevelPct);
    
    // === Momentum/Velocity Indicators ===
    
    // Velocity direction (from -1 to 1)
    const velocityPct = (apiResult.velocity_direction + 1) * 50;
    const velocityText = apiResult.velocity_direction > 0.2 ? 'Bullish' :
                         apiResult.velocity_direction < -0.2 ? 'Bearish' : 'Neutral';
    updateIndicatorDisplay('velocity', velocityText, velocityPct);
    
    // Buy pressure (ask levels consumed = buying)
    const totalConsumed = Math.max(apiResult.ask_consumed + apiResult.bid_consumed, 1);
    const buyPressurePct = (apiResult.ask_consumed / totalConsumed) * 100;
    updateIndicatorDisplay('buy-pressure', 
        `${apiResult.ask_consumed}`,
        buyPressurePct);
    
    // Sell pressure (bid levels consumed = selling)
    const sellPressurePct = (apiResult.bid_consumed / totalConsumed) * 100;
    updateIndicatorDisplay('sell-pressure',
        `${apiResult.bid_consumed}`,
        sellPressurePct);
    
    // Upward move probability
    const upProbPct = apiResult.upward_move_prob * 100;
    updateIndicatorDisplay('up-prob',
        `${(apiResult.upward_move_prob * 100).toFixed(0)}%`,
        upProbPct);
    
    // === Risk Metrics ===
    
    // Volatility
    updateIndicatorDisplay('volatility',
        `${(apiResult.volatility * 100).toFixed(2)}%`,
        Math.min(apiResult.volatility * 200, 100));
    
    // Average price move per minute
    const avgMovePct = Math.min(apiResult.avg_price_move_pct / 0.5 * 100, 100);
    updateIndicatorDisplay('avg-move',
        apiResult.avg_price_move_pct > 0 ? `${apiResult.avg_price_move_pct.toFixed(3)}%` : '--',
        avgMovePct);
    
    // Risk/Reward Ratio
    updateIndicatorDisplay('rr-ratio',
        apiResult.rr_ratio.toFixed(1),
        Math.min(apiResult.rr_ratio / 3 * 100, 100));
    
    // Market Regime with CSS classes
    const stateEl = document.getElementById('ind-market-state');
    if (stateEl) {
        const regime = apiResult.market_regime || 'normal';
        stateEl.textContent = regime.toUpperCase();
        
        // Remove old classes and inline styles
        stateEl.classList.remove('trending', 'ranging', 'volatile');
        stateEl.style.background = '';
        stateEl.style.color = '';
        
        if (regime === 'trending') {
            stateEl.classList.add('trending');
        } else if (regime === 'ranging') {
            stateEl.classList.add('ranging');
        } else if (regime === 'volatile') {
            stateEl.classList.add('volatile');
        }
    }
}

/**
 * Format large numbers (e.g., 1234567 -> 1.23M)
 */
function formatLargeNumber(num) {
    if (num >= 1e9) return (num / 1e9).toFixed(2) + 'B';
    if (num >= 1e6) return (num / 1e6).toFixed(2) + 'M';
    if (num >= 1e3) return (num / 1e3).toFixed(2) + 'K';
    return num.toFixed(2);
}

/**
 * Update Signal Chart - check for buy/sell signals and add points
 * Throttled to prevent excessive API calls (max once per second)
 */
let lastSignalUpdateTime = 0;
const SIGNAL_UPDATE_INTERVAL = 1000; // 1 second minimum between API calls

async function updateSignalChart(price, time = null) {
    if (!marketState.signalLineSeries) return;
    
    // Validate price before proceeding
    if (price === null || price === undefined || isNaN(price) || price <= 0) {
        console.warn('[SignalChart] updateSignalChart called with invalid price:', price);
        return;
    }
    
    const now = Date.now();
    if (now - lastSignalUpdateTime < SIGNAL_UPDATE_INTERVAL) {
        return; // Throttle - skip this update
    }
    lastSignalUpdateTime = now;
    
    const timestamp = time ? Math.floor(time.getTime() / 1000) : Math.floor(now / 1000);
    
    // Check for signal conditions and add point if signal changed
    await checkAndAddSignalPoint(price, timestamp);
}

/**
 * Call the backend API to generate a signal using the same strategy as backtesting
 */
async function fetchLiveSignal(price, timestamp) {
    try {
        const { bids, asks } = marketState.orderbook;
        
        // Prepare orderbook data for API
        const bidData = bids.slice(0, 20).map(b => [b.price, b.amount]);
        const askData = asks.slice(0, 20).map(a => [a.price, a.amount]);
        
        // Prepare recent trades from marketState.trades
        const recentTrades = (marketState.trades || []).slice(0, 50).map(t => ({
            timestamp: t.time ? t.time.getTime() / 1000 : timestamp,
            side: t.isBuy ? 'buy' : 'sell',
            price: t.price,
            quantity: t.amount || 0
        }));
        
        // Include strategy parameters from the UI panel
        const params = typeof getLiveStrategyParams === 'function' ? getLiveStrategyParams() : null;
        
        const response = await fetch(`${API_BASE}/api/live-signal`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                symbol: marketState.symbol,
                timestamp: timestamp,
                price: price,
                bid: bids.length > 0 ? bids[0].price : price * 0.9999,
                ask: asks.length > 0 ? asks[0].price : price * 1.0001,
                trades: recentTrades,
                bids: bidData,
                asks: askData,
                reset: false,
                params: params  // Include strategy parameters
            })
        });
        
        if (!response.ok) {
            throw new Error(`API error: ${response.status}`);
        }
        
        const result = await response.json();
        return result;
    } catch (error) {
        console.warn('[LiveSignal] API error, using fallback:', error.message);
        return null;
    }
}

/**
 * Check conditions and add signal point to chart using backend strategy
 */
async function checkAndAddSignalPoint(price, timestamp) {
    if (!marketState.signalLineSeries) return;
    
    // Validate price and timestamp
    if (price === null || price === undefined || isNaN(price)) {
        console.warn('[SignalChart] Invalid price:', price);
        return;
    }
    if (timestamp === null || timestamp === undefined || isNaN(timestamp)) {
        console.warn('[SignalChart] Invalid timestamp:', timestamp);
        return;
    }
    
    // Try to get signal from backend API (same as backtesting strategy)
    let newSignal = 'HOLD';
    let signalStrength = 0;
    let signalConfidence = 0;
    let reason = '';
    
    const apiResult = await fetchLiveSignal(price, timestamp);
    
    if (apiResult) {
        newSignal = apiResult.signal;
        signalStrength = apiResult.strength;
        signalConfidence = apiResult.confidence;
        reason = apiResult.reason;
        
        // DEBUG MODE: Override signal for testing markers (set to false in production)
        const DEBUG_FORCE_SIGNALS = false;  // Set to true to test markers
        if (DEBUG_FORCE_SIGNALS) {
            // Cycle through signals every 10 seconds for testing
            const cycleTime = Math.floor(timestamp / 10) % 3;
            if (cycleTime === 0) newSignal = 'HOLD';
            else if (cycleTime === 1) newSignal = 'BUY';
            else newSignal = 'SELL';
            console.log(`[DEBUG] Forcing signal: ${newSignal} (cycle: ${cycleTime})`);
        }
        
        // Debug: Log signal from API
        console.log(`[SignalAPI] Signal: ${newSignal}, Strength: ${signalStrength.toFixed(3)}, ` +
                    `OB: ${apiResult.orderbook_signal.toFixed(3)}, Vol: ${apiResult.volume_signal.toFixed(3)}, ` +
                    `Confirm: ${apiResult.volume_confirmation.toFixed(3)}, Velocity: ${apiResult.velocity_direction.toFixed(3)}, ` +
                    `Combined: ${apiResult.combined_score.toFixed(3)}, Reason: ${reason}`);
        
        // Update signal direction display and gauge
        updateSignalDisplay(newSignal, signalStrength, signalConfidence, apiResult);
    } else {
        // API FAILED - Do NOT generate signals locally as they won't match backtest
        // The frontend cannot replicate: VolumeAnalyzer, OrderbookDynamics, warmup, veto, dynamic thresholds
        // Instead, show HOLD with "API unavailable" and only update gauge with raw orderbook imbalance
        
        console.warn('[SignalFallback] API unavailable - showing HOLD (cannot calculate signals without backend)');
        
        newSignal = 'HOLD';  // Never generate BUY/SELL without proper calculation
        signalStrength = 0;
        
        // Calculate raw orderbook imbalance just for gauge visualization
        const { bids, asks } = marketState.orderbook;
        let bidDepth = 0, askDepth = 0;
        bids.slice(0, 20).forEach(b => bidDepth += b.amount);
        asks.slice(0, 20).forEach(a => askDepth += a.amount);
        
        const bookTotal = bidDepth + askDepth;
        // Same formula as backend: (bid - ask) / (bid + ask) -> [-1, 1]
        const bookImbalanceRaw = bookTotal > 0 ? (bidDepth - askDepth) / bookTotal : 0;
        
        // Create minimal result for gauge display only (NOT for signal generation)
        const fallbackResult = {
            combined_score: bookImbalanceRaw * 0.25,  // Only 25% weight since other 75% is unknown
            orderbook_signal: bookImbalanceRaw,
            volume_signal: 0,  // Unknown without VolumeAnalyzer
            volume_confirmation: 0,  // Unknown without VolumeAnalyzer
            velocity_direction: 0,  // Unknown without OrderbookDynamics
            reason: 'API unavailable - signal generation requires backend'
        };
        
        // Update display - shows HOLD and gauge with limited info
        updateSignalDisplay(newSignal, signalStrength, 0, fallbackResult);
    }
    
    // Only plot signal points and markers when API is working (signals are accurate)
    if (!apiResult) {
        return;  // Don't add chart points without valid API response
    }
    
    // Plot ALL signal points (BUY, SELL, NEUTRAL) on the line
    // Initialize arrays if needed
    marketState.signalPoints = marketState.signalPoints || [];
    marketState.allSignalPoints = marketState.allSignalPoints || [];
    marketState.signalHistory = marketState.signalHistory || [];
    marketState.allSignalHistory = marketState.allSignalHistory || [];
    
    // Add new signal point to both arrays
    const newPoint = { time: timestamp, value: price };
    marketState.signalPoints.push(newPoint);
    marketState.allSignalPoints.push(newPoint);
    
    // Store complete signal data for CSV export and tooltips
    const signalHistoryEntry = {
        time: timestamp,
        datetime: new Date(timestamp * 1000).toISOString(),
        price: price,
        signal: newSignal,
        strength: apiResult.strength || 0,
        confidence: apiResult.confidence || 0,
        orderbook_signal: apiResult.orderbook_signal || 0,
        volume_signal: apiResult.volume_signal || 0,
        volume_confirmation: apiResult.volume_confirmation || 0,
        velocity_direction: apiResult.velocity_direction || 0,
        combined_score: apiResult.combined_score || 0,
        // Volume indicators
        volume_surge: apiResult.volume_surge || 0,
        volume_imbalance: apiResult.volume_imbalance || 0,
        institutional_activity: apiResult.institutional_activity || 0,
        large_trade_ratio: apiResult.large_trade_ratio || 0,
        avg_trade_size: apiResult.avg_trade_size || 0,
        volume_volatility: apiResult.volume_volatility || 0,
        volume_signals_count: apiResult.volume_signals_count || 0,
        active_volume_signals: apiResult.active_volume_signals || [],
        // Orderbook indicators
        book_imbalance: apiResult.book_imbalance || 0,
        bid_depth: apiResult.bid_depth || 0,
        ask_depth: apiResult.ask_depth || 0,
        spread_pct: apiResult.spread_pct || 0,
        levels_per_minute: apiResult.levels_per_minute || 0,
        price_change_per_level: apiResult.price_change_per_level || 0,
        // Velocity/momentum indicators
        velocity_magnitude: apiResult.velocity_magnitude || 0,
        ask_consumed: apiResult.ask_consumed || 0,
        bid_consumed: apiResult.bid_consumed || 0,
        // Risk metrics
        volatility: apiResult.volatility || 0,
        dynamic_threshold: apiResult.dynamic_threshold || 0,
        market_regime: apiResult.market_regime || 'normal',
        rr_ratio: apiResult.rr_ratio || 0,
        upward_move_prob: apiResult.upward_move_prob || 0.5,
        avg_price_move_pct: apiResult.avg_price_move_pct || 0,
        vetoed: apiResult.vetoed || false,
        reason: apiResult.reason || ''
    };
    marketState.signalHistory.push(signalHistoryEntry);
    marketState.allSignalHistory.push(signalHistoryEntry);
    
    // Apply time filter and update chart
    applySignalChartTimeFilter();
    
    // Scroll to show latest data (keep right edge visible) instead of fitting all content
    marketState.signalChart.timeScale().scrollToRealTime();
    
    // Add arrow marker for signal transitions (like real position management)
    // Rule: Allow up to 2 consecutive same-direction signals, BUT
    // the 2nd same-direction signal is ONLY allowed after a direction change has occurred.
    // At startup: only 1 signal allowed until direction changes.
    // Example: BUY �?SELL (close long) �?SELL (open short) �?BUY (close short) �?BUY (open long)
    const isDirectionalSignal = (newSignal === 'BUY' || newSignal === 'SELL');
    const previousDirectionalSignal = marketState.lastDirectionalSignal || null;
    
    // Track if we can plot another same-direction signal
    // This is ONLY set to true after a direction change occurs
    if (marketState.canPlotSameDirection === undefined) {
        marketState.canPlotSameDirection = false; // At startup, no 2nd same-direction until direction changes
    }
    
    // Debug: Log all signals to help diagnose (with timestamp details)
    console.log(`[SignalMarker] Current: ${newSignal}, PrevDirectional: ${previousDirectionalSignal}, IsDirectional: ${isDirectionalSignal}, CanPlotSame: ${marketState.canPlotSameDirection}, Time: ${timestamp} (${new Date(timestamp * 1000).toLocaleTimeString()}), Points: ${marketState.signalPoints?.length || 0}`);
    
    // Determine if we should add a marker:
    // 1. Current signal is BUY or SELL (directional)
    // 2. AND one of:
    //    a) First directional signal after startup (no previous directional signal), OR
    //    b) Direction changed (BUY→SELL or SELL→BUY), OR
    //    c) Same direction BUT canPlotSameDirection is true (only after a direction change)
    let shouldAddMarker = false;
    if (isDirectionalSignal) {
        if (!previousDirectionalSignal) {
            // First directional signal after startup - just open position
            shouldAddMarker = true;
            // canPlotSameDirection stays false - need direction change first
        } else if (newSignal !== previousDirectionalSignal) {
            // Direction changed (e.g., BUY→SELL or SELL→BUY) - close previous position
            shouldAddMarker = true;
            marketState.canPlotSameDirection = true; // Now allow one more same-direction (to open new position)
        } else if (marketState.canPlotSameDirection) {
            // Same direction, allowed because a direction change occurred before - open new position
            shouldAddMarker = true;
            marketState.canPlotSameDirection = false; // No more same-direction until next direction change
        }
        // else: same direction and no direction change occurred yet, skip
    }
    
    if (shouldAddMarker) {
        // Ensure marker time matches a data point (use the timestamp just added - must be exact same type)
        const markerTime = timestamp;  // Unix timestamp in seconds (number)
        
        const marker = {
            time: markerTime,
            position: newSignal === 'BUY' ? 'belowBar' : 'aboveBar',
            color: newSignal === 'BUY' ? '#22c55e' : '#ef4444',
            shape: newSignal === 'BUY' ? 'arrowUp' : 'arrowDown',
            text: newSignal,
            size: 2,  // Make markers larger for visibility
        };
        
        marketState.signalMarkers = marketState.signalMarkers || [];
        marketState.allSignalMarkers = marketState.allSignalMarkers || [];
        marketState.signalMarkers.push(marker);
        marketState.allSignalMarkers.push(marker);
        
        // Sort markers by time to ensure proper display
        marketState.signalMarkers.sort((a, b) => a.time - b.time);
        marketState.allSignalMarkers.sort((a, b) => a.time - b.time);
        
        // Apply time filter which will set the markers
        applySignalChartTimeFilter();
        
        // Force chart to redraw markers with a small delay (workaround for some rendering issues)
        setTimeout(() => {
            if (marketState.signalLineSeries) {
                marketState.signalLineSeries.setMarkers(marketState.signalMarkers);
            }
        }, 50);
        
        // Debug: verify the marker was added with matching data point
        const matchingPoint = marketState.signalPoints.find(p => p.time === markerTime);
        console.log(`[SignalMarker] �?ADDED ${newSignal} marker at ${price.toFixed(2)}, time: ${markerTime}, hasMatchingPoint: ${!!matchingPoint}, lastDataPoint: ${JSON.stringify(marketState.signalPoints[marketState.signalPoints.length-1])}`);
        console.log(`[SignalMarker] Total markers: ${marketState.signalMarkers.length}, Markers:`, marketState.signalMarkers);
    }
    
    // Track the last signal (including HOLD) for general state
    marketState.lastSignal = newSignal;
    
    // Track the last DIRECTIONAL signal (BUY or SELL only) for marker transition detection
    if (isDirectionalSignal) {
        marketState.lastDirectionalSignal = newSignal;
    }
}

/**
 * TEST FUNCTION: Manually inject a signal marker for testing
 * Call from browser console: testSignalMarker('BUY') or testSignalMarker('SELL')
 */
window.testSignalMarker = function(signalType) {
    if (!marketState.signalLineSeries || !marketState.signalPoints || marketState.signalPoints.length === 0) {
        console.error('[TEST] Signal chart not ready or no data points');
        return { success: false, error: 'Chart not ready' };
    }
    
    // Use the last data point's time and value
    const lastPoint = marketState.signalPoints[marketState.signalPoints.length - 1];
    const timestamp = lastPoint.time;
    const price = lastPoint.value;
    
    console.log(`[TEST] Creating ${signalType} marker at existing data point: time=${timestamp}, value=${price}`);
    
    const marker = {
        time: timestamp,
        position: signalType === 'BUY' ? 'belowBar' : 'aboveBar',
        color: signalType === 'BUY' ? '#22c55e' : '#ef4444',
        shape: signalType === 'BUY' ? 'arrowUp' : 'arrowDown',
        text: signalType,
        size: 2,
    };
    
    marketState.signalMarkers = marketState.signalMarkers || [];
    marketState.signalMarkers.push(marker);
    marketState.signalMarkers.sort((a, b) => a.time - b.time);
    
    // Apply markers
    marketState.signalLineSeries.setMarkers(marketState.signalMarkers);
    
    // Force refresh with delay
    setTimeout(() => {
        marketState.signalLineSeries.setMarkers(marketState.signalMarkers);
        // Try to scroll to the marker
        marketState.signalChart.timeScale().scrollToPosition(0, false);
        setTimeout(() => {
            marketState.signalChart.timeScale().scrollToRealTime();
        }, 100);
    }, 50);
    
    console.log(`[TEST] �?Added ${signalType} marker at time ${timestamp}, price ${price.toFixed(2)}`);
    console.log(`[TEST] Total markers: ${marketState.signalMarkers.length}`);
    console.log(`[TEST] All markers:`, JSON.parse(JSON.stringify(marketState.signalMarkers)));
    console.log(`[TEST] Data points count: ${marketState.signalPoints.length}`);
    
    return { success: true, marker, dataPointsCount: marketState.signalPoints.length };
};

/**
 * Debug: Check marker state
 */
window.checkMarkers = function() {
    console.log('=== Signal Chart Debug Info ===');
    console.log('signalLineSeries exists:', !!marketState.signalLineSeries);
    console.log('signalChart exists:', !!marketState.signalChart);
    console.log('signalPoints count:', marketState.signalPoints?.length || 0);
    console.log('signalMarkers count:', marketState.signalMarkers?.length || 0);
    console.log('lastSignal:', marketState.lastSignal);
    
    if (marketState.signalPoints?.length > 0) {
        console.log('First data point:', marketState.signalPoints[0]);
        console.log('Last data point:', marketState.signalPoints[marketState.signalPoints.length - 1]);
    }
    
    if (marketState.signalMarkers?.length > 0) {
        console.log('All markers:', JSON.parse(JSON.stringify(marketState.signalMarkers)));
    }
    
    // Check if markers API is available
    if (marketState.signalLineSeries) {
        try {
            const currentMarkers = marketState.signalLineSeries.markers();
            console.log('Markers from API:', currentMarkers);
        } catch (e) {
            console.log('Could not get markers from API:', e.message);
        }
    }
    
    return {
        seriesExists: !!marketState.signalLineSeries,
        chartExists: !!marketState.signalChart,
        pointsCount: marketState.signalPoints?.length || 0,
        markersCount: marketState.signalMarkers?.length || 0
    };
};

/**
 * Reset Signal Chart (when changing symbols)
 */
function resetSignalChart() {
    marketState.priceHistory = [];
    marketState.signalMarkers = [];
    marketState.signalPoints = [];
    marketState.signalHistory = [];
    marketState.allSignalMarkers = [];
    marketState.allSignalPoints = [];
    marketState.allSignalHistory = [];
    marketState.lastSignal = null;
    marketState.lastDirectionalSignal = null;
    marketState.canPlotSameDirection = false; // Reset - no 2nd same-direction until direction changes
    
    if (marketState.signalLineSeries) {
        marketState.signalLineSeries.setData([]);
        marketState.signalLineSeries.setMarkers([]);
    }
    
    // Clear persisted data when explicitly resetting
    try {
        localStorage.removeItem(CHART_STORAGE_KEYS.signalPoints);
        localStorage.removeItem(CHART_STORAGE_KEYS.signalMarkers);
        localStorage.removeItem(CHART_STORAGE_KEYS.signalHistory);
    } catch (e) {}
}

/**
 * Handle real-time kline update from WebSocket
 */
function handleKlineUpdate(data) {
    if (!klineSeries || !volumeSeries) {
        return;
    }
    
    // Binance kline format: { e: 'kline', k: { t, o, h, l, c, v, ... } }
    const k = data.k;
    if (!k) {
        return;
    }
    
    const kline = {
        time: toLocalChartTime(Math.floor(k.t / 1000)), // Convert ms to seconds + local tz
        open: parseFloat(k.o),
        high: parseFloat(k.h),
        low: parseFloat(k.l),
        close: parseFloat(k.c)
    };

    const volume = parseFloat(k.v);

    // Update candlestick
    klineSeries.update(kline);

    // Update volume with color based on candle direction
    volumeSeries.update({
        time: kline.time,
        value: volume,
        color: kline.close >= kline.open ? 'rgba(34, 197, 94, 0.5)' : 'rgba(239, 68, 68, 0.5)'
    });
    
    // Update OHLC display
    updateKlineOHLCDisplay(kline, volume);
}

/**
 * Update the OHLC display in the kline chart header
 */
function updateKlineOHLCDisplay(kline, volume) {
    const openEl = document.getElementById('kline-open');
    const highEl = document.getElementById('kline-high');
    const lowEl = document.getElementById('kline-low');
    const closeEl = document.getElementById('kline-close');
    const volumeEl = document.getElementById('kline-volume');
    
    if (!openEl) return;
    
    const isPositive = kline.close >= kline.open;
    const priceClass = isPositive ? 'positive' : 'negative';
    
    // Format price based on value
    const formatPrice = (price) => {
        if (price >= 1000) return price.toFixed(2);
        if (price >= 1) return price.toFixed(4);
        if (price >= 0.01) return price.toFixed(6);
        return price.toFixed(8);
    };
    
    // Format volume
    const formatVolume = (vol) => {
        if (vol >= 1000000) return (vol / 1000000).toFixed(2) + 'M';
        if (vol >= 1000) return (vol / 1000).toFixed(2) + 'K';
        return vol.toFixed(2);
    };
    
    openEl.textContent = formatPrice(kline.open);
    highEl.textContent = formatPrice(kline.high);
    lowEl.textContent = formatPrice(kline.low);
    closeEl.textContent = formatPrice(kline.close);
    closeEl.className = `ohlc-value ${priceClass}`;
    volumeEl.textContent = formatVolume(volume);
}

/**
 * Apply kline data to the chart (shared by all data sources)
 */
function applyKlineData(klines, symbol, market, source) {
    if (!klineSeries || !volumeSeries || !klines || klines.length === 0) return;

    // Determine appropriate price precision based on price range
    const prices = klines.map(k => k.close);
    const minPrice = Math.min(...prices);
    let precision, minMove;

    if (minPrice >= 1000) {
        precision = 2;
        minMove = 0.01;
    } else if (minPrice >= 1) {
        precision = 4;
        minMove = 0.0001;
    } else if (minPrice >= 0.01) {
        precision = 6;
        minMove = 0.000001;
    } else {
        precision = 8;
        minMove = 0.00000001;
    }

    // Apply dynamic price format
    klineSeries.applyOptions({
        priceFormat: {
            type: 'price',
            precision: precision,
            minMove: minMove,
        },
    });

    // Shift timestamps to local timezone for display
    const localKlines = klines.map(k => ({ ...k, time: toLocalChartTime(k.time) }));

    // Set candlestick data
    klineSeries.setData(localKlines);

    // Set volume data with colors based on candle direction
    const volumeData = localKlines.map(k => ({
        time: k.time,
        value: k.volume,
        color: k.close >= k.open ? 'rgba(34, 197, 94, 0.5)' : 'rgba(239, 68, 68, 0.5)'
    }));
    volumeSeries.setData(volumeData);

    // Update OHLC display with latest candle
    const latestKline = klines[klines.length - 1];
    updateKlineOHLCDisplay(latestKline, latestKline.volume);

    // Fit content
    klineChart.timeScale().fitContent();

    console.log(`Loaded ${klines.length} klines for ${symbol} (${market}) via ${source}, precision: ${precision}`);
}

/**
 * Fetch kline data directly from Binance REST API (fallback)
 */
async function fetchKlinesFromBinance(symbol, market, interval, limit) {
    const apiUrl = market === 'spot'
        ? `https://api.binance.com/api/v3/klines`
        : `https://fapi.binance.com/fapi/v1/klines`;

    const params = new URLSearchParams({
        symbol: symbol.toUpperCase(),
        interval: interval,
        limit: String(limit),
    });

    const response = await fetch(`${apiUrl}?${params}`);
    const data = await response.json();

    if (!Array.isArray(data)) {
        throw new Error(data.msg || 'Invalid response from Binance');
    }

    // Transform Binance format [openTime, O, H, L, C, V, ...] to lightweight-charts format
    return data.map(k => ({
        time: Math.floor(parseInt(k[0]) / 1000),
        open: parseFloat(k[1]),
        high: parseFloat(k[2]),
        low: parseFloat(k[3]),
        close: parseFloat(k[4]),
        volume: parseFloat(k[5]),
    }));
}

/**
 * Load kline data from API with direct Binance fallback
 */
async function loadKlineData() {
    if (!klineSeries) {
        initKlineChart();
        return;
    }

    const symbol = marketState.symbol;
    const market = marketState.market || 'futures';

    // Try backend API first
    try {
        const response = await fetch(`${API_BASE}/api/klines/${market}/${symbol}?interval=${klineInterval}&limit=500`);
        const data = await response.json();

        if (data.status === 'success' && data.klines && data.klines.length > 0) {
            applyKlineData(data.klines, symbol, market, 'backend');
            return;
        }
    } catch (error) {
        console.warn('Backend kline API failed, falling back to direct Binance:', error.message);
    }

    // Fallback: fetch directly from Binance REST API
    try {
        const klines = await fetchKlinesFromBinance(symbol, market, klineInterval, 500);
        applyKlineData(klines, symbol, market, 'binance-direct');
    } catch (error) {
        console.error('Failed to load kline data from all sources:', error);
    }
}

/**
 * Change kline interval
 */
function changeKlineInterval(interval) {
    klineInterval = interval;
    loadKlineData();
}

/**
 * Refresh kline chart
 */
function refreshKlineChart() {
    loadKlineData();
}

/**
 * Zoom kline chart in/out/reset
 */
function zoomKlineChart(direction) {
    if (!klineChart) return;
    
    const timeScale = klineChart.timeScale();
    const currentBarSpacing = timeScale.options().barSpacing;
    
    if (direction === 'in') {
        // Zoom in - increase bar spacing (max 50)
        const newSpacing = Math.min(currentBarSpacing * 1.5, 50);
        timeScale.applyOptions({ barSpacing: newSpacing });
    } else if (direction === 'out') {
        // Zoom out - decrease bar spacing (min 2)
        const newSpacing = Math.max(currentBarSpacing / 1.5, 2);
        timeScale.applyOptions({ barSpacing: newSpacing });
    } else if (direction === 'reset') {
        // Reset - fit all content
        timeScale.fitContent();
    }
}

/**
 * Zoom signal chart in/out/reset
 */
function zoomSignalChart(direction) {
    if (!marketState.signalChart) return;
    
    const timeScale = marketState.signalChart.timeScale();
    const currentBarSpacing = timeScale.options().barSpacing;
    
    if (direction === 'in') {
        // Zoom in - increase bar spacing (max 50)
        const newSpacing = Math.min(currentBarSpacing * 1.5, 50);
        timeScale.applyOptions({ barSpacing: newSpacing });
    } else if (direction === 'out') {
        // Zoom out - decrease bar spacing (min 2)
        const newSpacing = Math.max(currentBarSpacing / 1.5, 2);
        timeScale.applyOptions({ barSpacing: newSpacing });
    } else if (direction === 'reset') {
        // Reset - fit all content
        timeScale.fitContent();
    }
}

/**
 * Change signal chart time period
 * @param {string|number} periodMinutes - Time period in minutes (0 = all data)
 */
function changeSignalChartPeriod(periodMinutes) {
    const period = parseInt(periodMinutes);
    marketState.signalChartPeriod = period;
    
    console.log(`[SignalChart] Changing time period to: ${period === 0 ? 'All' : period + 'm'}`);
    
    // Apply the filter to the chart
    applySignalChartTimeFilter();
}

/**
 * Apply time filter to signal chart based on selected period
 */
function applySignalChartTimeFilter() {
    if (!marketState.signalLineSeries) return;
    
    const period = marketState.signalChartPeriod;
    const allPoints = marketState.allSignalPoints || marketState.signalPoints || [];
    const allMarkers = marketState.allSignalMarkers || marketState.signalMarkers || [];
    
    // Helper: shift points/markers to local tz for chart display
    const shiftPoints = (pts) => pts.map(p => ({ ...p, time: toLocalChartTime(p.time) }));

    if (period === 0 || allPoints.length === 0) {
        // Show all data
        marketState.signalLineSeries.setData(shiftPoints(allPoints));
        marketState.signalLineSeries.setMarkers(shiftPoints(allMarkers));
        console.log(`[SignalChart] Showing all ${allPoints.length} points, ${allMarkers.length} markers`);
        return;
    }

    // Calculate cutoff timestamp (current time minus period in seconds) — filter in UTC
    const now = Math.floor(Date.now() / 1000);
    const cutoffTime = now - (period * 60);

    // Filter points and markers (using original UTC timestamps)
    const filteredPoints = allPoints.filter(p => p.time >= cutoffTime);
    const filteredMarkers = allMarkers.filter(m => m.time >= cutoffTime);

    // Update chart with filtered data shifted to local tz
    marketState.signalLineSeries.setData(shiftPoints(filteredPoints));
    marketState.signalLineSeries.setMarkers(shiftPoints(filteredMarkers));
    
    console.log(`[SignalChart] Filtered to last ${period}m: ${filteredPoints.length}/${allPoints.length} points, ${filteredMarkers.length}/${allMarkers.length} markers`);
    
    // Auto-scroll to show latest data
    if (marketState.signalChart && filteredPoints.length > 0) {
        marketState.signalChart.timeScale().scrollToRealTime();
    }
}

/**
 * Download signal chart data as CSV with complete signal calculations
 * Respects the time period selector - downloads only filtered data
 */
function downloadSignalChartCSV() {
    const allHistory = marketState.allSignalHistory || [];
    const allMarkers = marketState.allSignalMarkers || [];
    
    if (allHistory.length === 0) {
        showToast('No signal data to download', 'warning');
        return;
    }
    
    // Apply time period filter
    const period = marketState.signalChartPeriod || 0;
    let filteredHistory = allHistory;
    let filteredMarkers = allMarkers;
    let periodLabel = 'all';
    
    if (period > 0) {
        const now = Math.floor(Date.now() / 1000);
        const cutoffTime = now - (period * 60);
        filteredHistory = allHistory.filter(h => h.time >= cutoffTime);
        filteredMarkers = allMarkers.filter(m => m.time >= cutoffTime);
        
        // Create period label for filename
        if (period < 60) {
            periodLabel = `${period}m`;
        } else if (period < 1440) {
            periodLabel = `${period / 60}h`;
        } else {
            periodLabel = `${period / 1440}d`;
        }
    }
    
    if (filteredHistory.length === 0) {
        showToast('No data in selected time period', 'warning');
        return;
    }
    
    // Create a map of markers by timestamp to identify actual BUY/SELL entries
    const markerMap = new Map();
    filteredMarkers.forEach(m => {
        markerMap.set(m.time, m.text);  // 'BUY' or 'SELL'
    });
    
    // Build CSV content with all signal calculation details (40+ columns)
    const headers = [
        // Basic info
        'timestamp',
        'datetime',
        'price',
        'signal',
        'is_entry',
        // Core signal metrics
        'strength',
        'confidence',
        'combined_score',
        // 4 signal components (25% each)
        'orderbook_signal',
        'volume_signal',
        'volume_confirmation',
        'velocity_direction',
        // Volume indicators
        'volume_surge',
        'volume_imbalance',
        'institutional_activity',
        'large_trade_ratio',
        'avg_trade_size',
        'volume_volatility',
        'volume_signals_count',
        'active_volume_signals',
        // Orderbook indicators
        'book_imbalance',
        'bid_depth',
        'ask_depth',
        'spread_pct',
        'levels_per_minute',
        'price_change_per_level',
        // Velocity/momentum
        'velocity_magnitude',
        'ask_consumed',
        'bid_consumed',
        // Risk metrics
        'volatility',
        'dynamic_threshold',
        'market_regime',
        'rr_ratio',
        'upward_move_prob',
        'avg_price_move_pct',
        // Status
        'vetoed',
        'reason'
    ];
    let csvContent = headers.join(',') + '\n';
    
    filteredHistory.forEach(entry => {
        const isEntry = markerMap.has(entry.time) ? 'YES' : 'NO';
        const markerSignal = markerMap.get(entry.time) || entry.signal;
        
        // Escape reason field (may contain commas)
        const escapedReason = `"${(entry.reason || '').replace(/"/g, '""')}"`;
        
        // Format active_volume_signals array as quoted string
        const activeSignals = Array.isArray(entry.active_volume_signals) 
            ? `"${entry.active_volume_signals.join('; ')}"`
            : '""';
        
        // Helper for safe number formatting
        const fmtNum = (val, decimals = 4) => {
            const num = parseFloat(val);
            return isNaN(num) ? '0' : num.toFixed(decimals);
        };
        
        csvContent += [
            // Basic info
            entry.time,
            entry.datetime,
            entry.price,
            markerSignal,
            isEntry,
            // Core signal metrics
            fmtNum(entry.strength),
            fmtNum(entry.confidence),
            fmtNum(entry.combined_score),
            // 4 signal components
            fmtNum(entry.orderbook_signal),
            fmtNum(entry.volume_signal),
            fmtNum(entry.volume_confirmation),
            fmtNum(entry.velocity_direction),
            // Volume indicators
            fmtNum(entry.volume_surge),
            fmtNum(entry.volume_imbalance),
            fmtNum(entry.institutional_activity),
            fmtNum(entry.large_trade_ratio),
            fmtNum(entry.avg_trade_size, 6),
            fmtNum(entry.volume_volatility),
            entry.volume_signals_count || 0,
            activeSignals,
            // Orderbook indicators
            fmtNum(entry.book_imbalance),
            fmtNum(entry.bid_depth, 6),
            fmtNum(entry.ask_depth, 6),
            fmtNum(entry.spread_pct, 6),
            fmtNum(entry.levels_per_minute, 2),
            fmtNum(entry.price_change_per_level, 6),
            // Velocity/momentum
            fmtNum(entry.velocity_magnitude, 2),
            entry.ask_consumed || 0,
            entry.bid_consumed || 0,
            // Risk metrics
            fmtNum(entry.volatility, 6),
            fmtNum(entry.dynamic_threshold),
            entry.market_regime || 'normal',
            fmtNum(entry.rr_ratio, 2),
            fmtNum(entry.upward_move_prob),
            fmtNum(entry.avg_price_move_pct, 6),
            // Status
            entry.vetoed || false,
            escapedReason
        ].join(',') + '\n';
    });
    
    // Create and trigger download
    const blob = new Blob([csvContent], { type: 'text/csv;charset=utf-8;' });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.setAttribute('href', url);
    const dateStr = new Date().toISOString().slice(0, 19).replace(/[:.]/g, '-');
    link.setAttribute('download', `signal_data_${marketState.symbol}_${periodLabel}_${dateStr}.csv`);
    link.style.visibility = 'hidden';
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    URL.revokeObjectURL(url);
    
    const entryCount = filteredMarkers.length;
    const periodText = period > 0 ? ` (${periodLabel})` : ' (all)';
    showToast(`Downloaded ${filteredHistory.length} signals${periodText}`, 'success');
    console.log(`[SignalChart] Downloaded CSV with ${filteredHistory.length} signals, ${entryCount} entry markers, period: ${periodLabel}`);
}

/**
 * Download signal chart as PNG image - captures signal data for selected time period
 * by creating a temporary expanded container for full-width rendering
 */
function downloadSignalChartImage() {
    const chartContainer = document.getElementById('signal-price-chart');
    if (!chartContainer || !marketState.signalChart) {
        showToast('Chart not available', 'warning');
        return;
    }
    
    // Get all signal points and apply time period filter
    const allPoints = marketState.allSignalPoints || marketState.signalPoints || [];
    const allMarkers = marketState.allSignalMarkers || [];
    const period = marketState.signalChartPeriod || 0;
    
    let filteredPoints = allPoints;
    let filteredMarkers = allMarkers;
    let periodLabel = 'all';
    
    if (period > 0) {
        const now = Math.floor(Date.now() / 1000);
        const cutoffTime = now - (period * 60);
        filteredPoints = allPoints.filter(p => p.time >= cutoffTime);
        filteredMarkers = allMarkers.filter(m => m.time >= cutoffTime);
        
        if (period < 60) {
            periodLabel = `${period}m`;
        } else if (period < 1440) {
            periodLabel = `${period / 60}h`;
        } else {
            periodLabel = `${period / 1440}d`;
        }
    }
    
    if (filteredPoints.length === 0) {
        showToast('No signal data to capture', 'warning');
        return;
    }
    
    const periodText = period > 0 ? ` (${periodLabel})` : '';
    showToast(`Preparing chart capture${periodText}...`, 'info');
    
    try {
        const numPoints = filteredPoints.length;
        
        // Calculate required width: ~4 pixels per data point minimum for readability
        const pixelsPerPoint = 4;
        const requiredWidth = Math.max(1200, numPoints * pixelsPerPoint);
        const chartHeight = 400;
        
        // Create an offscreen container for the full chart
        const offscreenContainer = document.createElement('div');
        offscreenContainer.id = 'signal-chart-offscreen';
        offscreenContainer.style.cssText = `
            position: fixed;
            left: -99999px;
            top: 0;
            width: ${requiredWidth}px;
            height: ${chartHeight}px;
            background: #1a1a2e;
            z-index: -1;
        `;
        document.body.appendChild(offscreenContainer);
        
        // Create a new chart in the offscreen container
        const offscreenChart = LightweightCharts.createChart(offscreenContainer, {
            width: requiredWidth,
            height: chartHeight,
            layout: {
                background: { type: 'solid', color: '#1a1a2e' },
                textColor: '#d1d4dc',
            },
            grid: {
                vertLines: { color: 'rgba(42, 46, 57, 0.5)' },
                horzLines: { color: 'rgba(42, 46, 57, 0.5)' },
            },
            timeScale: {
                timeVisible: true,
                secondsVisible: false,
                borderColor: '#2a2e39',
            },
            rightPriceScale: {
                borderColor: '#2a2e39',
            },
        });
        
        // Add line series with filtered data
        const offscreenSeries = offscreenChart.addLineSeries({
            color: '#8b5cf6',
            lineWidth: 2,
            crosshairMarkerVisible: false,
        });
        offscreenSeries.setData(filteredPoints);
        
        // Add filtered markers
        if (filteredMarkers.length > 0) {
            offscreenSeries.setMarkers(filteredMarkers);
        }
        
        // Fit all content
        offscreenChart.timeScale().fitContent();
        
        // Wait for chart to render
        setTimeout(() => {
            try {
                if (typeof html2canvas !== 'undefined') {
                    html2canvas(offscreenContainer, {
                        backgroundColor: '#1a1a2e',
                        scale: 2,
                        logging: false,
                        width: requiredWidth,
                        height: chartHeight,
                    }).then(canvas => {
                        const link = document.createElement('a');
                        const dateStr = new Date().toISOString().slice(0, 19).replace(/[:.]/g, '-');
                        link.download = `signal_chart_${marketState.symbol}_${periodLabel}_${dateStr}.png`;
                        link.href = canvas.toDataURL('image/png');
                        link.click();
                        
                        // Cleanup
                        offscreenChart.remove();
                        document.body.removeChild(offscreenContainer);
                        
                        showToast(`Chart captured: ${numPoints} points${periodText}`, 'success');
                    }).catch(err => {
                        console.error('[SignalChart] html2canvas error:', err);
                        offscreenChart.remove();
                        document.body.removeChild(offscreenContainer);
                        showToast('Failed to capture chart', 'error');
                    });
                } else if (offscreenChart.takeScreenshot) {
                    // Use LightweightCharts' built-in screenshot
                    const canvas = offscreenChart.takeScreenshot();
                    const link = document.createElement('a');
                    const dateStr = new Date().toISOString().slice(0, 19).replace(/[:.]/g, '-');
                    link.download = `signal_chart_${marketState.symbol}_${periodLabel}_${dateStr}.png`;
                    link.href = canvas.toDataURL('image/png');
                    link.click();
                    
                    // Cleanup
                    offscreenChart.remove();
                    document.body.removeChild(offscreenContainer);
                    
                    showToast(`Chart captured: ${numPoints} points${periodText}`, 'success');
                } else {
                    offscreenChart.remove();
                    document.body.removeChild(offscreenContainer);
                    showToast('Image download requires html2canvas library', 'warning');
                }
            } catch (innerErr) {
                console.error('[SignalChart] Screenshot inner error:', innerErr);
                try {
                    offscreenChart.remove();
                    document.body.removeChild(offscreenContainer);
                } catch (e) {}
                showToast('Failed to download image', 'error');
            }
        }, 500);  // Wait 500ms for offscreen chart to fully render
        
    } catch (err) {
        console.error('[SignalChart] Screenshot error:', err);
        showToast('Failed to download image', 'error');
    }
}

/**
 * Update kline chart when symbol changes
 */
function updateKlineChart() {
    if (klineSeries) {
        loadKlineData();
    }
}

/**
 * Apply a single candle update to the chart
 */
function applyKlineUpdate(candle) {
    if (!klineSeries || !volumeSeries) return;

    const rawTime = typeof candle.time === 'number' ? candle.time : parseInt(candle.time);
    const candleData = {
        time: toLocalChartTime(rawTime),
        open: candle.open,
        high: candle.high,
        low: candle.low,
        close: candle.close
    };

    try {
        klineSeries.update(candleData);
        volumeSeries.update({
            time: candleData.time,
            value: candle.volume,
            color: candle.close >= candle.open ? 'rgba(34, 197, 94, 0.5)' : 'rgba(239, 68, 68, 0.5)'
        });
    } catch (updateError) {
        console.warn('[Kline] Update failed, reloading full data:', updateError.message);
        loadKlineData();
        return;
    }

    updateKlineOHLCDisplay(candle, candle.volume);
}

/**
 * Incrementally update kline data (fetches only latest candles)
 * This is more efficient than reloading all data
 */
async function updateKlineDataIncremental() {
    if (!klineSeries || !volumeSeries) return;

    const symbol = marketState.symbol;
    const market = marketState.market || 'futures';

    // Try backend first
    try {
        const response = await fetch(`${API_BASE}/api/klines/${market}/${symbol}?interval=${klineInterval}&limit=5`);
        const data = await response.json();

        if (data.status === 'success' && data.klines && data.klines.length > 0) {
            const sorted = data.klines.sort((a, b) => a.time - b.time);
            applyKlineUpdate(sorted[sorted.length - 1]);
            return;
        }
    } catch (error) {
        // Fall through to direct Binance
    }

    // Fallback: direct Binance
    try {
        const klines = await fetchKlinesFromBinance(symbol, market, klineInterval, 5);
        if (klines.length > 0) {
            applyKlineUpdate(klines[klines.length - 1]);
        }
    } catch (error) {
        console.error('Failed to update kline data from all sources:', error);
    }
}

