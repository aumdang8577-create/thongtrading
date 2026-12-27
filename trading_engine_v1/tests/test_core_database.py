"""Unit tests for SQLite TradingDatabase persistence."""

from core.database import DEFAULT_WATCHLIST, TradingDatabase
from core.models import (
    Position,
    PositionStatus,
    RiskConfig,
    Side,
    SignalStatus,
    TradeSignal,
    TradingMode,
)


def test_default_seed_and_watchlist_crud(tmp_path):
    db = TradingDatabase(str(tmp_path / "test.db"))
    wl = db.list_watchlist()
    assert len(wl) == len(DEFAULT_WATCHLIST)
    assert wl[0].symbol == "BTC/USDT"

    added = db.upsert_watchlist("avax", enabled=True, timeframe="15m")
    assert added.symbol == "AVAX/USDT"
    assert any(item.symbol == "AVAX/USDT" for item in db.list_watchlist())

    assert db.remove_watchlist("AVAX/USDT") is True
    assert all(item.symbol != "AVAX/USDT" for item in db.list_watchlist())


def test_signals_positions_journal_and_settings(tmp_path):
    db = TradingDatabase(str(tmp_path / "test.db"))

    # Risk config roundtrip
    custom_cfg = RiskConfig(max_risk_per_trade_pct=0.0075, max_concurrent_positions=2)
    db.set_risk_config(custom_cfg)
    loaded_cfg = db.get_risk_config()
    assert loaded_cfg.max_risk_per_trade_pct == 0.0075
    assert loaded_cfg.max_concurrent_positions == 2

    # Signal persistence & status transition
    sig = TradeSignal(
        symbol="SOL/USDT",
        strategy_name="mtf_trend_pullback",
        timeframe="15m",
        side=Side.BUY,
        entry_price=150.0,
        stop_loss=147.0,
        take_profit=158.0,
        atr=1.8,
        risk_reward_ratio=2.3,
        reasons=["1h Uptrend", "EMA20 Reclaim"],
    )
    db.save_signal(sig)
    fetched = db.get_signal(sig.id)
    assert fetched is not None
    assert fetched.symbol == "SOL/USDT"
    assert fetched.status == SignalStatus.PENDING

    assert db.update_signal_status(sig.id, SignalStatus.APPROVED) is True
    assert db.get_signal(sig.id).status == SignalStatus.APPROVED

    # Position persistence
    pos = Position(
        symbol="SOL/USDT",
        strategy_name="mtf_trend_pullback",
        mode=TradingMode.PAPER,
        entry_price=150.075,
        quantity=2.0,
        cost_usdt=300.15,
        entry_fee_usdt=0.30015,
        stop_loss=147.0,
        take_profit=158.0,
        initial_stop_loss=147.0,
        atr_at_entry=1.8,
        highest_price=150.075,
        signal_id=sig.id,
    )
    db.save_position(pos)
    open_positions = db.list_positions(status=PositionStatus.OPEN, mode=TradingMode.PAPER)
    assert len(open_positions) == 1
    assert open_positions[0].id == pos.id

    # Journal & Daily Stats
    jid = db.log_journal(
        mode=TradingMode.PAPER,
        symbol="SOL/USDT",
        strategy_name="mtf_trend_pullback",
        action="BUY",
        price=150.075,
        quantity=2.0,
        notional_usdt=300.15,
        fee_usdt=0.30015,
        reason="Signal approved",
        position_id=pos.id,
    )
    assert jid > 0
    assert len(db.list_journal()) == 1

    daily = db.get_or_create_daily_stats(1000.0, date_utc="2026-12-27")
    daily.current_equity = 965.0
    daily.daily_loss_locked = True
    db.save_daily_stats(daily)
    reloaded = db.get_or_create_daily_stats(1000.0, date_utc="2026-12-27")
    assert reloaded.daily_loss_locked is True
    assert reloaded.current_equity == 965.0

    # Backtest runs
    run_id = db.save_backtest_run(
        symbol="BTC/USDT",
        strategy_name="mtf_trend_pullback",
        timeframe="15m",
        start_time="2026-01-01T00:00:00+00:00",
        end_time="2026-02-01T00:00:00+00:00",
        params={"rr_target": 2.4},
        metrics={"net_profit_usdt": 120.5},
        live_ready=True,
    )
    assert run_id > 0
    runs = db.list_backtest_runs()
    assert len(runs) == 1
    assert runs[0]["live_ready"] is True
