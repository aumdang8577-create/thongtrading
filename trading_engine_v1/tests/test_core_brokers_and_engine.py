"""Unit tests for PaperSpotBroker, BinanceSpotBroker (Testnet/Live + OCO), and DayTradingEngine."""

from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch
import numpy as np
import pandas as pd
import pytest

from core.brokers import (
    BinanceSpotBroker,
    LiveTradingLockedError,
    PaperSpotBroker,
)
from core.database import TradingDatabase
from core.engine import DayTradingEngine
from core.models import (
    ExecutionMode,
    PositionStatus,
    RiskConfig,
    Side,
    SignalStatus,
    TradeSignal,
    TradingMode,
)


def _make_bars(close_prices, symbol_atr=1.0):
    ts = pd.date_range("2026-01-01", periods=len(close_prices), freq="15min", tz="UTC")
    close = np.array(close_prices, dtype=float)
    return pd.DataFrame(
        {
            "timestamp": ts,
            "open": close,
            "high": close + symbol_atr * 0.5,
            "low": close - symbol_atr * 0.5,
            "close": close,
            "volume": np.full(len(close_prices), 1000.0),
        }
    )


# ==================== PaperSpotBroker Tests ====================


def test_paper_broker_buy_sell_fees_slippage_and_oco_tie_breaker(tmp_path):
    db = TradingDatabase(str(tmp_path / "paper.db"))
    cfg = RiskConfig(fee_rate=0.001, slippage_rate=0.0005)
    broker = PaperSpotBroker(db, cfg)
    broker.reset_balance(1000.0)

    fill = broker.place_market_buy("SOL/USDT", quantity=2.0, reference_price=100.0)
    assert fill.avg_price == pytest.approx(100.05)
    assert fill.notional_usdt == pytest.approx(200.10)
    assert fill.fee_usdt == pytest.approx(0.2001)
    bal = broker.get_balance()
    assert bal.free_usdt == pytest.approx(1000.0 - 200.10 - 0.2001, rel=1e-4)

    oco = broker.place_oco_protection("SOL/USDT", quantity=2.0, stop_loss=98.0, take_profit=106.0)
    assert oco.oco_order_id.startswith("paper-oco-")

    # Tie-breaker: bar hits BOTH SL (97) and TP (107) -> MUST conservatively fill SL
    from core.models import Position

    pos = Position(
        symbol="SOL/USDT",
        strategy_name="mtf_trend_pullback",
        mode=TradingMode.PAPER,
        entry_price=fill.avg_price,
        quantity=fill.filled_qty,
        cost_usdt=fill.notional_usdt,
        entry_fee_usdt=fill.fee_usdt,
        stop_loss=98.0,
        take_profit=106.0,
        initial_stop_loss=98.0,
        atr_at_entry=1.0,
        highest_price=fill.avg_price,
        oco_order_id=oco.oco_order_id,
    )
    sl_fill = broker.sync_open_position(pos, current_price=100.0, bar_low=97.0, bar_high=107.0)
    assert sl_fill is not None
    assert sl_fill.exit_reason == "STOP_LOSS"
    assert sl_fill.avg_price < 98.0


# ==================== BinanceSpotBroker Tests ====================


def test_binance_live_mode_strictly_locked(monkeypatch):
    monkeypatch.delenv("LIVE_TRADING_ENABLED", raising=False)
    with pytest.raises(LiveTradingLockedError):
        BinanceSpotBroker(mode=TradingMode.LIVE, api_key="k", api_secret="s", live_confirmed=False)

    # Still locked if env is true but live_confirmed is False
    monkeypatch.setenv("LIVE_TRADING_ENABLED", "true")
    with pytest.raises(LiveTradingLockedError):
        BinanceSpotBroker(mode=TradingMode.LIVE, api_key="k", api_secret="s", live_confirmed=False)

    # Unlocks ONLY when both env flag AND explicit confirmation are True
    mock_ex = MagicMock()
    broker = BinanceSpotBroker(
        mode=TradingMode.LIVE,
        live_confirmed=True,
        exchange=mock_ex,
    )
    assert broker.mode == TradingMode.LIVE


def test_binance_spot_buy_oco_and_fallback_and_reconciliation():
    mock_ex = MagicMock()
    mock_ex.load_markets.return_value = {}
    mock_ex.market.return_value = {"id": "SOLUSDT"}
    mock_ex.amount_to_precision.side_effect = lambda sym, q: f"{q:.4f}"
    mock_ex.price_to_precision.side_effect = lambda sym, p: f"{p:.2f}"
    mock_ex.create_order.return_value = {
        "id": "ord-123",
        "filled": 2.0,
        "average": 150.0,
        "cost": 300.0,
        "status": "closed",
        "fee": {"cost": 0.30, "currency": "USDT"},
    }
    mock_ex.private_post_order_list_oco.return_value = {"orderListId": 998877}

    broker = BinanceSpotBroker(mode=TradingMode.TESTNET, exchange=mock_ex)
    buy_fill = broker.place_market_buy("SOL/USDT", quantity=2.0, reference_price=150.0)
    assert buy_fill.order_id == "ord-123"
    assert buy_fill.fee_usdt == pytest.approx(0.30)

    oco = broker.place_oco_protection("SOL/USDT", quantity=2.0, stop_loss=147.0, take_profit=158.0)
    assert oco.oco_order_id == "998877"
    assert oco.status == "OPEN"
    mock_ex.private_post_order_list_oco.assert_called_once()

    # Fallback to standalone STOP_LOSS_LIMIT if native OCO fails
    mock_ex.private_post_order_list_oco.side_effect = RuntimeError("OCO temporarily rejected")
    mock_ex.create_order.return_value = {"id": "sl-555", "status": "open"}
    sl_fallback = broker.place_oco_protection("SOL/USDT", quantity=2.0, stop_loss=147.0, take_profit=158.0)
    assert sl_fallback.oco_order_id == "sl:sl-555"
    assert sl_fallback.status == "SL_ONLY"

    # Reconcile filled OCO TP leg on restart
    mock_ex.private_get_orderlist.return_value = {
        "listOrderStatus": "ALL_DONE",
        "orders": [{"orderId": 1001}, {"orderId": 1002}],
    }
    mock_ex.fetch_order.side_effect = [
        {"id": "1001", "status": "canceled", "filled": 0.0, "type": "stop_loss_limit"},
        {
            "id": "1002",
            "status": "closed",
            "filled": 2.0,
            "average": 158.0,
            "cost": 316.0,
            "type": "limit_maker",
            "fee": {"cost": 0.316, "currency": "USDT"},
        },
    ]
    from core.models import Position

    pos = Position(
        symbol="SOL/USDT",
        strategy_name="mtf_trend_pullback",
        mode=TradingMode.TESTNET,
        entry_price=150.0,
        quantity=2.0,
        cost_usdt=300.0,
        entry_fee_usdt=0.30,
        stop_loss=147.0,
        take_profit=158.0,
        initial_stop_loss=147.0,
        atr_at_entry=1.5,
        highest_price=150.0,
        oco_order_id="998877",
    )
    tp_fill = broker.sync_open_position(pos, current_price=158.0)
    assert tp_fill is not None
    assert tp_fill.exit_reason == "TAKE_PROFIT"
    assert tp_fill.avg_price == pytest.approx(158.0)


# ==================== DayTradingEngine Hybrid Orchestrator Tests ====================


def test_engine_semi_auto_approval_trailing_stop_and_close(tmp_path):
    events = []
    db = TradingDatabase(str(tmp_path / "engine.db"))
    # Narrow watchlist to BTC/USDT for clean deterministic test
    for item in db.list_watchlist():
        if item.symbol != "BTC/USDT":
            db.remove_watchlist(item.symbol)

    engine = DayTradingEngine(db=db, on_event=lambda t, p: events.append((t, p)))

    # 1. Inject a valid PENDING signal (as produced by scan_once in SEMI_AUTO mode)
    sig = TradeSignal(
        symbol="BTC/USDT",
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
    db.save_signal(sig)

    # Approve signal -> buys + attaches OCO + opens position
    pos = engine.approve_signal(sig.id)
    assert pos.status == PositionStatus.OPEN
    assert pos.oco_order_id is not None
    assert db.get_signal(sig.id).status == SignalStatus.EXECUTED
    assert any(t == "position_opened" for t, _ in events)

    # 2. Simulate rally to 103.5 (+1.75R) -> Trailing stop activates & raises SL above entry!
    rally_bars = _make_bars([100.0] * 19 + [103.5], symbol_atr=1.0)
    rally_bars.loc[19, "high"] = 103.8
    rally_bars.loc[19, "low"] = 102.0
    btc_1h = _make_bars([100.0] * 60, symbol_atr=1.0)

    res_rally = engine.scan_once(
        preloaded_bundles={"BTC/USDT": {"15m": rally_bars, "1h": btc_1h, "4h": btc_1h}},
        btc_df_1h=btc_1h,
    )
    assert pos.id in res_rally["trailed_positions"]
    updated_pos = db.get_position(pos.id)
    assert updated_pos.trailing_active is True
    assert updated_pos.stop_loss > updated_pos.entry_price

    # 3. Simulate pullback hitting updated Trailing Stop -> closes position in profit!
    drop_bars = _make_bars([103.0] * 19 + [100.0], symbol_atr=1.0)
    drop_bars.loc[19, "open"] = 103.0
    drop_bars.loc[19, "low"] = updated_pos.stop_loss - 0.5
    drop_bars.loc[19, "high"] = 103.2
    res_drop = engine.scan_once(
        preloaded_bundles={"BTC/USDT": {"15m": drop_bars, "1h": btc_1h, "4h": btc_1h}},
        btc_df_1h=btc_1h,
    )
    assert pos.id in res_drop["closed_positions"]
    closed_pos = db.get_position(pos.id)
    assert closed_pos.status == PositionStatus.CLOSED
    assert closed_pos.exit_reason == "TRAILING_STOP"
    assert closed_pos.realized_pnl_usdt > 0


def test_engine_emergency_flatten_when_oco_fails(tmp_path):
    db = TradingDatabase(str(tmp_path / "oco_fail.db"))
    broker = PaperSpotBroker(db)
    broker.place_oco_protection = MagicMock(side_effect=RuntimeError("Binance OCO outage"))
    broker.place_market_sell = MagicMock(wraps=broker.place_market_sell)

    engine = DayTradingEngine(db=db, broker=broker)
    sig = TradeSignal(
        symbol="ETH/USDT",
        strategy_name="volatility_breakout",
        timeframe="15m",
        side=Side.BUY,
        entry_price=2000.0,
        stop_loss=1960.0,
        take_profit=2120.0,
        atr=20.0,
        risk_reward_ratio=2.4,
        expires_at=(datetime.now(timezone.utc) + timedelta(minutes=15)).isoformat(),
    )
    db.save_signal(sig)

    with pytest.raises(RuntimeError, match="position flattened safely"):
        engine.approve_signal(sig.id)

    # Confirm emergency market sell was executed and no open position remains
    broker.place_market_sell.assert_called_once()
    assert db.list_positions(status=PositionStatus.OPEN) == []
    assert db.get_signal(sig.id).status == SignalStatus.REJECTED


def test_engine_kill_switch_pauses_rejects_pending_and_flattens_all(tmp_path):
    db = TradingDatabase(str(tmp_path / "kill.db"))
    engine = DayTradingEngine(db=db)

    sig1 = TradeSignal(
        symbol="BTC/USDT",
        strategy_name="mtf_trend_pullback",
        timeframe="15m",
        side=Side.BUY,
        entry_price=50000.0,
        stop_loss=49000.0,
        take_profit=53000.0,
        atr=500.0,
        risk_reward_ratio=2.5,
        expires_at=(datetime.now(timezone.utc) + timedelta(minutes=15)).isoformat(),
    )
    sig2 = TradeSignal(
        symbol="SOL/USDT",
        strategy_name="volatility_breakout",
        timeframe="15m",
        side=Side.BUY,
        entry_price=150.0,
        stop_loss=147.0,
        take_profit=159.0,
        atr=1.5,
        risk_reward_ratio=2.5,
        expires_at=(datetime.now(timezone.utc) + timedelta(minutes=15)).isoformat(),
    )
    db.save_signal(sig1)
    db.save_signal(sig2)
    pos = engine.approve_signal(sig1.id)

    summary = engine.kill_switch()
    assert summary["paused"] is True
    assert summary["rejected_signals"] == 1
    assert pos.id in summary["closed_positions"]
    assert engine.is_paused() is True
    assert db.list_positions(status=PositionStatus.OPEN) == []
    assert db.get_signal(sig2.id).status == SignalStatus.REJECTED


def test_engine_full_auto_executes_only_whitelisted_strategies(tmp_path):
    db = TradingDatabase(str(tmp_path / "auto.db"))
    for item in db.list_watchlist():
        if item.symbol != "BTC/USDT":
            db.remove_watchlist(item.symbol)

    db.set_setting("execution_mode", ExecutionMode.FULL_AUTO.value)
    db.set_setting("active_strategies", ["mtf_trend_pullback"])
    db.set_setting("full_auto_strategies", ["mtf_trend_pullback"])

    engine = DayTradingEngine(db=db)
    bars = _make_bars([100.0] * 60, symbol_atr=1.0)
    fake_signal = TradeSignal(
        symbol="BTC/USDT",
        strategy_name="mtf_trend_pullback",
        timeframe="15m",
        side=Side.BUY,
        entry_price=100.0,
        stop_loss=98.0,
        take_profit=106.0,
        atr=1.0,
        risk_reward_ratio=2.5,
        expires_at=(datetime.now(timezone.utc) + timedelta(minutes=15)).isoformat(),
    )

    with patch("core.strategies.MTFTrendPullbackStrategy.evaluate_latest", return_value=fake_signal):
        out = engine.scan_once(
            preloaded_bundles={"BTC/USDT": {"15m": bars, "1h": bars, "4h": bars}},
            btc_df_1h=bars,
        )

    assert len(out["auto_executed_positions"]) == 1
    open_pos = db.list_positions(status=PositionStatus.OPEN)
    assert len(open_pos) == 1
    assert open_pos[0].symbol == "BTC/USDT"
