"""FastAPI REST & WebSocket routes for the Crypto Spot Day-Trading Cockpit."""

from __future__ import annotations

import asyncio
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, HTTPException, Query, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field

from services.daytrade_runtime import get_runtime
from core.brokers.base import LiveTradingLockedError
from core.indicators import ema, intraday_vwap
from core.models import ExecutionMode, PositionStatus, RiskConfig, SignalStatus, TradingMode
from core.strategies import StrategyRegistry

router = APIRouter()
ws_router = APIRouter()


# ---------------- Request Schemas ----------------


class ModeUpdateRequest(BaseModel):
    trading_mode: Optional[TradingMode] = None
    execution_mode: Optional[ExecutionMode] = None
    live_confirmed: bool = False
    active_strategies: Optional[List[str]] = None
    full_auto_strategies: Optional[List[str]] = None


class PauseRequest(BaseModel):
    paused: bool


class WatchlistUpsertRequest(BaseModel):
    symbol: str
    enabled: bool = True
    timeframe: str = "15m"


class PaperResetRequest(BaseModel):
    initial_usdt: float = Field(default=1000.0, gt=0)


class RiskConfigRequest(BaseModel):
    max_risk_per_trade_pct: float = Field(default=0.01, gt=0, le=0.05)
    max_concurrent_positions: int = Field(default=3, ge=1, le=10)
    daily_loss_limit_pct: float = Field(default=0.03, gt=0, le=0.20)
    min_rr_ratio: float = Field(default=2.0, ge=1.0, le=10.0)
    fee_rate: float = Field(default=0.001, ge=0.0, le=0.01)
    slippage_rate: float = Field(default=0.0005, ge=0.0, le=0.01)
    max_position_pct: float = Field(default=0.35, gt=0.05, le=1.0)
    min_notional_usdt: float = Field(default=10.0, ge=5.0)
    trailing_activation_r: float = Field(default=1.0, ge=0.25, le=5.0)
    trailing_atr_mult: float = Field(default=2.0, ge=0.5, le=5.0)
    require_btc_regime: bool = True


class BacktestRunRequest(BaseModel):
    symbol: str = "BTC/USDT"
    strategy_name: str = "mtf_trend_pullback"
    days: int = Field(default=30, ge=3, le=180)
    initial_capital: float = Field(default=1000.0, gt=0)
    walk_forward: bool = True
    params: Optional[Dict[str, Any]] = None


# ---------------- Status, Mode & Emergency Controls ----------------


@router.get("/status")
async def get_daytrade_status():
    rt = get_runtime()
    with rt.lock:
        snap = rt.engine.get_status_snapshot()
        snap["telegram_enabled"] = rt.telegram.enabled
        snap["available_strategies"] = StrategyRegistry.list_strategies()
        return snap


@router.post("/scan")
async def trigger_manual_scan():
    rt = get_runtime()
    if rt.market_data is None:
        raise HTTPException(status_code=503, detail="Market data client unavailable (ccxt not installed).")
    result = await asyncio.to_thread(rt._locked_scan)
    snap = await asyncio.to_thread(rt._locked_snapshot)
    await rt.ws_hub.broadcast({"type": "scan_result", "payload": result})
    await rt.ws_hub.broadcast({"type": "status_snapshot", "payload": snap})
    return result


@router.post("/mode")
async def update_engine_mode(payload: ModeUpdateRequest):
    rt = get_runtime()
    try:
        with rt.lock:
            out = rt.engine.switch_mode(
                trading_mode=payload.trading_mode,
                execution_mode=payload.execution_mode,
                live_confirmed=payload.live_confirmed,
            )
            if payload.active_strategies is not None:
                valid = {s["name"] for s in StrategyRegistry.list_strategies()}
                unknown = [s for s in payload.active_strategies if s not in valid]
                if unknown:
                    raise ValueError(f"Unknown strategy names: {unknown}")
                rt.db.set_setting("active_strategies", payload.active_strategies)
            if payload.full_auto_strategies is not None:
                rt.db.set_setting("full_auto_strategies", payload.full_auto_strategies)
            snap = rt.engine.get_status_snapshot()
    except LiveTradingLockedError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    await rt.ws_hub.broadcast({"type": "status_snapshot", "payload": snap})
    return {
        **out,
        "active_strategies": snap["active_strategies"],
        "full_auto_strategies": snap["full_auto_strategies"],
    }


@router.post("/pause")
async def toggle_pause(payload: PauseRequest):
    rt = get_runtime()
    with rt.lock:
        paused = rt.engine.set_paused(payload.paused)
        snap = rt.engine.get_status_snapshot()
    await rt.ws_hub.broadcast({"type": "status_snapshot", "payload": snap})
    return {"paused": paused}


@router.post("/kill-switch")
async def trigger_kill_switch():
    rt = get_runtime()
    with rt.lock:
        summary = rt.engine.kill_switch()
        snap = rt.engine.get_status_snapshot()
    await rt.ws_hub.broadcast({"type": "status_snapshot", "payload": snap})
    return summary


@router.post("/paper/reset")
async def reset_paper_account(payload: PaperResetRequest):
    rt = get_runtime()
    with rt.lock:
        if rt.engine.trading_mode != TradingMode.PAPER:
            raise HTTPException(status_code=400, detail="Paper reset is only allowed in PAPER mode.")
        if hasattr(rt.engine.broker, "reset_balance"):
            rt.engine.broker.reset_balance(payload.initial_usdt)
        snap = rt.engine.get_status_snapshot()
    await rt.ws_hub.broadcast({"type": "status_snapshot", "payload": snap})
    return {"ok": True, "balance": snap["balance"]}


# ---------------- Watchlist CRUD ----------------


@router.get("/watchlist")
async def get_crypto_watchlist():
    rt = get_runtime()
    with rt.lock:
        return [w.to_dict() for w in rt.db.list_watchlist()]


@router.post("/watchlist")
async def upsert_crypto_watchlist(payload: WatchlistUpsertRequest):
    rt = get_runtime()
    with rt.lock:
        item = rt.db.upsert_watchlist(payload.symbol, enabled=payload.enabled, timeframe=payload.timeframe)
        snap = rt.engine.get_status_snapshot()
    await rt.ws_hub.broadcast({"type": "status_snapshot", "payload": snap})
    return item.to_dict()


@router.delete("/watchlist/{symbol:path}")
async def delete_crypto_watchlist(symbol: str):
    rt = get_runtime()
    with rt.lock:
        removed = rt.db.remove_watchlist(symbol)
        snap = rt.engine.get_status_snapshot()
    await rt.ws_hub.broadcast({"type": "status_snapshot", "payload": snap})
    return {"ok": removed, "symbol": symbol.upper()}


# ---------------- Signals & Human-in-the-Loop Approval ----------------


@router.get("/signals")
async def list_signals(status: Optional[SignalStatus] = None, limit: int = Query(default=50, ge=1, le=200)):
    rt = get_runtime()
    with rt.lock:
        return [s.to_dict() for s in rt.db.list_signals(status=status, limit=limit)]


@router.post("/signals/{signal_id}/approve")
async def approve_signal(signal_id: str):
    rt = get_runtime()
    try:
        with rt.lock:
            pos = rt.engine.approve_signal(signal_id, auto=False)
            snap = rt.engine.get_status_snapshot()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    await rt.ws_hub.broadcast({"type": "status_snapshot", "payload": snap})
    return pos.to_dict()


@router.post("/signals/{signal_id}/reject")
async def reject_signal(signal_id: str):
    rt = get_runtime()
    with rt.lock:
        ok = rt.engine.reject_signal(signal_id)
        if not ok:
            raise HTTPException(status_code=404, detail="Pending signal not found.")
        snap = rt.engine.get_status_snapshot()
    await rt.ws_hub.broadcast({"type": "status_snapshot", "payload": snap})
    return {"ok": True, "id": signal_id}


# ---------------- Positions & Trade Journal ----------------


@router.get("/positions")
async def list_positions(
    status: Optional[PositionStatus] = None,
    limit: int = Query(default=100, ge=1, le=500),
):
    rt = get_runtime()
    with rt.lock:
        return [p.to_dict() for p in rt.db.list_positions(status=status, limit=limit)]


@router.post("/positions/{position_id}/close")
async def close_position(position_id: str):
    rt = get_runtime()
    try:
        with rt.lock:
            closed = rt.engine.close_position(position_id, reason="MANUAL_CLOSE")
            snap = rt.engine.get_status_snapshot()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    await rt.ws_hub.broadcast({"type": "status_snapshot", "payload": snap})
    return closed.to_dict()


@router.get("/journal")
async def get_trade_journal(limit: int = Query(default=100, ge=1, le=500)):
    rt = get_runtime()
    with rt.lock:
        return rt.db.list_journal(limit=limit)


# ---------------- Risk Config & Strategies ----------------


@router.get("/risk")
async def get_risk_settings():
    rt = get_runtime()
    with rt.lock:
        return rt.engine.risk_config.to_dict()


@router.put("/risk")
async def update_risk_settings(payload: RiskConfigRequest):
    rt = get_runtime()
    with rt.lock:
        new_cfg = RiskConfig(**payload.model_dump())
        updated = rt.engine.reload_risk_config(new_cfg)
        snap = rt.engine.get_status_snapshot()
    await rt.ws_hub.broadcast({"type": "status_snapshot", "payload": snap})
    return updated.to_dict()


@router.get("/strategies")
async def list_strategies():
    return StrategyRegistry.list_strategies()


# ---------------- Live Chart Candles (for TradingView Lightweight Charts) ----------------


@router.get("/candles")
async def get_candles(
    symbol: str = Query(default="BTC/USDT"),
    timeframe: str = Query(default="15m"),
    days: int = Query(default=3, ge=1, le=30),
):
    rt = get_runtime()
    if rt.market_data is None:
        raise HTTPException(status_code=503, detail="Market data client unavailable.")

    def _fetch() -> Dict[str, Any]:
        df = rt.market_data.fetch_ohlcv_history(
            symbol=symbol, timeframe=timeframe, days=days, use_cache=True, cache_ttl_minutes=2
        )
        if df.empty:
            return {"symbol": symbol, "timeframe": timeframe, "candles": [], "ema20": [], "ema50": [], "vwap": []}

        df = df.tail(350).reset_index(drop=True)
        e20 = ema(df["close"], 20)
        e50 = ema(df["close"], 50)
        vw = intraday_vwap(df)

        candles = []
        ema20_pts = []
        ema50_pts = []
        vwap_pts = []
        for idx, row in df.iterrows():
            ts_sec = int(row["timestamp"].timestamp())
            candles.append(
                {
                    "time": ts_sec,
                    "open": round(float(row["open"]), 6),
                    "high": round(float(row["high"]), 6),
                    "low": round(float(row["low"]), 6),
                    "close": round(float(row["close"]), 6),
                    "volume": round(float(row["volume"]), 4),
                }
            )
            if not (e20.iloc[idx] != e20.iloc[idx]):  # not NaN
                ema20_pts.append({"time": ts_sec, "value": round(float(e20.iloc[idx]), 6)})
            if not (e50.iloc[idx] != e50.iloc[idx]):
                ema50_pts.append({"time": ts_sec, "value": round(float(e50.iloc[idx]), 6)})
            if not (vw.iloc[idx] != vw.iloc[idx]):
                vwap_pts.append({"time": ts_sec, "value": round(float(vw.iloc[idx]), 6)})

        return {
            "symbol": symbol,
            "timeframe": timeframe,
            "candles": candles,
            "ema20": ema20_pts,
            "ema50": ema50_pts,
            "vwap": vwap_pts,
        }

    try:
        return await asyncio.to_thread(_fetch)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Failed to fetch candles for {symbol}: {exc}") from exc


# ---------------- Backtest Lab ----------------


@router.get("/backtests")
async def list_backtest_runs(limit: int = Query(default=30, ge=1, le=100)):
    rt = get_runtime()
    with rt.lock:
        return rt.db.list_backtest_runs(limit=limit)


@router.post("/backtests/run")
async def run_backtest_endpoint(payload: BacktestRunRequest):
    rt = get_runtime()
    if rt.market_data is None:
        raise HTTPException(status_code=503, detail="Market data client unavailable.")
    try:
        strategy = StrategyRegistry.get(payload.strategy_name, params=payload.params)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    def _run() -> Dict[str, Any]:
        bundle = rt.market_data.fetch_mtf_bundle(payload.symbol, days=payload.days, use_cache=True)
        btc_1h = rt.market_data.fetch_ohlcv_history(
            "BTC/USDT", "1h", days=max(payload.days + 15, 45), use_cache=True
        )
        bt = rt.get_backtester()
        res = bt.run(
            symbol=payload.symbol,
            strategy=strategy,
            df_15m=bundle["15m"],
            df_1h=bundle["1h"],
            df_4h=bundle["4h"],
            btc_df_1h=btc_1h,
            initial_capital=payload.initial_capital,
        )
        wf_dict = None
        if payload.walk_forward and len(bundle["15m"]) >= 100:
            wf = bt.walk_forward_validate(
                symbol=payload.symbol,
                strategy_name=payload.strategy_name,
                df_15m=bundle["15m"],
                df_1h=bundle["1h"],
                df_4h=bundle["4h"],
                btc_df_1h=btc_1h,
                initial_capital=payload.initial_capital,
                params=payload.params,
            )
            wf_dict = wf.to_dict()

        with rt.lock:
            run_id = rt.db.save_backtest_run(
                symbol=payload.symbol,
                strategy_name=payload.strategy_name,
                timeframe="15m",
                start_time=res.start_time,
                end_time=res.end_time,
                params=res.params,
                metrics=res.metrics.to_dict(),
                live_ready=res.metrics.live_ready,
            )
        out = res.to_dict()
        out["id"] = run_id
        out["walk_forward"] = wf_dict
        return out

    try:
        return await asyncio.to_thread(_run)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Backtest execution failed: {exc}") from exc


# ---------------- WebSocket Real-time Stream ----------------


@ws_router.websocket("/ws/daytrade")
async def daytrade_websocket(ws: WebSocket):
    rt = get_runtime()
    await rt.ws_hub.connect(ws)
    try:
        # Send immediate initial snapshot on connect
        with rt.lock:
            snap = rt.engine.get_status_snapshot()
            snap["telegram_enabled"] = rt.telegram.enabled
        await ws.send_json({"type": "status_snapshot", "payload": snap})

        # Keep connection alive; clients may send "ping" or "refresh"
        while True:
            text = await ws.receive_text()
            if text.strip().lower() == "refresh":
                with rt.lock:
                    snap = rt.engine.get_status_snapshot()
                await ws.send_json({"type": "status_snapshot", "payload": snap})
            elif text.strip().lower() == "ping":
                await ws.send_json({"type": "pong"})
    except WebSocketDisconnect:
        rt.ws_hub.disconnect(ws)
    except Exception:
        rt.ws_hub.disconnect(ws)
