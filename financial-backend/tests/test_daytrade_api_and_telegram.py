"""Integration & unit tests for FastAPI Day-Trade REST API, WebSocket hub, and Telegram Bot."""

from datetime import datetime, timedelta, timezone
import os
import sys
from unittest.mock import MagicMock
import numpy as np
import pandas as pd
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

# Add financial-backend and trading_engine_v1 to sys.path
_TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
_BACKEND_DIR = os.path.dirname(_TESTS_DIR)
_ENGINE_DIR = os.path.join(os.path.dirname(_BACKEND_DIR), "trading_engine_v1")
for p in (_BACKEND_DIR, _ENGINE_DIR):
    if p not in sys.path:
        sys.path.insert(0, p)

from routes.daytrade import router as daytrade_router, ws_router as daytrade_ws_router
from services.daytrade_runtime import DayTradeRuntime, set_runtime
from core.models import Side, SignalStatus, TradeSignal
from core.telegram_bot import TelegramBotController


def _make_fake_df(n=250, start="2026-01-01"):
    rng = np.random.default_rng(7)
    ts = pd.date_range(start=start, periods=n, freq="15min", tz="UTC")
    close = 100.0 + np.cumsum(rng.normal(0.05, 0.4, size=n))
    close = np.maximum(close, 10.0)
    return pd.DataFrame(
        {
            "timestamp": ts,
            "open": close,
            "high": close + 0.6,
            "low": close - 0.6,
            "close": close,
            "volume": np.full(n, 1500.0),
        }
    )


@pytest.fixture
def api_env(tmp_path, monkeypatch):
    monkeypatch.setenv("DAYTRADE_DISABLE_BG_TASKS", "true")
    monkeypatch.delenv("LIVE_TRADING_ENABLED", raising=False)

    mock_md = MagicMock()
    df_15m = _make_fake_df(300)
    mock_md.fetch_ohlcv_history.return_value = df_15m
    mock_md.fetch_mtf_bundle.return_value = {"15m": df_15m, "1h": df_15m, "4h": df_15m}
    mock_md.fetch_latest_price.return_value = float(df_15m["close"].iloc[-1])

    rt = DayTradeRuntime(db_path=str(tmp_path / "api_test.db"), market_data=mock_md)
    set_runtime(rt)

    app = FastAPI()
    app.include_router(daytrade_router, prefix="/api/daytrade")
    app.include_router(daytrade_ws_router)
    client = TestClient(app)
    return client, rt


def test_status_watchlist_risk_and_live_mode_lock(api_env):
    client, _ = api_env

    # 1. Status snapshot
    r = client.get("/api/daytrade/status")
    assert r.status_code == 200
    data = r.json()
    assert data["trading_mode"] == "PAPER"
    assert data["execution_mode"] == "SEMI_AUTO"
    assert len(data["available_strategies"]) == 3

    # 2. Watchlist CRUD
    r_add = client.post("/api/daytrade/watchlist", json={"symbol": "LINK", "enabled": True, "timeframe": "15m"})
    assert r_add.status_code == 200
    assert r_add.json()["symbol"] == "LINK/USDT"

    r_del = client.delete("/api/daytrade/watchlist/LINK/USDT")
    assert r_del.status_code == 200
    assert r_del.json()["ok"] is True

    # 3. Risk update
    r_risk = client.put(
        "/api/daytrade/risk",
        json={
            "max_risk_per_trade_pct": 0.008,
            "max_concurrent_positions": 2,
            "daily_loss_limit_pct": 0.03,
            "min_rr_ratio": 2.0,
        },
    )
    assert r_risk.status_code == 200
    assert r_risk.json()["max_concurrent_positions"] == 2

    # 4. LIVE mode MUST return HTTP 403 when locked
    r_live = client.post("/api/daytrade/mode", json={"trading_mode": "LIVE", "live_confirmed": False})
    assert r_live.status_code == 403


def test_signal_approve_position_close_kill_switch_and_journal(api_env):
    client, rt = api_env

    sig = TradeSignal(
        symbol="SOL/USDT",
        strategy_name="mtf_trend_pullback",
        timeframe="15m",
        side=Side.BUY,
        entry_price=100.0,
        stop_loss=98.0,
        take_profit=106.0,
        atr=1.0,
        risk_reward_ratio=2.4,
        expires_at=(datetime.now(timezone.utc) + timedelta(minutes=15)).isoformat(),
    )
    rt.db.save_signal(sig)

    # Approve via REST
    r_app = client.post(f"/api/daytrade/signals/{sig.id}/approve")
    assert r_app.status_code == 200
    pos_id = r_app.json()["id"]

    # Open positions lists it
    r_pos = client.get("/api/daytrade/positions?status=OPEN")
    assert r_pos.status_code == 200
    assert len(r_pos.json()) == 1

    # Close manually via REST
    r_close = client.post(f"/api/daytrade/positions/{pos_id}/close")
    assert r_close.status_code == 200
    assert r_close.json()["status"] == "CLOSED"

    # Journal recorded BUY & SELL
    r_journal = client.get("/api/daytrade/journal")
    assert r_journal.status_code == 200
    assert len(r_journal.json()) == 2

    # Kill Switch pauses engine
    r_kill = client.post("/api/daytrade/kill-switch")
    assert r_kill.status_code == 200
    assert r_kill.json()["paused"] is True


def test_candles_backtest_and_websocket_stream(api_env):
    client, _ = api_env

    # Candles endpoint returns OHLCV + EMA20/EMA50/VWAP
    r_candles = client.get("/api/daytrade/candles?symbol=BTC/USDT&timeframe=15m&days=3")
    assert r_candles.status_code == 200
    cdata = r_candles.json()
    assert len(cdata["candles"]) > 0
    assert len(cdata["vwap"]) > 0

    # Backtest endpoint runs and persists to SQLite
    r_bt = client.post(
        "/api/daytrade/backtests/run",
        json={"symbol": "BTC/USDT", "strategy_name": "volatility_breakout", "days": 14, "walk_forward": True},
    )
    assert r_bt.status_code == 200
    bdata = r_bt.json()
    assert "metrics" in bdata
    assert "walk_forward" in bdata

    r_list = client.get("/api/daytrade/backtests")
    assert r_list.status_code == 200
    assert len(r_list.json()) == 1

    # WebSocket sends immediate status_snapshot and answers ping
    with client.websocket_connect("/ws/daytrade") as ws:
        initial = ws.receive_json()
        assert initial["type"] == "status_snapshot"
        assert initial["payload"]["trading_mode"] == "PAPER"

        ws.send_text("ping")
        pong = ws.receive_json()
        assert pong["type"] == "pong"


def test_telegram_controller_security_guard_and_inline_approval(api_env):
    _, rt = api_env
    tg = TelegramBotController(engine=rt.engine, bot_token="fake-token", chat_id="99999")
    tg.send_message = MagicMock(return_value=True)
    tg.answer_callback = MagicMock()

    sig = TradeSignal(
        symbol="ETH/USDT",
        strategy_name="mtf_trend_pullback",
        timeframe="15m",
        side=Side.BUY,
        entry_price=2000.0,
        stop_loss=1960.0,
        take_profit=2120.0,
        atr=18.0,
        risk_reward_ratio=2.4,
        expires_at=(datetime.now(timezone.utc) + timedelta(minutes=15)).isoformat(),
    )
    rt.db.save_signal(sig)

    # 1. Outgoing signal_created sends inline keyboard with Approve/Reject callbacks
    tg.handle_engine_event("signal_created", sig.to_dict())
    tg.send_message.assert_called_once()
    _, kwargs = tg.send_message.call_args
    kb = kwargs["inline_keyboard"]
    assert kb[0][0]["callback_data"] == f"approve:{sig.id}"
    assert kb[0][1]["callback_data"] == f"reject:{sig.id}"

    # 2. Unauthorized chat_id is blocked
    unauth_res = tg.process_update(
        {
            "update_id": 1,
            "callback_query": {
                "id": "cb-1",
                "from": {"id": "11111"},
                "message": {"chat": {"id": "11111"}},
                "data": f"approve:{sig.id}",
            },
        }
    )
    assert unauth_res is None
    assert rt.db.get_signal(sig.id).status == SignalStatus.PENDING

    # 3. Authorized owner clicks Approve inline button -> opens position!
    auth_res = tg.process_update(
        {
            "update_id": 2,
            "callback_query": {
                "id": "cb-2",
                "from": {"id": "99999"},
                "message": {"chat": {"id": "99999"}},
                "data": f"approve:{sig.id}",
            },
        }
    )
    assert "Approved & opened ETH/USDT" in auth_res
    assert rt.db.get_signal(sig.id).status == SignalStatus.EXECUTED

    # 4. Authorized owner sends /pause command
    pause_res = tg.process_update(
        {
            "update_id": 3,
            "message": {"chat": {"id": "99999"}, "text": "/pause"},
        }
    )
    assert "PAUSED" in pause_res
    assert rt.engine.is_paused() is True
