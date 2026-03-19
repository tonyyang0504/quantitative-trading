"""
Shared state for the backend API.
Centralized storage for tasks, results, strategy instances, and locks.
"""

import json
import logging
import os
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Dict

logger = logging.getLogger(__name__)

# Thread pool for running backtests
executor = ThreadPoolExecutor(max_workers=4)

# Task storage (in production, use Redis or database)
tasks: Dict[str, Dict[str, Any]] = {}
results: Dict[str, Dict[str, Any]] = {}

# Live Signal Strategy State (per symbol)
live_strategies: Dict[str, Any] = {}
live_strategy_lock = threading.Lock()


def _convert_proxy_format(raw: str) -> str:
    """Convert 'host:port:user:pass' format to 'http://user:pass@host:port'."""
    if not raw:
        return ""
    if raw.startswith("http://") or raw.startswith("https://") or raw.startswith("socks"):
        return raw
    parts = raw.split(":")
    if len(parts) == 4:
        host, port, user, passwd = parts
        return f"http://{user}:{passwd}@{host}:{port}"
    if len(parts) == 2:
        return f"http://{raw}"
    return raw


def _load_proxy_config() -> Dict[str, Any]:
    """Load proxy config from env vars, falling back to collect_config.json."""
    config = {
        "enabled": os.getenv("PROXY_ENABLED", "false").lower() == "true",
        "http_proxy": os.getenv("HTTP_PROXY", ""),
        "https_proxy": os.getenv("HTTPS_PROXY", ""),
        "socks_proxy": os.getenv("SOCKS_PROXY", ""),
    }

    # If env vars have proxy configured, use them
    if config["enabled"] and (config["http_proxy"] or config["https_proxy"]):
        return config

    # Fallback: load from collect_config.json
    try:
        config_path = Path(__file__).parent.parent / "config" / "collect_config.json"
        if config_path.exists():
            with open(config_path, "r") as f:
                collect_cfg = json.load(f)
            proxy_section = collect_cfg.get("proxy", {})
            if proxy_section.get("enabled"):
                http_proxy = _convert_proxy_format(proxy_section.get("http_proxy", ""))
                https_proxy = _convert_proxy_format(proxy_section.get("https_proxy", ""))
                if http_proxy or https_proxy:
                    config["enabled"] = True
                    config["http_proxy"] = http_proxy
                    config["https_proxy"] = https_proxy
                    config["socks_proxy"] = proxy_section.get("socks_proxy", "")
                    logger.info(f"Loaded proxy config from collect_config.json (http_proxy: {http_proxy[:30]}...)")
    except Exception as e:
        logger.warning(f"Failed to load proxy from collect_config.json: {e}")

    return config


# Proxy configuration (loaded from env vars, falling back to collect_config.json)
proxy_config = _load_proxy_config()
