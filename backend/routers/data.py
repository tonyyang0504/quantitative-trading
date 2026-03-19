"""
Data management router.
Endpoints for listing, scanning, downloading, and inspecting data files.
"""

import os

import h5py
import pandas as pd

from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import Response

router = APIRouter(prefix="/api/data", tags=["data"])


def get_file_metadata(file_path: Path, category: str):
    """Extract date range and record count from a data file."""
    records = None
    date_range = None

    try:
        if file_path.suffix == '.parquet':
            df = pd.read_parquet(file_path)
            records = len(df)
            # Look for timestamp column
            ts_col = None
            for col in ['timestamp', 'time', 'datetime', 'date']:
                if col in df.columns:
                    ts_col = col
                    break
            if ts_col and len(df) > 0:
                ts_min = df[ts_col].min()
                ts_max = df[ts_col].max()
                # Convert timestamps
                if isinstance(ts_min, (int, float)):
                    if ts_min > 1e12:
                        ts_min, ts_max = ts_min / 1000, ts_max / 1000
                    date_range = f"{datetime.fromtimestamp(ts_min).strftime('%Y-%m-%d')} to {datetime.fromtimestamp(ts_max).strftime('%Y-%m-%d')}"
                else:
                    date_range = f"{pd.to_datetime(ts_min).strftime('%Y-%m-%d')} to {pd.to_datetime(ts_max).strftime('%Y-%m-%d')}"
        elif file_path.suffix == '.h5':
            with h5py.File(file_path, 'r') as f:
                # Try to read as pandas DataFrame first
                try:
                    df = pd.read_hdf(file_path)
                    records = len(df)
                    ts_col = None
                    for col in ['timestamp', 'time', 'datetime', 'date']:
                        if col in df.columns:
                            ts_col = col
                            break
                    if ts_col and len(df) > 0:
                        ts_min = df[ts_col].min()
                        ts_max = df[ts_col].max()
                        if isinstance(ts_min, (int, float)):
                            if ts_min > 1e12:
                                ts_min, ts_max = ts_min / 1000, ts_max / 1000
                            date_range = f"{datetime.fromtimestamp(ts_min).strftime('%Y-%m-%d')} to {datetime.fromtimestamp(ts_max).strftime('%Y-%m-%d')}"
                except:
                    # Try h5py direct access
                    with h5py.File(file_path, 'r') as f:
                        # Check for common dataset names
                        for key in ['trades', 'orderbook', 'data', 'df']:
                            if key in f:
                                ds = f[key]
                                if isinstance(ds, h5py.Dataset):
                                    records = ds.shape[0]
                                    # Try to get timestamp
                                    if 'timestamp' in f:
                                        ts = f['timestamp'][:]
                                        if len(ts) > 0:
                                            ts_min, ts_max = ts.min(), ts.max()
                                            if ts_min > 1e12:
                                                ts_min, ts_max = ts_min / 1000, ts_max / 1000
                                            date_range = f"{datetime.fromtimestamp(ts_min).strftime('%Y-%m-%d')} to {datetime.fromtimestamp(ts_max).strftime('%Y-%m-%d')}"
                                break
                        # If no common key, check first available dataset
                        if records is None:
                            for key in f.keys():
                                if isinstance(f[key], h5py.Dataset):
                                    records = f[key].shape[0]
                                    break
                                elif isinstance(f[key], h5py.Group):
                                    # Nested structure
                                    for subkey in f[key].keys():
                                        if isinstance(f[key][subkey], h5py.Dataset):
                                            records = f[key][subkey].shape[0]
                                            break
                                    break
    except Exception as e:
        pass  # Silently fail - return None values

    return records, date_range


@router.get("/files")
async def list_data_files():
    """List available data files."""
    base_path = Path(__file__).parent.parent.parent / "data"

    result = {
        "backtesting_sets": [],
        "orderbook": [],
        "trades": []
    }

    for category in result.keys():
        category_path = base_path / category
        if category_path.exists():
            # Recursively check both .parquet and .h5 files
            all_files = list(category_path.rglob("*.parquet")) + list(category_path.rglob("*.h5"))
            for file in all_files:
                # Skip files in continuous_ranges folder
                rel_path = str(file.relative_to(category_path)).replace('\\', '/')
                if rel_path.startswith('continuous_ranges/') or '/continuous_ranges/' in rel_path:
                    continue

                stat = file.stat()
                records, date_range = get_file_metadata(file, category)
                result[category].append({
                    "name": file.name,
                    "path": rel_path,
                    "size": f"{stat.st_size / (1024*1024):.1f} MB",
                    "records": records,
                    "date_range": date_range
                })

    return result


@router.get("/stats")
async def get_data_stats():
    """Get data statistics with useful info like symbols and total records."""
    base_path = Path(__file__).parent.parent.parent / "data"

    stats = {}
    for category in ["backtesting_sets", "orderbook", "trades"]:
        category_path = base_path / category
        if category_path.exists():
            # Recursively count both .parquet and .h5 files, excluding continuous_ranges
            all_files = list(category_path.rglob("*.parquet")) + list(category_path.rglob("*.h5"))
            files = []
            for f in all_files:
                rel_path = str(f.relative_to(category_path)).replace('\\', '/')
                if not (rel_path.startswith('continuous_ranges/') or '/continuous_ranges/' in rel_path):
                    files.append(f)

            # Extract symbols from filenames
            symbols = set()
            for f in files:
                # Extract symbol from filename patterns:
                # Orderbook: binance_spot_<symbol>_<date>.h5 (symbol at index 2)
                # Trades: binance_spot_trades_<symbol>_<date>.h5 (symbol at index 3)
                # Backtesting: various patterns
                name = f.stem  # filename without extension
                parts = name.split('_')

                symbol = None
                if len(parts) >= 4:
                    # Check for trades pattern: binance_spot_trades_<symbol>_date
                    if len(parts) >= 4 and parts[2] == 'trades':
                        symbol = parts[3].upper()
                    # Check for orderbook pattern: binance_spot_<symbol>_date
                    elif len(parts) >= 3 and parts[0] == 'binance' and parts[1] == 'spot':
                        symbol = parts[2].upper()

                # For backtesting files, try first part
                if not symbol and len(parts) >= 1:
                    candidate = parts[0].upper()
                    # Valid symbol pattern: letters/numbers, 3+ chars, not a date
                    if len(candidate) >= 3 and candidate.isalpha() == False and not candidate.isdigit():
                        symbol = candidate
                    elif len(candidate) >= 3 and candidate.isalpha():
                        symbol = candidate

                # Filter valid symbols (not dates like "2025")
                if symbol and len(symbol) >= 3 and not symbol.isdigit():
                    symbols.add(symbol)

            # Build description
            if len(files) > 0:
                symbols_list = sorted(list(symbols))[:5]  # Show up to 5 symbols
                if len(symbols) > 5:
                    description = f"{', '.join(symbols_list)} +{len(symbols)-5} more"
                elif len(symbols) > 0:
                    description = ', '.join(symbols_list)
                else:
                    description = f"{len(files)} data files"
            else:
                description = "-"

            stats[category] = {
                "files": len(files),
                "description": description,
                "symbols": sorted(list(symbols))
            }
        else:
            stats[category] = {"files": 0, "description": "-", "symbols": []}

    return stats


@router.get("/symbols")
async def get_available_symbols(data_source: str = "backtesting_sets"):
    """Get available symbols from data files."""
    base_path = Path(__file__).parent.parent.parent / "data" / data_source

    symbols = set()

    if base_path.exists():
        # Check both parquet and h5 files
        all_files = list(base_path.glob("*.parquet")) + list(base_path.glob("*.h5"))

        for file in all_files:
            name = file.stem.lower()  # filename without extension
            # Extract symbol - common patterns: btcfdusd_backtest_..., BTCUSDT_date, etc.
            parts = name.split("_")
            if parts:
                base_symbol = parts[0].upper()  # Use actual symbol name
                # Add the actual symbol as it appears in the file
                if base_symbol.endswith('FDUSD') or base_symbol.endswith('USDT'):
                    symbols.add(base_symbol)

    # Always include common defaults if no files found
    if not symbols:
        symbols = {"BTCFDUSD", "ETHFDUSD"}

    return {
        "symbols": sorted(list(symbols)),
        "data_source": data_source
    }


@router.post("/scan")
async def scan_data_files():
    """Scan for new data files."""
    # Re-scan data directories
    return await list_data_files()


@router.get("/download")
async def download_data_file(path: str, category: str = "backtesting_sets"):
    """Download a data file."""
    # Normalize path separators (handle both / and \)
    normalized_path = path.replace('\\', '/').replace('/', os.sep)

    base_path = Path(__file__).parent.parent.parent / "data" / category
    file_path = base_path / normalized_path

    # Security check: ensure the path is within the data directory
    try:
        file_path = file_path.resolve()
        base_path = base_path.resolve()
        if not str(file_path).startswith(str(base_path)):
            raise HTTPException(status_code=403, detail="Access denied")
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid path")

    if not file_path.exists():
        # Try to find by filename only
        found_files = list(base_path.rglob(Path(path).name))
        if found_files:
            file_path = found_files[0]
        else:
            raise HTTPException(status_code=404, detail=f"File not found: {path}")

    # Return file with proper headers for download
    with open(file_path, 'rb') as f:
        content = f.read()

    headers = {
        'Content-Disposition': f'attachment; filename="{file_path.name}"',
        'Content-Type': 'application/octet-stream',
        'Content-Length': str(len(content))
    }

    return Response(content=content, headers=headers, media_type='application/octet-stream')


@router.get("/file-info")
async def get_file_info(path: str, category: str = "backtesting_sets", dataset: str = None):
    """Get detailed information about a data file."""
    # Normalize path separators (handle both / and \)
    normalized_path = path.replace('\\', '/').replace('/', os.sep)

    base_path = Path(__file__).parent.parent.parent / "data" / category
    file_path = base_path / normalized_path

    # Also try just the filename if full path doesn't exist
    if not file_path.exists():
        # Try searching for the file by name
        filename = Path(normalized_path).name
        matching_files = list(base_path.rglob(filename))
        if matching_files:
            file_path = matching_files[0]
        else:
            raise HTTPException(status_code=404, detail=f"File not found: {path}")

    stat = file_path.stat()
    result = {
        "name": file_path.name,
        "path": path,
        "category": category,
        "size": f"{stat.st_size / (1024*1024):.2f} MB",
        "size_bytes": stat.st_size,
        "modified": stat.st_mtime,
        "extension": file_path.suffix,
        "records": None,
        "columns": [],
        "date_range": None,
        "symbol": None,
        "preview": [],
        "read_error": None
    }

    def convert_timestamp(ts_value):
        """Convert timestamp to datetime, detecting seconds vs milliseconds."""
        if ts_value > 1e12:  # Milliseconds
            return pd.to_datetime(ts_value, unit='ms')
        else:  # Seconds
            return pd.to_datetime(ts_value, unit='s')

    def format_timestamp_column(df, col):
        """Convert timestamp column to readable string format."""
        if df[col].dtype in ['int64', 'float64']:
            try:
                if df[col].iloc[0] > 1e12:  # Milliseconds
                    return pd.to_datetime(df[col], unit='ms').astype(str)
                else:  # Seconds
                    return pd.to_datetime(df[col], unit='s').astype(str)
            except:
                pass
        return df[col]

    try:
        if file_path.suffix == '.h5':
            with h5py.File(file_path, 'r') as f:
                keys = list(f.keys())
                result["datasets"] = keys

                df_loaded = False

                # Store all datasets info for files with multiple datasets
                result["all_datasets"] = keys

                # If user specified a dataset, use that; otherwise detect best one
                target_key = dataset if dataset else None

                # First try to load as pandas DataFrame
                keys_to_try = [target_key] if target_key else keys
                for key in keys_to_try:
                    if key is None:
                        continue
                    # Try various key formats for pandas DataFrames
                    for try_key in [key, '/' + key, key + '/data', '/' + key + '/data']:
                        try:
                            df = pd.read_hdf(file_path, key=try_key)
                            result["records"] = len(df)
                            result["dataset_used"] = key

                            # Reorder columns to put timestamp first
                            cols = list(df.columns)
                            time_cols = ['timestamp', 'time', 'datetime', 'date', 'local_timestamp']
                            for tc in time_cols:
                                if tc in cols:
                                    cols.remove(tc)
                                    cols.insert(0, tc)
                                    break
                            result["columns"] = cols

                            # Get date range
                            for col in time_cols:
                                if col in df.columns:
                                    try:
                                        min_ts = convert_timestamp(df[col].min())
                                        max_ts = convert_timestamp(df[col].max())
                                        result["date_range"] = {
                                            "start": str(min_ts),
                                            "end": str(max_ts)
                                        }
                                    except:
                                        pass
                                    break

                            # Get preview with reordered columns
                            preview_df = df[cols].head(100).copy()
                            for col in preview_df.columns:
                                if col in ['timestamp', 'time', 'local_timestamp']:
                                    preview_df[col] = format_timestamp_column(preview_df, col)
                            result["preview"] = preview_df.to_dict(orient='records')
                            df_loaded = True
                            break
                        except:
                            continue
                    if df_loaded:
                        break

                # If pandas didn't work, try reading raw h5py datasets
                if not df_loaded:
                    # Determine key order - use specified dataset if provided,
                    # otherwise prefer 'orderbook' key for backtesting files
                    key_order = keys.copy()
                    if dataset and dataset in keys:
                        # User specified a dataset to view
                        key_order = [dataset]
                    elif 'orderbook' in keys:
                        key_order.remove('orderbook')
                        key_order.insert(0, 'orderbook')

                    for key in key_order:
                        obj = f[key]

                        # Check if it's a group with sub-datasets (orderbook format)
                        if isinstance(obj, h5py.Group):
                            subkeys = list(obj.keys())

                            # Check for orderbook-style format (timestamp, ask_prices, bid_prices, etc.)
                            if 'timestamp' in subkeys:
                                ts_data = obj['timestamp'][:]
                                result["records"] = len(ts_data)
                                result["dataset_used"] = key
                                result["all_datasets"] = keys

                                # Get date range
                                try:
                                    min_ts = convert_timestamp(ts_data.min())
                                    max_ts = convert_timestamp(ts_data.max())
                                    result["date_range"] = {
                                        "start": str(min_ts),
                                        "end": str(max_ts)
                                    }
                                except:
                                    pass

                                # Build preview from all sub-datasets
                                preview_data = []
                                n_preview = min(100, len(ts_data))

                                # Read first 100 rows from each sub-dataset, expanding multi-dimensional data
                                sub_data = {}
                                expanded_columns = []

                                # Process timestamp first to ensure it's the first column
                                if 'timestamp' in subkeys:
                                    ts_obj = obj['timestamp']
                                    if isinstance(ts_obj, h5py.Dataset):
                                        ts_raw = ts_obj[:n_preview]
                                        ts_formatted = []
                                        for ts in ts_raw:
                                            try:
                                                ts_formatted.append(str(convert_timestamp(ts)))
                                            except:
                                                ts_formatted.append(str(ts))
                                        sub_data['timestamp'] = ts_formatted
                                        expanded_columns.append('timestamp')

                                # Process other columns
                                for subkey in subkeys:
                                    if subkey == 'timestamp':
                                        continue  # Already processed
                                    sub_obj = obj[subkey]
                                    if isinstance(sub_obj, h5py.Dataset):
                                        data = sub_obj[:n_preview]
                                        # Handle multi-dimensional data (like bid_prices with 20 levels)
                                        if len(data.shape) > 1:
                                            n_levels = data.shape[1]
                                            for level in range(n_levels):
                                                col_name = f"{subkey}_{level}"
                                                sub_data[col_name] = data[:, level].tolist()
                                                expanded_columns.append(col_name)
                                        else:
                                            sub_data[subkey] = data.tolist()
                                            expanded_columns.append(subkey)

                                result["columns"] = expanded_columns

                                # Build list of dicts for preview
                                for i in range(n_preview):
                                    row = {}
                                    for col in expanded_columns:
                                        if col in sub_data and i < len(sub_data[col]):
                                            row[col] = sub_data[col][i]
                                    preview_data.append(row)

                                result["preview"] = preview_data
                                df_loaded = True
                                break

                        # Check if it's a direct dataset
                        elif isinstance(obj, h5py.Dataset):
                            result["records"] = obj.shape[0]
                            if obj.dtype.names:
                                result["columns"] = list(obj.dtype.names)
                                data = obj[:100]
                                result["preview"] = [dict(zip(obj.dtype.names, row)) for row in data]
                                df_loaded = True
                                break

                if not df_loaded and not result["preview"]:
                    result["read_error"] = f"Could not read data from HDF5 file. Keys: {keys}"

        elif file_path.suffix == '.parquet':
            df = pd.read_parquet(file_path)
            result["records"] = len(df)
            result["columns"] = list(df.columns)

            # Get date range
            time_cols = ['timestamp', 'time', 'datetime', 'date']
            for col in time_cols:
                if col in df.columns:
                    try:
                        min_ts = convert_timestamp(df[col].min())
                        max_ts = convert_timestamp(df[col].max())
                        result["date_range"] = {
                            "start": str(min_ts),
                            "end": str(max_ts)
                        }
                    except:
                        pass
                    break

            # Get preview (first 100 rows)
            preview_df = df.head(100).copy()
            for col in preview_df.columns:
                if col in ['timestamp', 'time', 'local_timestamp']:
                    preview_df[col] = format_timestamp_column(preview_df, col)
            result["preview"] = preview_df.to_dict(orient='records')

    except Exception as e:
        result["error"] = str(e)

    # Extract symbol and exchange from filename
    # Filename formats:
    # - binance_spot_bnbfdusd_2025-12-09.h5 -> exchange=binance, market=spot, symbol=BNBFDUSD
    # - bnbfdusd_backtest_20251210_1855_20251211_0151_6.9h.h5 -> symbol=BNBFDUSD
    # - btcfdusd_backtest_... -> symbol=BTCFDUSD
    name = file_path.stem.lower()
    parts = name.split("_")

    if parts:
        # Check if first part is an exchange name
        known_exchanges = ['binance', 'okx', 'bybit', 'kucoin', 'huobi', 'gate', 'bitget']
        if parts[0] in known_exchanges:
            result["exchange"] = parts[0].upper()
            # Check if second part is market type
            if len(parts) > 1 and parts[1] in ['spot', 'futures', 'perp', 'swap']:
                result["market"] = parts[1].upper()
                # Symbol is the third part
                if len(parts) > 2:
                    result["symbol"] = parts[2].upper()
            elif len(parts) > 1:
                result["symbol"] = parts[1].upper()
        else:
            # First part is likely the symbol (e.g., bnbfdusd_backtest_...)
            result["symbol"] = parts[0].upper()

    return result
