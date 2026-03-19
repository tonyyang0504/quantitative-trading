"""
Configuration management router.
Endpoints for listing, reading, and saving configuration files.
"""

import json

from pathlib import Path

from fastapi import APIRouter, HTTPException

from backend.models import BacktestParams, ConfigSaveRequest

router = APIRouter(prefix="/api/config", tags=["config"])


@router.get("/list")
async def list_configs():
    """List available configuration files."""
    config_path = Path(__file__).parent.parent.parent / "config"

    configs = []
    if config_path.exists():
        for file in config_path.glob("*.json"):
            configs.append(file.name)

    return configs


@router.get("/defaults")
async def get_default_params():
    """Get default parameters."""
    return BacktestParams().model_dump()


@router.get("/default")
async def get_default_config():
    """Get the default backtest_config.json file contents for frontend form."""
    config_path = Path(__file__).parent.parent.parent / "config" / "backtest_config.json"

    if not config_path.exists():
        raise HTTPException(status_code=404, detail="Default configuration not found")

    with open(config_path, 'r') as f:
        return json.load(f)


@router.get("/{config_name}")
async def get_config(config_name: str):
    """Get a specific configuration."""
    # Sanitize config_name to prevent path traversal
    if ".." in config_name or "/" in config_name or "\\" in config_name:
        raise HTTPException(status_code=400, detail="Invalid configuration name")

    config_path = Path(__file__).parent.parent.parent / "config" / config_name

    if not config_path.exists():
        raise HTTPException(status_code=404, detail="Configuration not found")

    with open(config_path, 'r') as f:
        return json.load(f)


@router.put("/{config_name}")
async def save_config(config_name: str, request: ConfigSaveRequest):
    """Save a configuration."""
    # Sanitize config_name to prevent path traversal
    if ".." in config_name or "/" in config_name or "\\" in config_name:
        raise HTTPException(status_code=400, detail="Invalid configuration name")

    config_path = Path(__file__).parent.parent.parent / "config" / config_name

    with open(config_path, 'w') as f:
        json.dump(request.config, f, indent=2)

    return {"status": "saved", "name": config_name}
