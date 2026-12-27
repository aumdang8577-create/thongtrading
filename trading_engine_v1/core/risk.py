"""Conservative Pro Risk Manager for Binance Spot Day Trading."""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Tuple

from .models import DailyStats, Position, RiskConfig, TradeSignal


@dataclass
class PositionSizeResult:
    approved: bool
    quantity: float
    notional_usdt: float
    estimated_risk_usdt: float
    net_rr: float
    reason: str = "OK"


class RiskManager:
    """Enforces 1% max risk/trade, net R:R >= 2.0, max positions, and -3% daily loss lock."""

    def __init__(self, config: RiskConfig | None = None):
        self.config = config or RiskConfig()

    def calculate_net_rr(self, entry_price: float, stop_loss: float, take_profit: float) -> Tuple[float, float, float]:
        """
        Return (net_rr, risk_per_unit, reward_per_unit) after Spot fees + slippage.
        """
        if entry_price <= 0 or stop_loss <= 0 or stop_loss >= entry_price or take_profit <= entry_price:
            return 0.0, 0.0, 0.0

        f = self.config.fee_rate
        s = self.config.slippage_rate

        eff_entry = entry_price * (1.0 + s)
        eff_sl = stop_loss * (1.0 - s)
        eff_tp = take_profit  # Limit TP order does not suffer negative market slippage

        risk_per_unit = (eff_entry - eff_sl) + (eff_entry + eff_sl) * f
        reward_per_unit = (eff_tp - eff_entry) - (eff_entry + eff_tp) * f
        if risk_per_unit <= 0:
            return 0.0, 0.0, 0.0
        return reward_per_unit / risk_per_unit, risk_per_unit, reward_per_unit

    def size_position(
        self,
        *,
        entry_price: float,
        stop_loss: float,
        take_profit: float,
        total_equity_usdt: float,
        available_cash_usdt: float,
    ) -> PositionSizeResult:
        """Compute Spot Long quantity respecting 1% risk, R:R >= 2.0, cash cap, and MIN_NOTIONAL."""
        net_rr, risk_per_unit, _ = self.calculate_net_rr(entry_price, stop_loss, take_profit)
        if risk_per_unit <= 0:
            return PositionSizeResult(False, 0.0, 0.0, 0.0, 0.0, "Invalid entry/SL/TP prices")

        if net_rr < self.config.min_rr_ratio:
            return PositionSizeResult(
                False,
                0.0,
                0.0,
                0.0,
                round(net_rr, 2),
                f"Net R:R {net_rr:.2f} below minimum {self.config.min_rr_ratio:.2f} after fees/slippage",
            )

        max_risk_usdt = total_equity_usdt * self.config.max_risk_per_trade_pct
        if max_risk_usdt <= 0:
            return PositionSizeResult(False, 0.0, 0.0, 0.0, round(net_rr, 2), "Insufficient equity")

        eff_entry = entry_price * (1.0 + self.config.slippage_rate)
        raw_qty = max_risk_usdt / risk_per_unit

        # Cap by max_position_pct of equity AND available cash (leaving buffer for entry fee)
        max_notional_by_equity = total_equity_usdt * self.config.max_position_pct
        max_notional_by_cash = available_cash_usdt / (1.0 + self.config.fee_rate)
        max_notional = max(0.0, min(max_notional_by_equity, max_notional_by_cash))

        qty = min(raw_qty, max_notional / eff_entry) if eff_entry > 0 else 0.0
        notional = qty * eff_entry
        actual_risk = qty * risk_per_unit

        if notional < self.config.min_notional_usdt:
            return PositionSizeResult(
                False,
                0.0,
                round(notional, 2),
                round(actual_risk, 2),
                round(net_rr, 2),
                f"Order notional ${notional:.2f} below Binance MIN_NOTIONAL ${self.config.min_notional_usdt:.2f}",
            )

        return PositionSizeResult(
            approved=True,
            quantity=qty,
            notional_usdt=notional,
            estimated_risk_usdt=actual_risk,
            net_rr=round(net_rr, 2),
            reason="OK",
        )

    def check_daily_loss_lock(self, daily_stats: DailyStats) -> bool:
        """Return True if daily loss limit (-3% default) has been breached or already locked."""
        if daily_stats.daily_loss_locked:
            return True
        if daily_stats.starting_equity <= 0:
            return False
        return daily_stats.daily_pnl_pct <= -abs(self.config.daily_loss_limit_pct)

    def validate_new_entry(
        self,
        *,
        signal: TradeSignal,
        open_positions: List[Position],
        daily_stats: DailyStats,
        total_equity_usdt: float,
        available_cash_usdt: float,
    ) -> PositionSizeResult:
        """Run all pre-trade risk guardrails before approving or executing a new Spot Long."""
        if self.check_daily_loss_lock(daily_stats):
            return PositionSizeResult(
                False,
                0.0,
                0.0,
                0.0,
                signal.risk_reward_ratio,
                f"Daily loss limit breached ({daily_stats.daily_pnl_pct*100:.2f}% <= -{self.config.daily_loss_limit_pct*100:.1f}%)",
            )

        if len(open_positions) >= self.config.max_concurrent_positions:
            return PositionSizeResult(
                False,
                0.0,
                0.0,
                0.0,
                signal.risk_reward_ratio,
                f"Max concurrent positions reached ({len(open_positions)}/{self.config.max_concurrent_positions})",
            )

        if any(p.symbol.upper() == signal.symbol.upper() for p in open_positions):
            return PositionSizeResult(
                False,
                0.0,
                0.0,
                0.0,
                signal.risk_reward_ratio,
                f"Already holding open position in {signal.symbol}",
            )

        is_btc = signal.symbol.upper().startswith("BTC/")
        if self.config.require_btc_regime and not is_btc and not signal.btc_regime_ok:
            return PositionSizeResult(
                False,
                0.0,
                0.0,
                0.0,
                signal.risk_reward_ratio,
                "Blocked by BTC Regime Filter (BTC bearish/dumping)",
            )

        return self.size_position(
            entry_price=signal.entry_price,
            stop_loss=signal.stop_loss,
            take_profit=signal.take_profit,
            total_equity_usdt=total_equity_usdt,
            available_cash_usdt=available_cash_usdt,
        )

    def update_trailing_stop(
        self,
        *,
        entry_price: float,
        initial_stop_loss: float,
        current_stop_loss: float,
        highest_price: float,
        current_high: float,
        atr_value: float,
        trailing_active: bool,
    ) -> Tuple[float, float, bool]:
        """
        Compute updated (highest_price, stop_loss, trailing_active).
        Activates breakeven+fees floor & 2x ATR Chandelier trail once price reaches +1R.
        Stop loss NEVER moves downward.
        """
        new_high = max(highest_price, current_high)
        r_dist = max(0.0, entry_price - initial_stop_loss)
        if r_dist <= 0:
            return new_high, current_stop_loss, trailing_active

        activated = trailing_active or (
            new_high >= entry_price + self.config.trailing_activation_r * r_dist
        )
        if not activated:
            return new_high, current_stop_loss, False

        # Breakeven floor that covers round-trip Spot fees + exit slippage
        be_floor = entry_price * (1.0 + 2.0 * self.config.fee_rate + self.config.slippage_rate)
        atr_trail = new_high - (atr_value * self.config.trailing_atr_mult) if atr_value > 0 else be_floor
        new_sl = max(current_stop_loss, be_floor, atr_trail)
        return new_high, new_sl, True
