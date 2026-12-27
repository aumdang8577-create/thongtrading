"""Unit tests for leak-free MTF alignment, strategies, and RealisticBacktester."""

import numpy as np
import pandas as pd
import pytest

from core.backtester import RealisticBacktester
from core.indicators import align_closed_htf, intraday_vwap, resample_ohlcv
from core.models import RiskConfig
from core.strategies import (
    BaseStrategy,
    MarketRegimeFilter,
    StrategyRegistry,
)


def make_synthetic_15m(n: int = 800, start: str = "2026-01-01", seed: int = 42, drift: float = 0.0004) -> pd.DataFrame:
    """Create deterministic trending + oscillating 15m OHLCV data for testing."""
    rng = np.random.default_rng(seed)
    ts = pd.date_range(start=start, periods=n, freq="15min", tz="UTC")
    # Smooth upward drift + cyclical pullbacks so MTF trend & pullbacks occur naturally
    wave = np.sin(np.linspace(0, 18 * np.pi, n)) * 0.008
    noise = rng.normal(0.0, 0.003, size=n)
    log_ret = drift + np.diff(np.concatenate([[0.0], wave])) + noise
    close = 100.0 * np.exp(np.cumsum(log_ret))
    open_ = np.concatenate([[100.0], close[:-1]])
    spread = np.abs(rng.normal(0.004, 0.002, size=n))
    high = np.maximum(open_, close) * (1.0 + spread)
    low = np.minimum(open_, close) * (1.0 - spread)
    volume = rng.uniform(800.0, 2200.0, size=n)
    return pd.DataFrame(
        {
            "timestamp": ts,
            "open": open_,
            "high": high,
            "low": low,
            "close": close,
            "volume": volume,
        }
    )


def test_align_closed_htf_has_zero_lookahead_bias():
    """A 1h bar opening at 10:00 closes at 11:00; 15m bars at 10:00-10:45 must NOT see it."""
    ts_15m = pd.date_range("2026-01-01 09:00", periods=12, freq="15min", tz="UTC")
    df_15m = pd.DataFrame({"timestamp": ts_15m})

    ts_1h = pd.date_range("2026-01-01 08:00", periods=4, freq="1h", tz="UTC")
    df_1h = pd.DataFrame({"timestamp": ts_1h, "close": [100.0, 200.0, 300.0, 400.0]})

    aligned = align_closed_htf(df_15m, df_1h, htf_minutes=60, prefix="h1", columns=("close",))
    # 09:00-09:45 sees 08:00 bar (closed at 09:00) -> 100.0
    assert list(aligned["h1_close"].iloc[0:4]) == [100.0, 100.0, 100.0, 100.0]
    # 10:00-10:45 sees 09:00 bar (closed at 10:00) -> 200.0 (MUST NOT see 10:00 bar = 300.0!)
    assert list(aligned["h1_close"].iloc[4:8]) == [200.0, 200.0, 200.0, 200.0]
    # 11:00-11:45 now sees 10:00 bar (closed at 11:00) -> 300.0
    assert list(aligned["h1_close"].iloc[8:12]) == [300.0, 300.0, 300.0, 300.0]


def test_intraday_vwap_resets_at_utc_midnight():
    ts = pd.date_range("2026-01-01 23:30", periods=4, freq="15min", tz="UTC")
    df = pd.DataFrame(
        {
            "timestamp": ts,
            "open": [100.0, 100.0, 200.0, 200.0],
            "high": [100.0, 100.0, 200.0, 200.0],
            "low": [100.0, 100.0, 200.0, 200.0],
            "close": [100.0, 100.0, 200.0, 200.0],
            "volume": [10.0, 10.0, 10.0, 10.0],
        }
    )
    vwap = intraday_vwap(df)
    assert vwap.iloc[0] == pytest.approx(100.0)
    assert vwap.iloc[1] == pytest.approx(100.0)
    # At 00:00 UTC next day, VWAP resets cleanly to 200.0
    assert vwap.iloc[2] == pytest.approx(200.0)


def test_btc_regime_filter_blocks_during_sharp_dump():
    ts_1h = pd.date_range("2026-01-01", periods=100, freq="1h", tz="UTC")
    close = np.full(100, 100000.0)
    close[-5:] = [99500, 98000, 96500, 95000, 94000]  # -6% sharp drop
    btc_1h = pd.DataFrame(
        {
            "timestamp": ts_1h,
            "open": close,
            "high": close * 1.002,
            "low": close * 0.998,
            "close": close,
            "volume": np.full(100, 500.0),
        }
    )
    assert MarketRegimeFilter().is_bullish_now(btc_1h) is False


def test_all_registered_strategies_run_cleanly():
    df_15m = make_synthetic_15m(n=900, drift=0.0005)
    df_1h = resample_ohlcv(df_15m, "1h")
    df_4h = resample_ohlcv(df_15m, "4h")

    strategies = StrategyRegistry.list_strategies()
    assert len(strategies) == 3

    for meta in strategies:
        strat = StrategyRegistry.get(meta["name"])
        out = strat.generate_signals_df("BTC/USDT", df_15m, df_1h, df_4h)
        assert {"signal", "stop_loss", "take_profit", "atr", "btc_regime_ok"}.issubset(out.columns)
        assert set(out["signal"].unique()).issubset({"BUY", "HOLD"})


class _StubSingleSignalStrategy(BaseStrategy):
    """Deterministic strategy firing 1 BUY signal at bar index 5 for exact backtester verification."""

    name = "stub_single"

    def generate_signals_df(self, symbol, df_15m, df_1h=None, df_4h=None, btc_df_1h=None, risk_config=None):
        df = df_15m.copy()
        df["signal"] = "HOLD"
        df["stop_loss"] = np.nan
        df["take_profit"] = np.nan
        df["atr"] = 1.0
        df["btc_regime_ok"] = True
        df["confidence"] = 0.8
        df["reason"] = ""
        df.loc[5, "signal"] = "BUY"
        df.loc[5, "stop_loss"] = 98.0
        df.loc[5, "take_profit"] = 106.0
        return df


def test_backtester_conservative_sl_wins_tie_and_deducts_fees():
    """If a single candle hits BOTH SL and TP, backtester MUST conservatively fill SL first."""
    ts = pd.date_range("2026-01-01", periods=12, freq="15min", tz="UTC")
    df = pd.DataFrame(
        {
            "timestamp": ts,
            "open": [100.0] * 12,
            "high": [100.5] * 12,
            "low": [99.5] * 12,
            "close": [100.0] * 12,
            "volume": [1000.0] * 12,
        }
    )
    # Bar 5 emits BUY -> Bar 6 opens at 100.0 (fills entry) -> Bar 7 hits BOTH 97 (<=98 SL) and 108 (>=106 TP)
    df.loc[7, "low"] = 97.0
    df.loc[7, "high"] = 108.0

    bt = RealisticBacktester(RiskConfig(fee_rate=0.001, slippage_rate=0.0005))
    res = bt.run(symbol="BTC/USDT", strategy=_StubSingleSignalStrategy(), df_15m=df, initial_capital=1000.0)

    assert res.metrics.total_trades == 1
    trade = res.trades[0]
    assert trade.exit_reason == "STOP_LOSS"
    assert trade.fees_usdt > 0
    assert trade.net_pnl_usdt < 0
    assert res.metrics.final_equity < 1000.0


def test_walk_forward_validation_executes_cleanly():
    df_15m = make_synthetic_15m(n=1200, drift=0.0005)
    bt = RealisticBacktester(RiskConfig())
    wf = bt.walk_forward_validate(
        symbol="BTC/USDT",
        strategy_name="volatility_breakout",
        df_15m=df_15m,
        initial_capital=1000.0,
    )
    assert wf.symbol == "BTC/USDT"
    assert wf.strategy_name == "volatility_breakout"
    assert isinstance(wf.oos_passed, bool)
    assert len(wf.verdict_reasons) >= 1
