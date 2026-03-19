# Backtesting System Frontend

A modern HTML/CSS/JavaScript frontend for the quantitative trading backtesting system.

## Features

- **Dashboard**: Real-time overview of trading performance with equity curves and trade statistics
- **Backtest**: Configure and run backtests with customizable parameters
- **Optimization**: Run parameter optimization with Grid Search, Random Search, or Optuna Bayesian optimization
- **Results Browser**: View and compare historical backtest results
- **Data Management**: Browse and manage trading data files
- **Settings**: Configure API endpoints and display preferences

## Quick Start

### Option 1: Open Directly in Browser (Mock Mode)

Simply open `index.html` in a web browser. The frontend includes a mock API that simulates backend responses for testing.

```bash
# Windows
start frontend/index.html

# macOS
open frontend/index.html

# Linux
xdg-open frontend/index.html
```

### Option 2: With Backend API Server

1. Install backend dependencies:
```bash
pip install -r backend/requirements.txt
```

2. Start the backend server:
```bash
python backend/server.py
# or
uvicorn backend.server:app --reload --port 8000
```

3. Open `http://localhost:8000` in your browser

## Project Structure

```
frontend/
├── index.html          # Main HTML file
├── css/
│   └── styles.css      # All styles (dark/light theme)
└── js/
    ├── api.js          # API communication (real + mock)
    ├── charts.js       # Chart.js configurations
    └── app.js          # Main application logic

backend/
├── server.py           # FastAPI backend server
└── requirements.txt    # Python dependencies
```

## Pages

### Dashboard
- Summary cards (PnL, Win Rate, Sharpe Ratio, Drawdown)
- Interactive equity curve chart
- Trade distribution histogram
- Hourly performance breakdown
- Recent trades table

### Backtest
- Data source selection
- Threshold settings (static/dynamic)
- Take Profit / Stop Loss configuration
- Position sizing
- Signal and volume settings
- Real-time progress tracking
- Comprehensive results display

### Optimization
- Multiple optimization methods (Grid, Random, LHS, Optuna)
- Objective function selection with composite weights
- Parameter range configuration
- Walk-forward validation
- Convergence visualization
- Best parameters export

### Results Browser
- List of saved backtest results
- Side-by-side comparison
- Detailed metrics view
- Export to CSV

### Data Management
- Data file overview by category
- File statistics
- Data validation tools

### Settings
- API configuration
- Theme selection (Dark/Light/Auto)
- Display preferences
- System status

## API Endpoints

The backend provides the following REST API endpoints:

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/health` | GET | Health check |
| `/api/backtest/run` | POST | Start a backtest |
| `/api/backtest/status/{id}` | GET | Get backtest status |
| `/api/backtest/results/{id}` | GET | Get backtest results |
| `/api/backtest/results` | GET | List all results |
| `/api/optimization/run` | POST | Start optimization |
| `/api/optimization/status/{id}` | GET | Get optimization status |
| `/api/optimization/results/{id}` | GET | Get optimization results |
| `/api/data/files` | GET | List data files |
| `/api/data/stats` | GET | Get data statistics |
| `/api/config/list` | GET | List configurations |
| `/api/config/{name}` | GET/PUT | Get/Save config |
| `/api/metrics/dashboard` | GET | Dashboard metrics |

## Customization

### Switching from Mock to Real API

In `js/api.js`, change:
```javascript
// From (mock mode):
const api = new MockBacktestAPI();

// To (real API):
const api = new BacktestAPI('http://localhost:8000');
```

### Theme Customization

Edit CSS variables in `css/styles.css`:
```css
:root {
    --primary: #3498db;
    --success: #27ae60;
    --danger: #e74c3c;
    /* ... more variables */
}
```

### Adding Custom Charts

Use the chart functions in `js/charts.js`:
```javascript
// Initialize a new chart
const ctx = document.getElementById('myChart');
new Chart(ctx, {
    type: 'line',
    data: { /* ... */ },
    options: { /* ... */ }
});
```

## Browser Compatibility

- Chrome 90+
- Firefox 88+
- Safari 14+
- Edge 90+

## Dependencies

- [Chart.js](https://www.chartjs.org/) - Charts and visualizations
- [Font Awesome](https://fontawesome.com/) - Icons
- [chartjs-adapter-date-fns](https://github.com/chartjs/chartjs-adapter-date-fns) - Date handling for charts

All dependencies are loaded via CDN, no build step required.

## License

MIT License
