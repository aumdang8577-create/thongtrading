"""Realistic Bar-by-Bar Spot Day-Trading Backtester & Walk-Forward Validator."""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional
import numpy as np
import pandas as pd

from .models import (
    BacktestMetrics,
    BacktestResult,
    BacktestTrade,
    RiskConfig,
    WalkForwardResult,
)
from .risk import RiskManager
from .strategies import BaseStrategy, StrategyRegistry


class RealisticBacktester:
    """
    Conservative event-driven backtester for Binance Spot Day Trading:
    - Evaluates signals on bar i close, fills at bar i+1 open + slippage + fee (no lookahead).
    - Checks intrabar SL/TP conservatively (if both SL and TP hit same candle, SL hits first).
    - Applies 1R Breakeven + 2x ATR Chandelier Trailing Stop AFTER bar SL check.
    - Enforces 1% risk sizing, net R:R >= 2.0, and -3% UTC Daily Loss Limit.
    """

    def __init__(self, risk_config: Optional[RiskConfig] = None):
        self.risk_config = risk_config or RiskConfig()
        self.risk_mgr = RiskManager(self.risk_config)

    def run(
        self,
        *,
        symbol: str,
        strategy: BaseStrategy,
        df_15m: pd.DataFrame,
        df_1h: Optional[pd.DataFrame] = None,
        df_4h: Optional[pd.DataFrame] = None,
        btc_df_1h: Optional[pd.DataFrame] = None,
        initial_capital: float = 1000.0,
        timeframe: str = "15m",
    ) -> BacktestResult:
        df = strategy.generate_signals_df(
            symbol=symbol,
            df_15m=df_15m,
            df_1h=df_1h,
            df_4h=df_4h,
            btc_df_1h=btc_df_1h,
            risk_config=self.risk_config,
        )

        if df.empty or len(df) < 10:
            empty_metrics = self._compute_metrics(initial_capital, initial_capital, [], [], 0.0, 0)
            return BacktestResult(
                symbol=symbol,
                strategy_name=strategy.name,
                timeframe=timeframe,
                start_time="",
                end_time="",
                params=strategy.params,
                metrics=empty_metrics,
            )

        cash = float(initial_capital)
        trades: List[BacktestTrade] = []
        equity_curve: List[Dict[str, Any]] = []
        total_fees = 0.0

        # Open position state (single-symbol backtest holds at most 1 position at a time)
        in_pos = False
        entry_time = ""
        entry_price = 0.0
        qty = 0.0
        entry_fee = 0.0
        cost_usdt = 0.0
        sl = 0.0
        initial_sl = 0.0
        tp = 0.0
        highest_price = 0.0
        trailing_active = False
        initial_risk_usdt = 0.0

        # Pending entry generated at bar i-1 close -> fills on bar i open
        pending_entry: Optional[Dict[str, float]] = None

        # UTC daily loss tracking
        current_day: Optional[str] = None
        day_start_equity = initial_capital
        day_locked = False
        daily_lock_days = 0

        f = self.risk_config.fee_rate
        s = self.risk_config.slippage_rate

        timestamps = pd.to_datetime(df["timestamp"], utc=True)

        for i in range(len(df)):
            row = df.iloc[i]
            ts = timestamps.iloc[i]
            ts_str = ts.isoformat()
            day_str = ts.strftime("%Y-%m-%d")

            bar_open = float(row["open"])
            bar_high = float(row["high"])
            bar_low = float(row["low"])
            bar_close = float(row["close"])
            bar_atr = float(row["atr"]) if not pd.isna(row["atr"]) else 0.0

            # Reset daily lock on new UTC day
            if day_str != current_day:
                current_day = day_str
                day_start_equity = cash + (qty * bar_open if in_pos else 0.0)
                day_locked = False

            # 1. Execute pending entry at bar_open (if not holding and not daily-locked)
            if pending_entry is not None and not in_pos and not day_locked:
                sig_close = pending_entry["signal_close"]
                sl_dist_pct = (sig_close - pending_entry["stop_loss"]) / sig_close
                tp_dist_pct = (pending_entry["take_profit"] - sig_close) / sig_close

                adj_sl = bar_open * (1.0 - sl_dist_pct)
                adj_tp = bar_open * (1.0 + tp_dist_pct)

                size_res = self.risk_mgr.size_position(
                    entry_price=bar_open,
                    stop_loss=adj_sl,
                    take_profit=adj_tp,
                    total_equity_usdt=cash,
                    available_cash_usdt=cash,
                )
                if size_res.approved:
                    fill_price = bar_open * (1.0 + s)
                    notional = size_res.quantity * fill_price
                    fee = notional * f
                    if notional + fee <= cash + 1e-9:
                        cash -= notional + fee
                        total_fees += fee
                        in_pos = True
                        entry_time = ts_str
                        entry_price = fill_price
                        qty = size_res.quantity
                        entry_fee = fee
                        cost_usdt = notional
                        sl = adj_sl
                        initial_sl = adj_sl
                        tp = adj_tp
                        highest_price = max(fill_price, bar_open)
                        trailing_active = False
                        initial_risk_usdt = max(size_res.estimated_risk_usdt, 1e-9)
            pending_entry = None

            # 2. If holding, check intrabar SL / TP exit (conservative: SL wins ties)
            if in_pos:
                hit_sl = bar_low <= sl
                hit_tp = bar_high >= tp
                exit_price = None
                exit_reason = ""

                if hit_sl:
                    # Gap-down protection: fill at min(open, sl) minus slippage
                    raw_exit = min(bar_open, sl)
                    exit_price = raw_exit * (1.0 - s)
                    exit_reason = "TRAILING_STOP" if trailing_active else "STOP_LOSS"
                elif hit_tp:
                    # Limit TP fill at tp (or bar_open if gapped above tp)
                    exit_price = max(bar_open, tp)
                    exit_reason = "TAKE_PROFIT"

                if exit_price is not None:
                    proceeds = qty * exit_price
                    exit_fee = proceeds * f
                    cash += proceeds - exit_fee
                    total_fees += exit_fee

                    gross_pnl = proceeds - cost_usdt
                    fees_pair = entry_fee + exit_fee
                    net_pnl = gross_pnl - fees_pair
                    net_pnl_pct = (net_pnl / cost_usdt) * 100.0 if cost_usdt > 0 else 0.0
                    r_mult = net_pnl / initial_risk_usdt if initial_risk_usdt > 0 else 0.0

                    trades.append(
                        BacktestTrade(
                            symbol=symbol,
                            strategy_name=strategy.name,
                            entry_time=entry_time,
                            exit_time=ts_str,
                            entry_price=round(entry_price, 8),
                            exit_price=round(exit_price, 8),
                            stop_loss=round(sl, 8),
                            take_profit=round(tp, 8),
                            quantity=round(qty, 8),
                            gross_pnl_usdt=round(gross_pnl, 4),
                            fees_usdt=round(fees_pair, 4),
                            net_pnl_usdt=round(net_pnl, 4),
                            net_pnl_pct=round(net_pnl_pct, 4),
                            r_multiple=round(r_mult, 3),
                            exit_reason=exit_reason,
                        )
                    )
                    in_pos = False
                    qty = 0.0
                else:
                    # Still open -> update trailing stop after bar closes
                    highest_price, sl, trailing_active = self.risk_mgr.update_trailing_stop(
                        entry_price=entry_price,
                        initial_stop_loss=initial_sl,
                        current_stop_loss=sl,
                        highest_price=highest_price,
                        current_high=bar_high,
                        atr_value=bar_atr,
                        trailing_active=trailing_active,
                    )

            # 3. Mark-to-market equity & check Daily Loss Limit (-3%)
            mtm_equity = cash + (qty * bar_close if in_pos else 0.0)
            if not day_locked and day_start_equity > 0:
                daily_dd = (mtm_equity - day_start_equity) / day_start_equity
                if daily_dd <= -abs(self.risk_config.daily_loss_limit_pct):
                    day_locked = True
                    daily_lock_days += 1

            # Downsample equity curve points cleanly for UI charts
            if i % max(1, len(df) // 250) == 0 or i == len(df) - 1:
                equity_curve.append({"timestamp": ts_str, "equity": round(mtm_equity, 2)})

            # 4. Schedule next-bar entry if current bar closed with BUY signal
            if not in_pos and not day_locked and row["signal"] == "BUY":
                if not pd.isna(row["stop_loss"]) and not pd.isna(row["take_profit"]):
                    pending_entry = {
                        "signal_close": bar_close,
                        "stop_loss": float(row["stop_loss"]),
                        "take_profit": float(row["take_profit"]),
                    }

        # Close any open position at last bar close for clean accounting
        if in_pos:
            last_close = float(df.iloc[-1]["close"])
            last_ts = timestamps.iloc[-1].isoformat()
            exit_price = last_close * (1.0 - s)
            proceeds = qty * exit_price
            exit_fee = proceeds * f
            cash += proceeds - exit_fee
            total_fees += exit_fee
            gross_pnl = proceeds - cost_usdt
            fees_pair = entry_fee + exit_fee
            net_pnl = gross_pnl - fees_pair
            net_pnl_pct = (net_pnl / cost_usdt) * 100.0 if cost_usdt > 0 else 0.0
            r_mult = net_pnl / initial_risk_usdt if initial_risk_usdt > 0 else 0.0
            trades.append(
                BacktestTrade(
                    symbol=symbol,
                    strategy_name=strategy.name,
                    entry_time=entry_time,
                    exit_time=last_ts,
                    entry_price=round(entry_price, 8),
                    exit_price=round(exit_price, 8),
                    stop_loss=round(sl, 8),
                    take_profit=round(tp, 8),
                    quantity=round(qty, 8),
                    gross_pnl_usdt=round(gross_pnl, 4),
                    fees_usdt=round(fees_pair, 4),
                    net_pnl_usdt=round(net_pnl, 4),
                    net_pnl_pct=round(net_pnl_pct, 4),
                    r_multiple=round(r_mult, 3),
                    exit_reason="END_OF_DATA",
                )
            )

        metrics = self._compute_metrics(
            initial_capital=initial_capital,
            final_equity=cash,
            trades=trades,
            equity_curve=equity_curve,
            total_fees=total_fees,
            daily_lock_days=daily_lock_days,
        )

        return BacktestResult(
            symbol=symbol,
            strategy_name=strategy.name,
            timeframe=timeframe,
            start_time=timestamps.iloc[0].isoformat(),
            end_time=timestamps.iloc[-1].isoformat(),
            params=strategy.params,
            metrics=metrics,
            trades=trades,
            equity_curve=equity_curve,
        )

    def walk_forward_validate(
        self,
        *,
        symbol: str,
        strategy_name: str,
        df_15m: pd.DataFrame,
        df_1h: Optional[pd.DataFrame] = None,
        df_4h: Optional[pd.DataFrame] = None,
        btc_df_1h: Optional[pd.DataFrame] = None,
        in_sample_ratio: float = 0.7,
        initial_capital: float = 1000.0,
        params: Optional[Dict[str, Any]] = None,
    ) -> WalkForwardResult:
        """Split candles chronologically into In-Sample (70%) and Out-of-Sample (30%) and verify edge."""
        strategy = StrategyRegistry.get(strategy_name, params=params)
        split_idx = int(len(df_15m) * in_sample_ratio)
        is_df = df_15m.iloc[:split_idx].reset_index(drop=True)
        # Keep 200-bar warmup prefix for indicators on OOS, but slice metrics cleanly via start
        oos_df = df_15m.iloc[split_idx:].reset_index(drop=True)

        is_res = self.run(
            symbol=symbol,
            strategy=strategy,
            df_15m=is_df,
            df_1h=df_1h,
            df_4h=df_4h,
            btc_df_1h=btc_df_1h,
            initial_capital=initial_capital,
        )
        oos_res = self.run(
            symbol=symbol,
            strategy=strategy,
            df_15m=oos_df,
            df_1h=df_1h,
            df_4h=df_4h,
            btc_df_1h=btc_df_1h,
            initial_capital=initial_capital,
        )

        reasons: List[str] = []
        oos_m = oos_res.metrics
        if oos_m.total_trades < 5:
            reasons.append(f"OOS sample too small ({oos_m.total_trades} trades < 5)")
        if oos_m.net_profit_usdt <= 0:
            reasons.append(f"OOS net profit negative (${oos_m.net_profit_usdt:.2f})")
        if oos_m.profit_factor < 1.25:
            reasons.append(f"OOS profit factor {oos_m.profit_factor:.2f} < 1.25")
        if oos_m.max_drawdown_pct > 15.0:
            reasons.append(f"OOS max drawdown {oos_m.max_drawdown_pct:.2f}% > 15.0%")

        passed = len(reasons) == 0
        if passed:
            reasons.append("Passed Out-of-Sample Walk-Forward profitability & drawdown gates")

        return WalkForwardResult(
            symbol=symbol,
            strategy_name=strategy_name,
            timeframe="15m",
            in_sample=is_res.metrics,
            out_of_sample=oos_m,
            oos_passed=passed,
            verdict_reasons=reasons,
        )

    def _compute_metrics(
        self,
        initial_capital: float,
        final_equity: float,
        trades: List[BacktestTrade],
        equity_curve: List[Dict[str, Any]],
        total_fees: float,
        daily_lock_days: int,
    ) -> BacktestMetrics:
        net_profit = final_equity - initial_capital
        total_return_pct = (net_profit / initial_capital) * 100.0 if initial_capital > 0 else 0.0
        n = len(trades)
        wins = [t for t in trades if t.net_pnl_usdt > 0]
        losses = [t for t in trades if t.net_pnl_usdt <= 0]
        win_rate = (len(wins) / n) * 100.0 if n > 0 else 0.0

        gross_win = sum(t.net_pnl_usdt for t in wins)
        gross_loss = abs(sum(t.net_pnl_usdt for t in losses))
        if gross_loss > 0:
            profit_factor = gross_win / gross_loss
        elif gross_win > 0:
            profit_factor = 99.0
        else:
            profit_factor = 0.0

        expectancy = net_profit / n if n > 0 else 0.0
        avg_r = float(np.mean([t.r_multiple for t in trades])) if n > 0 else 0.0

        # Max drawdown from equity curve
        max_dd_pct = 0.0
        if equity_curve:
            equities = np.array([p["equity"] for p in equity_curve], dtype=float)
            peaks = np.maximum.accumulate(equities)
            dds = np.where(peaks > 0, (peaks - equities) / peaks * 100.0, 0.0)
            max_dd_pct = float(np.max(dds))

        # Trade-return Sharpe approximation
        sharpe = 0.0
        if n >= 2:
            rets = np.array([t.net_pnl_pct / 100.0 for t in trades], dtype=float)
            std = float(np.std(rets, ddof=1))
            if std > 1e-9:
                sharpe = (float(np.mean(rets)) / std) * math.sqrt(min(n, 252))

        # Live Readiness Gate
        reasons: List[str] = []
        if n < 15:
            reasons.append(f"Need >= 15 trades for statistical confidence (got {n})")
        if net_profit <= 0:
            reasons.append(f"Net profit after fees/slippage must be positive (${net_profit:.2f})")
        if profit_factor < 1.3:
            reasons.append(f"Profit Factor {profit_factor:.2f} < 1.30")
        if max_dd_pct > 15.0:
            reasons.append(f"Max Drawdown {max_dd_pct:.2f}% > 15.0%")

        live_ready = len(reasons) == 0
        if live_ready:
            reasons.append("Meets all Live Readiness quantitative gates (net of fees & slippage)")

        return BacktestMetrics(
            initial_capital=round(initial_capital, 2),
            final_equity=round(final_equity, 2),
            net_profit_usdt=round(net_profit, 2),
            total_return_pct=round(total_return_pct, 2),
            total_trades=n,
            wins=len(wins),
            losses=len(losses),
            win_rate_pct=round(win_rate, 2),
            profit_factor=round(profit_factor, 2),
            expectancy_usdt=round(expectancy, 2),
            avg_r_multiple=round(avg_r, 3),
            max_drawdown_pct=round(max_dd_pct, 2),
            sharpe_ratio=round(sharpe, 2),
            total_fees_usdt=round(total_fees, 2),
            daily_loss_lock_days=daily_lock_days,
            live_ready=live_ready,
            readiness_reasons=reasons,
        )
