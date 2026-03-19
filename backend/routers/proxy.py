"""
Proxy configuration and testing endpoints.
"""

import logging
import requests

from fastapi import APIRouter

from backend.state import proxy_config
from backend.models import ProxySettings

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/proxy", tags=["proxy"])


@router.get("/config")
async def get_proxy_config():
    """Get current proxy configuration."""
    return proxy_config


@router.post("/config")
async def update_proxy_config(settings: ProxySettings):
    """Update proxy configuration."""
    proxy_config.update(settings.dict())
    logger.info(f"Proxy config updated: enabled={proxy_config['enabled']}")
    return {"status": "success", "config": proxy_config}


@router.get("/test")
async def test_proxy_connection():
    """Test proxy connection to Binance."""
    test_url = "https://fapi.binance.com/fapi/v1/time"

    try:
        if proxy_config["enabled"]:
            proxy_url = proxy_config.get("https_proxy") or proxy_config.get("http_proxy")
            if proxy_url:
                proxies = {
                    'http': proxy_url,
                    'https': proxy_url
                }
                logger.info(f"Testing with proxy: {proxy_url}")
                resp = requests.get(test_url, proxies=proxies, timeout=15)
            else:
                resp = requests.get(test_url, timeout=15)
        else:
            resp = requests.get(test_url, timeout=15)

        if resp.status_code == 200:
            data = resp.json()
            return {
                "status": "success",
                "message": "Connected to Binance successfully",
                "server_time": data.get("serverTime"),
                "proxy_used": proxy_config["enabled"]
            }
        elif resp.status_code == 451:
            return {
                "status": "error",
                "message": "HTTP 451: Binance blocked - proxy may not be working",
                "proxy_used": proxy_config["enabled"]
            }
        else:
            return {
                "status": "error",
                "message": f"HTTP Error {resp.status_code}",
                "proxy_used": proxy_config["enabled"]
            }
    except requests.exceptions.ProxyError as e:
        return {
            "status": "error",
            "message": f"Proxy connection failed: {str(e)[:100]}",
            "proxy_used": proxy_config["enabled"]
        }
    except requests.exceptions.Timeout:
        return {
            "status": "error",
            "message": "Connection timeout - proxy may be unreachable",
            "proxy_used": proxy_config["enabled"]
        }
    except Exception as e:
        return {
            "status": "error",
            "message": str(e),
            "proxy_used": proxy_config["enabled"]
        }
