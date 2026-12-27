"""Unit tests for Conservative Pro RiskManager guardrails."""

import pytest

from core.models import DailyStats, Position, RiskConfig, Side, TradeSignal, TradingMode
from core.risk import RiskManager


def _make_signal(symbol="SOL/USDT", entry=100.0, sl=98.0, tp=106.0, btc_ok=True) -> TradeSignal:
    return TradeSignal(
        symbol=symbol,
        strategy_name="mtf_trend_pullback",
        timeframe="15m",
        side=Side.BUY,
        entry_price=entry,
        stop_loss=sl,
        take_profit=tp,
        atr=1.2,
        risk_reward_ratio=2.5,
        btc_regime_ok=btc_ok,
    )


def test_net_rr_rejects_fee_eaten_scalps():
    rm = RiskManager(RiskConfig(min_rr_ratio=2.0, fee_rate=0.001, slippage_rate=0.0005))
    # Tight 0.3% SL and 0.6% TP looks like 2.0 gross, but after 0.2% round-trip fee + slippage net R:R collapses!
    res = rm.size_position(
        entry_price=100.0,
        stop_loss=99.7,
        take_profit=100.6,
        total_equity_usdt=1000.0,
        available_cash_usdt=1000.0,
    )
    assert res.approved is False
    assert "Net R:R" in res.reason


def test_1_percent_risk_sizing_and_equity_cap():
    rm = RiskManager(
        RiskConfig(
            max_risk_per_trade_pct=0.01,
            max_position_pct=0.35,
            min_rr_ratio=2.0,
            fee_rate=0.001,
            slippage_rate=0.0005,
        )
    )
    # 2% stop distance on $1000 equity -> 1% risk = $10 -> notional ~ $435, capped at 35% ($350)
    res = rm.size_position(
        entry_price=100.0,
        stop_loss=98.0,
        take_profit=106.0,
        total_equity_usdt=1000.0,
        available_cash_usdt=1000.0,
    )
    assert res.approved is True
    assert res.notional_usdt <= 350.01
    assert res.estimated_risk_usdt <= 10.01
    assert res.net_rr >= 2.0


def test_guardrails_block_daily_loss_max_positions_duplicate_and_btc_regime():
    rm = RiskManager(RiskConfig(max_concurrent_positions=2, daily_loss_limit_pct=0.03))
    sig = _make_signal(symbol="ETH/USDT", btc_ok=True)
    ok_daily = DailyStats(date_utc="2026-12-27", starting_equity=1000.0, current_equity=990.0)

    # 1. Daily loss limit (-3.1%) blocks new entries
    bad_daily = DailyStats(date_utc="2026-12-27", starting_equity=1000.0, current_equity=969.0)
    res = rm.validate_new_entry(
        signal=sig, open_positions=[], daily_stats=bad_daily, total_equity_usdt=969.0, available_cash_usdt=969.0
    )
    assert res.approved is False
    assert "Daily loss limit" in res.reason

    # 2. Max concurrent positions (2/2) blocks
    dummy_pos = [
        Position(
            symbol=s,
            strategy_name="mtf_trend_pullback",
            mode=TradingMode.PAPER,
            entry_price=100.0,
            quantity=1.0,
            cost_usdt=100.0,
            entry_fee_usdt=0.1,
            stop_loss=98.0,
            take_profit=106.0,
            initial_stop_loss=98.0,
            atr_at_entry=1.0,
            highest_price=100.0,
        )
        for s in ("BTC/USDT", "SOL/USDT")
    ]
    res = rm.validate_new_entry(
        signal=sig, open_positions=dummy_pos, daily_stats=ok_daily, total_equity_usdt=1000.0, available_cash_usdt=800.0
    )
    assert res.approved is False
    assert "Max concurrent positions" in res.reason

    # 3. Duplicate symbol blocks
    res = rm.validate_new_entry(
        signal=_make_signal(symbol="BTC/USDT"),
        open_positions=[dummy_pos[0]],
        daily_stats=ok_daily,
        total_equity_usdt=1000.0,
        available_cash_usdt=900.0,
    )
    assert res.approved is False
    assert "Already holding" in res.reason

    # 4. BTC regime bearish blocks altcoin, but allows BTC itself
    alt_sig = _make_signal(symbol="SOL/USDT", btc_ok=False)
    res_alt = rm.validate_new_entry(
        signal=alt_sig, open_positions=[], daily_stats=ok_daily, total_equity_usdt=1000.0, available_cash_usdt=1000.0
    )
    assert res_alt.approved is False
    assert "BTC Regime" in res_alt.reason

    btc_sig = _make_signal(symbol="BTC/USDT", btc_ok=False)
    res_btc = rm.validate_new_entry(
        signal=btc_sig, open_positions=[], daily_stats=ok_daily, total_equity_usdt=1000.0, available_cash_usdt=1000.0
    )
    assert res_btc.approved is True


def test_trailing_stop_activates_at_1r_and_never_decreases():
    rm = RiskManager(RiskConfig(trailing_activation_r=1.0, trailing_atr_mult=2.0, fee_rate=0.001, slippage_rate=0.0005))
    # Entry=100, Initial SL=98 (1R=2). Before hitting 102, trailing does not activate.
    hi, sl, active = rm.update_trailing_stop(
        entry_price=100.0,
        initial_stop_loss=98.0,
        current_stop_loss=98.0,
        highest_price=100.0,
        current_high=101.5,
        atr_value=1.0,
        trailing_active=False,
    )
    assert active is False
    assert sl == 98.0

    # Hit 102.5 (> +1R) -> activates and moves SL to at least breakeven+fees (~100.25) or ATR trail (100.5)
    hi, sl, active = rm.update_trailing_stop(
        entry_price=100.0,
        initial_stop_loss=98.0,
        current_stop_loss=98.0,
        highest_price=hi,
        current_high=102.5,
        atr_value=1.0,
        trailing_active=active,
    )
    assert active is True
    assert sl == pytest.approx(100.5)

    # Pullback bar with higher ATR must NEVER lower stop loss
    hi2, sl2, active2 = rm.update_trailing_stop(
        entry_price=100.0,
        initial_stop_loss=98.0,
        current_stop_loss=sl,
        highest_price=hi,
        current_high=101.0,
        atr_value=3.0,
        trailing_active=active,
    )
    assert active2 is True
    assert sl2 == sl
