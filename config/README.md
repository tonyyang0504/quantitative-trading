# Data Collection Configuration Files

This directory contains JSON configuration files for the historical data collection script.

## Usage

```bash
python scripts/collect_historical_data.py --config config/production_data_collection.json
```

## Configuration Formats

### Single Configuration
For collecting data from one exchange/market combination:

```json
{
  "exchange": "binance",
  "market": "spot",
  "symbols": ["BTCUSDT", "ETHUSDT"],
  "collect": ["orderbook", "trades", "market"]
}
```

### Multiple Configurations
For collecting data from multiple exchange/market combinations simultaneously:

```json
{
  "configurations": [
    {
      "exchange": "binance",
      "market": "spot",
      "symbols": ["BTCUSDT", "ETHUSDT"],
      "collect": ["orderbook", "trades", "market"]
    },
    {
      "exchange": "binance",
      "market": "futures",
      "symbols": ["BTCUSDT", "ETHUSDT"],
      "collect": ["orderbook", "trades"]
    }
  ]
}
```

### Fields

- **exchange**: Exchange name (e.g., "binance", "bybit", "okx")
- **market**: Market type - "spot" or "futures"
- **symbols**: Array of trading symbols (e.g., ["BTCUSDT", "ETHUSDT"])
- **collect**: Array of data types to collect:
  - "orderbook": Order book snapshots (depth 20)
  - "trades": Individual trade data
  - "market": Aggregated market metrics

## Example Configurations

### production_data_collection.json (RECOMMENDED)
**Multi-configuration format** - Collects data from both Binance spot and futures markets:
- **Spot market**: 15 symbols (BTCFDUSD, BNBFDUSD, DOGEFDUSD, ETHFDUSD, LINKFDUSD, SOLFDUSD, XRPFDUSD, BTCUSDT, BNBUSDT, DOGEUSDT, ETHUSDT, LINKUSDT, SOLUSDT, XRPUSDT, FDUSDUSDT)
- **Futures market**: 7 symbols (BTCUSDT, BNBUSDT, DOGEUSDT, ETHUSDT, LINKUSDT, SOLUSDT, XRPUSDT)
- Collects all three data types: orderbook, trades, market

### data_collection_config.json
Single configuration for Binance spot trading with 5 major symbols, collecting all data types.

### futures_collection_config.json
Single configuration for Binance futures market with 2 symbols, collecting order book and trades only.

### bybit_collection_config.json
Single configuration for Bybit spot market with 3 symbols, collecting trades only.

## Creating Custom Configurations

1. Copy one of the example files
2. Modify the exchange, market, symbols, and data types as needed
3. Save with a descriptive name (e.g., `my_custom_config.json`)
4. Run: `python scripts/collect_historical_data.py --config config/my_custom_config.json`

## Output Files

Data is stored in the `data/` directory with the following pattern:
- Order book: `data/{exchange}_{market}_order_book_{symbol}.h5`
- Trades: `data/{exchange}_{market}_trades_{symbol}.h5`
- Market: `data/{exchange}_{market}_market_{symbol}.h5`

Example: `data/binance_spot_order_book_BTCUSDT.h5`
