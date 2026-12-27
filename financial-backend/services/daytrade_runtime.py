"""Singleton Runtime managing DayTradingEngine, WebSocket broadcasts, Scanner & Telegram loops."""

from __future__ import annotations

import asyncio
import logging
import os
import sys
import threading
from typing import Any, Dict, List, Optional, Set
from fastapi import WebSocket

# Make trading_engine_v1 importable whether running locally or inside Docker
_BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_REPO_ROOT = os.path.dirname(_BACKEND_DIR)
_ENGINE_DIR = os.path.join(_REPO_ROOT, "trading_engine_v1")
if os.path.isdir(_ENGINE_DIR) and _ENGINE_DIR not in sys.path:
    sys.path.insert(0, _ENGINE_DIR)

from core.backtester import RealisticBacktester  # noqa: E402
from core.database import TradingDatabase  # noqa: E402
from core.engine import DayTradingEngine  # noqa: E402
from core.market_data import BinanceMarketData  # noqa: E402
from core.telegram_bot import TelegramBotController  # noqa: E402


class WebSocketHub:
    """Tracks active FastAPI WebSocket connections and broadcasts JSON messages thread-safely."""

    def __init__(self) -> None:
        self._connections: Set[WebSocket] = set()
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self.logger = logging.getLogger("daytrade.ws")

    def bind_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    async def connect(self, ws: WebSocket) -> None:
        await ws.accept()
        self._connections.add(ws)

    def disconnect(self, ws: WebSocket) -> None:
        self._connections.discard(ws)

    async def broadcast(self, message: Dict[str, Any]) -> None:
        dead: List[WebSocket] = []
        for ws in list(self._connections):
            try:
                await ws.send_json(message)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self._connections.discard(ws)

    def broadcast_threadsafe(self, message: Dict[str, Any]) -> None:
        if not self._connections or self._loop is None or self._loop.is_closed():
            return
        try:
            asyncio.run_coroutine_threadsafe(self.broadcast(message), self._loop)
        except Exception as exc:
            self.logger.debug("WS broadcast skipped: %s", exc)


class DayTradeRuntime:
    """Holds shared engine state, thread lock, WebSocket hub, Telegram bot, and background tasks."""

    def __init__(
        self,
        db_path: Optional[str] = None,
        market_data: Optional[BinanceMarketData] = None,
    ) -> None:
        self.logger = logging.getLogger("daytrade.runtime")
        self.lock = threading.RLock()
        self.ws_hub = WebSocketHub()

        resolved_db = db_path or os.getenv("DAYTRADE_DB_PATH") or None
        self.db = TradingDatabase(resolved_db)
        self.market_data = market_data or self._init_market_data()
        self.engine = DayTradingEngine(
            db=self.db,
            market_data=self.market_data,
            on_event=self._on_engine_event,
        )
        self.telegram = TelegramBotController(engine=self.engine)
        self._bg_tasks: List[asyncio.Task] = []
        self._stop_event = asyncio.Event()

    @staticmethod
    def _init_market_data() -> Optional[BinanceMarketData]:
        try:
            return BinanceMarketData()
        except Exception:
            # Allows running in environments without ccxt installed (e.g., mocked tests)
            return None

    def _on_engine_event(self, event_type: str, payload: Dict[str, Any]) -> None:
        # 1. Push to Telegram (if configured)
        try:
            self.telegram.handle_engine_event(event_type, payload)
        except Exception as exc:
            self.logger.error("Telegram event push failed: %s", exc)

        # 2. Broadcast to connected WebSocket UI clients
        self.ws_hub.broadcast_threadsafe(
            {
                "type": "engine_event",
                "event": event_type,
                "payload": payload,
            }
        )

    def get_backtester(self) -> RealisticBacktester:
        return RealisticBacktester(risk_config=self.engine.risk_config)

    async def start_background_tasks(self) -> None:
        self.ws_hub.bind_loop(asyncio.get_running_loop())
        if os.getenv("DAYTRADE_DISABLE_BG_TASKS", "").lower() == "true":
            return

        self._stop_event = asyncio.Event()
        scan_interval = max(10, int(os.getenv("SCAN_INTERVAL_SECONDS", "30")))

        async def _scanner_loop() -> None:
            while not self._stop_event.is_set():
                try:
                    if self.market_data is not None:
                        result = await asyncio.to_thread(self._locked_scan)
                        await self.ws_hub.broadcast({"type": "scan_result", "payload": result})
                        snap = await asyncio.to_thread(self._locked_snapshot)
                        await self.ws_hub.broadcast({"type": "status_snapshot", "payload": snap})
                except Exception as exc:
                    self.logger.error("Background scanner tick failed: %s", exc)
                try:
                    await asyncio.wait_for(self._stop_event.wait(), timeout=scan_interval)
                except asyncio.TimeoutError:
                    pass

        async def _telegram_loop() -> None:
            while not self._stop_event.is_set():
                if self.telegram.enabled:
                    try:
                        await asyncio.to_thread(self._locked_telegram_poll)
                    except Exception as exc:
                        self.logger.error("Telegram poll error: %s", exc)
                try:
                    await asyncio.wait_for(self._stop_event.wait(), timeout=2.0)
                except asyncio.TimeoutError:
                    pass

        self._bg_tasks = [
            asyncio.create_task(_scanner_loop(), name="daytrade-scanner"),
            asyncio.create_task(_telegram_loop(), name="daytrade-telegram"),
        ]

    async def stop_background_tasks(self) -> None:
        self._stop_event.set()
        for task in self._bg_tasks:
            task.cancel()
        if self._bg_tasks:
            await asyncio.gather(*self._bg_tasks, return_exceptions=True)
        self._bg_tasks = []

    def _locked_scan(self) -> Dict[str, Any]:
        with self.lock:
            return self.engine.scan_once()

    def _locked_snapshot(self) -> Dict[str, Any]:
        with self.lock:
            return self.engine.get_status_snapshot()

    def _locked_telegram_poll(self) -> List[str]:
        with self.lock:
            return self.telegram.poll_once(timeout=5)


_runtime_instance: Optional[DayTradeRuntime] = None


def get_runtime() -> DayTradeRuntime:
    global _runtime_instance
    if _runtime_instance is None:
        _runtime_instance = DayTradeRuntime()
    return _runtime_instance


def set_runtime(runtime: DayTradeRuntime) -> None:
    """Override singleton runtime (used by unit tests)."""
    global _runtime_instance
    _runtime_instance = runtime
