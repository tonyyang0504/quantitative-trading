"""
HTTP Health and Metrics Server

Provides HTTP endpoints for monitoring the trading system:
- /health - System health check (for load balancers, Kubernetes)
- /ready - Readiness check (is system ready to trade)
- /metrics - Prometheus-compatible metrics export
- /status - Full system status JSON

Usage:
    from src.utils.health_server import HealthServer
    
    # Create server with reference to trading system
    health_server = HealthServer(trading_system, port=8080)
    
    # Start in background (non-blocking)
    await health_server.start()
    
    # Stop when done
    await health_server.stop()
"""

import asyncio
import json
import logging
import time
from typing import Dict, Any, Optional, Callable
from aiohttp import web


logger = logging.getLogger(__name__)


class HealthServer:
    """
    Lightweight HTTP server for health checks and metrics exposure.
    
    Endpoints:
        GET /health - Returns 200 if system is running, 503 if not
        GET /ready - Returns 200 if system is ready to trade
        GET /metrics - Prometheus-format metrics
        GET /status - Full JSON status
    """
    
    def __init__(
        self,
        get_status_fn: Callable[[], Dict[str, Any]],
        port: int = 8080,
        host: str = "0.0.0.0"
    ):
        """
        Initialize health server.
        
        Args:
            get_status_fn: Async or sync function that returns system status dict
            port: HTTP port to listen on
            host: Host to bind to
        """
        self.get_status_fn = get_status_fn
        self.port = port
        self.host = host
        self.app = web.Application()
        self.runner: Optional[web.AppRunner] = None
        self.site: Optional[web.TCPSite] = None
        self.start_time = time.time()
        
        # Setup routes
        self.app.router.add_get('/health', self.health_handler)
        self.app.router.add_get('/ready', self.ready_handler)
        self.app.router.add_get('/metrics', self.metrics_handler)
        self.app.router.add_get('/status', self.status_handler)
        self.app.router.add_get('/', self.root_handler)
        
        logger.info(f"HealthServer initialized on {host}:{port}")
    
    async def start(self):
        """Start the HTTP server in background."""
        try:
            self.runner = web.AppRunner(self.app)
            await self.runner.setup()
            self.site = web.TCPSite(self.runner, self.host, self.port)
            await self.site.start()
            logger.info(f"Health server started at http://{self.host}:{self.port}")
        except Exception as e:
            logger.error(f"Failed to start health server: {e}")
            raise
    
    async def stop(self):
        """Stop the HTTP server."""
        if self.runner:
            await self.runner.cleanup()
            logger.info("Health server stopped")
    
    async def _get_status(self) -> Dict[str, Any]:
        """Get status from the provided function (handles async or sync)."""
        try:
            result = self.get_status_fn()
            if asyncio.iscoroutine(result):
                return await result
            return result
        except Exception as e:
            logger.error(f"Error getting status: {e}")
            return {'error': str(e)}
    
    async def root_handler(self, request: web.Request) -> web.Response:
        """Root endpoint with available endpoints."""
        endpoints = {
            'endpoints': {
                '/health': 'Health check (200 OK or 503 Service Unavailable)',
                '/ready': 'Readiness check (200 OK or 503 Not Ready)',
                '/metrics': 'Prometheus-format metrics',
                '/status': 'Full system status JSON'
            },
            'uptime_seconds': time.time() - self.start_time
        }
        return web.json_response(endpoints)
    
    async def health_handler(self, request: web.Request) -> web.Response:
        """
        Health check endpoint.
        
        Returns 200 if system is running, 503 if not.
        Used by load balancers and container orchestrators.
        """
        try:
            status = await self._get_status()
            
            # Check if system is running
            is_running = status.get('system', {}).get('running', False)
            
            if is_running:
                return web.json_response({
                    'status': 'healthy',
                    'uptime_seconds': time.time() - self.start_time
                })
            else:
                return web.json_response(
                    {'status': 'unhealthy', 'reason': 'system not running'},
                    status=503
                )
        except Exception as e:
            return web.json_response(
                {'status': 'unhealthy', 'error': str(e)},
                status=503
            )
    
    async def ready_handler(self, request: web.Request) -> web.Response:
        """
        Readiness check endpoint.
        
        Returns 200 if system is ready to accept trades, 503 if not.
        Checks for data feed connectivity and risk limits.
        """
        try:
            status = await self._get_status()
            
            # Check multiple readiness conditions
            is_running = status.get('system', {}).get('running', False)
            
            # Check trade collector connectivity
            trade_collector = status.get('trade_collector', {})
            is_connected = trade_collector.get('is_connected', False)
            
            # Check circuit breaker
            risk = status.get('risk', {})
            circuit_breaker_active = risk.get('circuit_breaker_active', False)
            
            # Check error rates
            errors = status.get('errors', {})
            consecutive_errors = errors.get('consecutive_errors', 0)
            
            ready = (
                is_running and 
                is_connected and 
                not circuit_breaker_active and
                consecutive_errors < 10
            )
            
            response_data = {
                'ready': ready,
                'checks': {
                    'running': is_running,
                    'data_feed_connected': is_connected,
                    'circuit_breaker_inactive': not circuit_breaker_active,
                    'low_error_rate': consecutive_errors < 10
                }
            }
            
            if ready:
                return web.json_response(response_data)
            else:
                return web.json_response(response_data, status=503)
                
        except Exception as e:
            return web.json_response(
                {'ready': False, 'error': str(e)},
                status=503
            )
    
    async def metrics_handler(self, request: web.Request) -> web.Response:
        """
        Prometheus-format metrics endpoint.
        
        Returns metrics in Prometheus text format for scraping.
        """
        try:
            status = await self._get_status()
            
            # Build Prometheus-format metrics
            lines = [
                '# HELP trading_system_up Is the trading system running',
                '# TYPE trading_system_up gauge',
                f"trading_system_up {1 if status.get('system', {}).get('running', False) else 0}",
                '',
                '# HELP trading_uptime_seconds Time since system started',
                '# TYPE trading_uptime_seconds gauge',
                f"trading_uptime_seconds {status.get('system', {}).get('uptime_hours', 0) * 3600}",
                '',
                '# HELP trading_trades_total Total number of trades executed',
                '# TYPE trading_trades_total counter',
                f"trading_trades_total {status.get('position', {}).get('total_trades', 0)}",
                '',
                '# HELP trading_current_position Current position quantity',
                '# TYPE trading_current_position gauge',
                f"trading_current_position {status.get('position', {}).get('current_position', 0)}",
                '',
                '# HELP trading_unrealized_pnl Current unrealized PnL',
                '# TYPE trading_unrealized_pnl gauge',
                f"trading_unrealized_pnl {status.get('position', {}).get('unrealized_pnl', 0)}",
                '',
                '# HELP trading_daily_pnl Daily realized PnL',
                '# TYPE trading_daily_pnl gauge',
                f"trading_daily_pnl {status.get('risk', {}).get('daily_pnl', 0)}",
                '',
                '# HELP trading_circuit_breaker_active Is circuit breaker triggered',
                '# TYPE trading_circuit_breaker_active gauge',
                f"trading_circuit_breaker_active {1 if status.get('risk', {}).get('circuit_breaker_active', False) else 0}",
                '',
                '# HELP trading_volume_signals_total Total volume signals generated',
                '# TYPE trading_volume_signals_total counter',
                f"trading_volume_signals_total {status.get('volume_analysis', {}).get('total_signals', 0)}",
                '',
                '# HELP trading_active_signals Current active volume signals',
                '# TYPE trading_active_signals gauge',
                f"trading_active_signals {status.get('volume_analysis', {}).get('active_signals', 0)}",
                '',
                '# HELP trading_errors_total Total errors by type',
                '# TYPE trading_errors_total counter',
            ]
            
            # Add error counts
            errors = status.get('errors', {})
            for error_type in ['trade_processing_errors', 'monitoring_errors', 'performance_tracking_errors']:
                count = errors.get(error_type, 0)
                lines.append(f'trading_errors_total{{type="{error_type}"}} {count}')
            
            lines.append('')
            lines.append('# HELP trading_consecutive_errors Current consecutive error count')
            lines.append('# TYPE trading_consecutive_errors gauge')
            lines.append(f"trading_consecutive_errors {errors.get('consecutive_errors', 0)}")
            
            # Performance metrics
            perf = status.get('performance', {})
            lines.extend([
                '',
                '# HELP trading_sharpe_ratio Current Sharpe ratio',
                '# TYPE trading_sharpe_ratio gauge',
                f"trading_sharpe_ratio {perf.get('sharpe_ratio', 0)}",
                '',
                '# HELP trading_total_pnl Total realized PnL',
                '# TYPE trading_total_pnl gauge',
                f"trading_total_pnl {perf.get('total_pnl', 0)}",
                '',
                '# HELP trading_profitable_trades Number of profitable trades',
                '# TYPE trading_profitable_trades counter',
                f"trading_profitable_trades {perf.get('profitable_trades', 0)}",
            ])
            
            content = '\n'.join(lines) + '\n'
            return web.Response(
                text=content,
                content_type='text/plain; charset=utf-8'
            )
            
        except Exception as e:
            return web.Response(
                text=f'# Error generating metrics: {e}\n',
                content_type='text/plain',
                status=500
            )
    
    async def status_handler(self, request: web.Request) -> web.Response:
        """
        Full status endpoint.
        
        Returns complete system status as JSON.
        """
        try:
            status = await self._get_status()
            return web.json_response(status)
        except Exception as e:
            return web.json_response(
                {'error': str(e)},
                status=500
            )


async def create_health_server(
    trading_system,
    port: int = 8080,
    host: str = "0.0.0.0"
) -> HealthServer:
    """
    Factory function to create and start a health server.
    
    Args:
        trading_system: Trading system instance with get_system_status() method
        port: HTTP port
        host: Host to bind
        
    Returns:
        Started HealthServer instance
    """
    server = HealthServer(
        get_status_fn=trading_system.get_system_status,
        port=port,
        host=host
    )
    await server.start()
    return server
