"""Hybrid Multi-Coin Crypto Spot Day-Trading Orchestrator (Semi-Auto & Full-Auto)."""

from __future__ import annotations

from datetime import datetime, timezone
import logging
from typing import Any, Callable, Dict, List, Optional
import pandas as pd

from .brokers import (
    BaseBroker,
    BinanceSpotBroker,
    OrderFill,
    PaperSpotBroker,
)
from .database import TradingDatabase
from .indicators import atr
from .market_data import BinanceMarketData
from .models import (
    ExecutionMode,
    Position,
    PositionStatus,
    RiskConfig,
    SignalStatus,
    TradeSignal,
    TradingMode,
    utc_now_iso,
)
from .risk import RiskManager
from .strategies import MarketRegimeFilter, StrategyRegistry

EventCallback = Callable[[str, Dict[str, Any]], None]


class DayTradingEngine:
    """
    Coordinates multi-coin scanning, risk validation, Hybrid execution
    (Semi-Auto approval queue + Full-Auto per-strategy toggle), Exchange OCO
    Hard SL/TP protection, 1R+ATR Trailing Stop, Daily Loss Lock, and Kill Switch.
    """

    def __init__(
        self,
        db: Optional[TradingDatabase] = None,
        market_data: Optional[BinanceMarketData] = None,
        broker: Optional[BaseBroker] = None,
        on_event: Optional[EventCallback] = None,
    ):
        self.logger = logging.getLogger("daytrade.engine")
        self.db = db or TradingDatabase()
        self.risk_config: RiskConfig = self.db.get_risk_config()
        self.risk_mgr = RiskManager(self.risk_config)
        self.market_data = market_data or BinanceMarketData()
        self.on_event = on_event

        if broker is not None:
            self.broker = broker
            self.trading_mode = broker.mode
        else:
            saved_mode = TradingMode(self.db.get_setting("trading_mode", TradingMode.PAPER.value))
            self.trading_mode = saved_mode
            self.broker = self._build_broker(saved_mode, live_confirmed=False)

        self._last_prices: Dict[str, float] = {}
        self._btc_regime_ok: bool = True
        self._last_scan_at: Optional[str] = None

    def _emit(self, event_type: str, payload: Dict[str, Any]) -> None:
        if self.on_event:
            try:
                self.on_event(event_type, payload)
            except Exception as exc:
                self.logger.error("Event callback error (%s): %s", event_type, exc)

    def _build_broker(self, mode: TradingMode, live_confirmed: bool = False) -> BaseBroker:
        if mode == TradingMode.PAPER:
            return PaperSpotBroker(self.db, self.risk_config)
        return BinanceSpotBroker(
            mode=mode,
            live_confirmed=live_confirmed,
            risk_config=self.risk_config,
        )

    # ---------------- Configuration & Mode Controls ----------------

    def reload_risk_config(self, new_config: Optional[RiskConfig] = None) -> RiskConfig:
        if new_config is not None:
            self.db.set_risk_config(new_config)
        self.risk_config = self.db.get_risk_config()
        self.risk_mgr = RiskManager(self.risk_config)
        if hasattr(self.broker, "risk_config"):
            self.broker.risk_config = self.risk_config
        return self.risk_config

    def switch_mode(
        self,
        *,
        trading_mode: Optional[TradingMode] = None,
        execution_mode: Optional[ExecutionMode] = None,
        live_confirmed: bool = False,
    ) -> Dict[str, Any]:
        if trading_mode is not None and trading_mode != self.trading_mode:
            new_broker = self._build_broker(trading_mode, live_confirmed=live_confirmed)
            self.broker = new_broker
            self.trading_mode = trading_mode
            self.db.set_setting("trading_mode", trading_mode.value)

        if execution_mode is not None:
            self.db.set_setting("execution_mode", execution_mode.value)

        return {
            "trading_mode": self.trading_mode.value,
            "execution_mode": self.db.get_setting("execution_mode", ExecutionMode.SEMI_AUTO.value),
        }

    def set_paused(self, paused: bool) -> bool:
        self.db.set_setting("paused", bool(paused))
        self._emit("engine_pause_changed", {"paused": bool(paused)})
        return bool(paused)

    def is_paused(self) -> bool:
        return bool(self.db.get_setting("paused", False))

    # ---------------- Position Closing & Accounting ----------------

    def _finalize_position_close(
        self,
        pos: Position,
        fill: OrderFill,
        exit_reason: str,
    ) -> Position:
        gross_pnl = fill.notional_usdt - pos.cost_usdt
        total_fees = pos.entry_fee_usdt + fill.fee_usdt
        net_pnl = gross_pnl - total_fees
        net_pnl_pct = (net_pnl / pos.cost_usdt) * 100.0 if pos.cost_usdt > 0 else 0.0

        pos.status = PositionStatus.CLOSED
        pos.closed_at = utc_now_iso()
        pos.exit_price = round(fill.avg_price, 8)
        pos.exit_fee_usdt = round(fill.fee_usdt, 6)
        pos.exit_reason = exit_reason
        pos.realized_pnl_usdt = round(net_pnl, 4)
        pos.realized_pnl_pct = round(net_pnl_pct, 4)
        self.db.save_position(pos)

        self.db.log_journal(
            mode=pos.mode,
            symbol=pos.symbol,
            strategy_name=pos.strategy_name,
            action="SELL",
            price=fill.avg_price,
            quantity=fill.filled_qty,
            notional_usdt=fill.notional_usdt,
            fee_usdt=fill.fee_usdt,
            pnl_usdt=pos.realized_pnl_usdt,
            pnl_pct=pos.realized_pnl_pct,
            reason=exit_reason,
            position_id=pos.id,
            order_id=fill.order_id,
        )

        # Update Daily Stats & check -3% Daily Loss Lock
        bal = self.broker.get_balance(self._last_prices)
        daily = self.db.get_or_create_daily_stats(bal.total_equity_usdt)
        daily.current_equity = bal.total_equity_usdt
        daily.realized_pnl_usdt = round(daily.realized_pnl_usdt + net_pnl, 4)
        daily.trades_count += 1
        if net_pnl > 0:
            daily.wins += 1
        else:
            daily.losses += 1
        if self.risk_mgr.check_daily_loss_lock(daily):
            if not daily.daily_loss_locked:
                daily.daily_loss_locked = True
                self._emit("daily_loss_locked", daily.to_dict())
        self.db.save_daily_stats(daily)

        self._emit("position_closed", pos.to_dict())
        return pos

    # ---------------- Human-in-the-Loop & Execution Actions ----------------

    def approve_signal(self, signal_id: str, auto: bool = False) -> Position:
        """Validate guardrails, execute Spot BUY, attach Hard OCO SL/TP, and persist position."""
        signal = self.db.get_signal(signal_id)
        if signal is None:
            raise ValueError(f"Signal '{signal_id}' not found.")
        if signal.status != SignalStatus.PENDING:
            raise ValueError(f"Signal '{signal_id}' is not PENDING (status={signal.status.value}).")

        # Check expiry
        if signal.expires_at:
            exp_dt = datetime.fromisoformat(signal.expires_at)
            if datetime.now(timezone.utc) > exp_dt:
                self.db.update_signal_status(signal.id, SignalStatus.EXPIRED)
                raise ValueError(f"Signal '{signal_id}' has expired.")

        ref_price = self._last_prices.get(signal.symbol) or signal.entry_price
        bal = self.broker.get_balance(self._last_prices)
        open_positions = self.db.list_positions(status=PositionStatus.OPEN, mode=self.trading_mode)
        daily = self.db.get_or_create_daily_stats(bal.total_equity_usdt)
        daily.current_equity = bal.total_equity_usdt

        # Re-validate ALL Conservative Pro guardrails at execution time
        size_res = self.risk_mgr.validate_new_entry(
            signal=signal,
            open_positions=open_positions,
            daily_stats=daily,
            total_equity_usdt=bal.total_equity_usdt,
            available_cash_usdt=bal.free_usdt,
        )
        if not size_res.approved:
            self.db.update_signal_status(signal.id, SignalStatus.REJECTED)
            raise ValueError(f"Risk guardrail blocked execution: {size_res.reason}")

        self.db.update_signal_status(signal.id, SignalStatus.APPROVED)

        # 1. Execute Spot Market BUY
        buy_fill = self.broker.place_market_buy(
            symbol=signal.symbol,
            quantity=size_res.quantity,
            reference_price=ref_price,
        )

        # 2. Immediately attach Exchange-side (or Paper) OCO Hard Stop-Loss + Take-Profit
        try:
            oco = self.broker.place_oco_protection(
                symbol=signal.symbol,
                quantity=buy_fill.filled_qty,
                stop_loss=signal.stop_loss,
                take_profit=signal.take_profit,
            )
        except Exception as exc:
            # Emergency safety flatten: NEVER leave a Spot position naked without Hard SL
            self.logger.critical(
                "OCO protection failed after BUY %s (%s). Executing emergency flatten!",
                signal.symbol,
                exc,
            )
            self.broker.place_market_sell(
                symbol=signal.symbol,
                quantity=buy_fill.filled_qty,
                reference_price=buy_fill.avg_price,
            )
            self.db.update_signal_status(signal.id, SignalStatus.REJECTED)
            raise RuntimeError(f"OCO protection failed; position flattened safely: {exc}") from exc

        pos = Position(
            signal_id=signal.id,
            symbol=signal.symbol,
            strategy_name=signal.strategy_name,
            mode=self.trading_mode,
            entry_price=round(buy_fill.avg_price, 8),
            quantity=round(buy_fill.filled_qty, 8),
            cost_usdt=round(buy_fill.notional_usdt, 4),
            entry_fee_usdt=round(buy_fill.fee_usdt, 6),
            stop_loss=round(oco.stop_loss, 8),
            take_profit=round(oco.take_profit, 8),
            initial_stop_loss=round(oco.stop_loss, 8),
            atr_at_entry=signal.atr,
            highest_price=round(buy_fill.avg_price, 8),
            exchange_order_id=buy_fill.order_id,
            oco_order_id=oco.oco_order_id,
            status=PositionStatus.OPEN,
        )
        self.db.save_position(pos)
        self.db.update_signal_status(signal.id, SignalStatus.EXECUTED)

        self.db.log_journal(
            mode=self.trading_mode,
            symbol=pos.symbol,
            strategy_name=pos.strategy_name,
            action="BUY",
            price=buy_fill.avg_price,
            quantity=buy_fill.filled_qty,
            notional_usdt=buy_fill.notional_usdt,
            fee_usdt=buy_fill.fee_usdt,
            reason="FULL_AUTO_ENTRY" if auto else "SEMI_AUTO_APPROVED",
            position_id=pos.id,
            order_id=buy_fill.order_id,
        )
        self._emit("position_opened", pos.to_dict())
        return pos

    def reject_signal(self, signal_id: str) -> bool:
        sig = self.db.get_signal(signal_id)
        if sig is None or sig.status != SignalStatus.PENDING:
            return False
        updated = self.db.update_signal_status(signal_id, SignalStatus.REJECTED)
        if updated:
            self._emit("signal_rejected", {"id": signal_id, "symbol": sig.symbol})
        return updated

    def close_position(self, position_id: str, reason: str = "MANUAL_CLOSE") -> Position:
        pos = self.db.get_position(position_id)
        if pos is None:
            raise ValueError(f"Position '{position_id}' not found.")
        if pos.status != PositionStatus.OPEN:
            raise ValueError(f"Position '{position_id}' is already CLOSED.")

        ref_price = self._last_prices.get(pos.symbol)
        if not ref_price:
            try:
                ref_price = self.market_data.fetch_latest_price(pos.symbol)
            except Exception:
                ref_price = pos.entry_price

        sell_fill = self.broker.place_market_sell(
            symbol=pos.symbol,
            quantity=pos.quantity,
            reference_price=ref_price,
            oco_order_id=pos.oco_order_id,
        )
        return self._finalize_position_close(pos, sell_fill, exit_reason=reason)

    def kill_switch(self) -> Dict[str, Any]:
        """Emergency Kill Switch: pause engine, reject all pending signals, flatten all open positions."""
        self.set_paused(True)

        rejected_signals = 0
        for sig in self.db.list_signals(status=SignalStatus.PENDING, limit=100):
            if self.db.update_signal_status(sig.id, SignalStatus.REJECTED):
                rejected_signals += 1

        closed_positions: List[str] = []
        for pos in self.db.list_positions(status=PositionStatus.OPEN, mode=self.trading_mode):
            closed = self.close_position(pos.id, reason="KILL_SWITCH")
            closed_positions.append(closed.id)

        summary = {
            "paused": True,
            "rejected_signals": rejected_signals,
            "closed_positions": closed_positions,
            "timestamp": utc_now_iso(),
        }
        self._emit("kill_switch_triggered", summary)
        return summary

    # ---------------- Core Scan & Position Management Tick ----------------

    def _expire_stale_signals(self) -> int:
        now = datetime.now(timezone.utc)
        expired = 0
        for sig in self.db.list_signals(status=SignalStatus.PENDING, limit=100):
            if sig.expires_at:
                try:
                    if now > datetime.fromisoformat(sig.expires_at):
                        self.db.update_signal_status(sig.id, SignalStatus.EXPIRED)
                        expired += 1
                except ValueError:
                    pass
        return expired

    def scan_once(
        self,
        preloaded_bundles: Optional[Dict[str, Dict[str, pd.DataFrame]]] = None,
        btc_df_1h: Optional[pd.DataFrame] = None,
    ) -> Dict[str, Any]:
        """
        Execute one full multi-coin scan & position management cycle.
        `preloaded_bundles` allows deterministic offline testing without network calls.
        """
        expired_count = self._expire_stale_signals()
        watchlist = self.db.list_watchlist(enabled_only=True)
        open_positions = self.db.list_positions(status=PositionStatus.OPEN, mode=self.trading_mode)

        symbols_needed = list({w.symbol for w in watchlist} | {p.symbol for p in open_positions})

        # Fetch BTC 1h regime once
        if btc_df_1h is None:
            if preloaded_bundles and "BTC/USDT" in preloaded_bundles:
                btc_df_1h = preloaded_bundles["BTC/USDT"].get("1h")
            else:
                try:
                    btc_df_1h = self.market_data.fetch_ohlcv_history(
                        "BTC/USDT", "1h", days=15, use_cache=False
                    )
                except Exception as exc:
                    self.logger.warning("Failed fetching BTC 1h regime data: %s", exc)
        self._btc_regime_ok = MarketRegimeFilter().is_bullish_now(btc_df_1h)

        # Gather MTF bundles for all needed symbols
        bundles: Dict[str, Dict[str, pd.DataFrame]] = {}
        for sym in symbols_needed:
            if preloaded_bundles and sym in preloaded_bundles:
                bundles[sym] = preloaded_bundles[sym]
            else:
                try:
                    bundles[sym] = self.market_data.fetch_mtf_bundle(sym, days=7, use_cache=False)
                except Exception as exc:
                    self.logger.warning("Failed fetching candles for %s: %s", sym, exc)
                    continue
            df15 = bundles[sym].get("15m")
            if df15 is not None and not df15.empty:
                self._last_prices[sym] = float(df15["close"].iloc[-1])

        # 1. Sync & manage all OPEN positions (ALWAYS runs even when paused!)
        closed_this_tick: List[str] = []
        trailed_this_tick: List[str] = []

        for pos in open_positions:
            bundle = bundles.get(pos.symbol)
            df15 = bundle.get("15m") if bundle else None
            if df15 is None or df15.empty:
                continue

            last_bar = df15.iloc[-1]
            curr_open = float(last_bar["open"])
            curr_close = float(last_bar["close"])
            curr_low = float(last_bar["low"])
            curr_high = float(last_bar["high"])

            # Check if OCO SL/TP already triggered
            fill = self.broker.sync_open_position(
                position=pos,
                current_price=curr_close,
                bar_low=curr_low,
                bar_high=curr_high,
                bar_open=curr_open,
            )
            if fill is not None:
                self._finalize_position_close(pos, fill, exit_reason=fill.exit_reason or "OCO_FILLED")
                closed_this_tick.append(pos.id)
                continue

            # Update 1R Breakeven + 2x ATR Trailing Stop
            atr_series = atr(df15, 14)
            curr_atr = float(atr_series.iloc[-1]) if not pd.isna(atr_series.iloc[-1]) else pos.atr_at_entry
            new_high, new_sl, trailing_active = self.risk_mgr.update_trailing_stop(
                entry_price=pos.entry_price,
                initial_stop_loss=pos.initial_stop_loss,
                current_stop_loss=pos.stop_loss,
                highest_price=pos.highest_price,
                current_high=curr_high,
                atr_value=curr_atr,
                trailing_active=pos.trailing_active,
            )

            # Only replace OCO when SL improves meaningfully (>= 0.25%) to avoid exchange spam
            sl_improvement_pct = (new_sl - pos.stop_loss) / pos.stop_loss if pos.stop_loss > 0 else 0.0
            if new_sl > pos.stop_loss and sl_improvement_pct >= 0.0025:
                oco = self.broker.replace_oco_protection(
                    symbol=pos.symbol,
                    old_oco_id=pos.oco_order_id,
                    quantity=pos.quantity,
                    new_stop_loss=new_sl,
                    take_profit=pos.take_profit,
                )
                pos.oco_order_id = oco.oco_order_id
                pos.stop_loss = round(oco.stop_loss, 8)
                pos.highest_price = round(new_high, 8)
                pos.trailing_active = trailing_active
                self.db.save_position(pos)
                trailed_this_tick.append(pos.id)
                self._emit("trailing_updated", pos.to_dict())
            elif new_high > pos.highest_price or trailing_active != pos.trailing_active:
                pos.highest_price = round(new_high, 8)
                pos.trailing_active = trailing_active
                self.db.save_position(pos)

        # 2. Refresh equity & Daily Loss Lock
        bal = self.broker.get_balance(self._last_prices)
        daily = self.db.get_or_create_daily_stats(bal.total_equity_usdt)
        daily.current_equity = bal.total_equity_usdt
        if self.risk_mgr.check_daily_loss_lock(daily) and not daily.daily_loss_locked:
            daily.daily_loss_locked = True
            self._emit("daily_loss_locked", daily.to_dict())
        self.db.save_daily_stats(daily)

        # 3. Scan for new BUY signals if active & not locked
        new_signals: List[TradeSignal] = []
        auto_executed: List[str] = []

        if not self.is_paused() and not daily.daily_loss_locked:
            active_strategies = self.db.get_setting(
                "active_strategies", ["mtf_trend_pullback", "volatility_breakout"]
            )
            exec_mode = ExecutionMode(
                self.db.get_setting("execution_mode", ExecutionMode.SEMI_AUTO.value)
            )
            full_auto_strats = set(self.db.get_setting("full_auto_strategies", []))

            open_positions = self.db.list_positions(status=PositionStatus.OPEN, mode=self.trading_mode)
            pending_signals = self.db.list_signals(status=SignalStatus.PENDING, limit=100)
            pending_keys = {(s.symbol, s.strategy_name) for s in pending_signals}

            for item in watchlist:
                bundle = bundles.get(item.symbol)
                if not bundle or bundle["15m"].empty:
                    continue

                for strat_name in active_strategies:
                    if (item.symbol, strat_name) in pending_keys:
                        continue
                    try:
                        strat = StrategyRegistry.get(strat_name)
                    except ValueError:
                        continue

                    sig = strat.evaluate_latest(
                        symbol=item.symbol,
                        df_15m=bundle["15m"],
                        df_1h=bundle.get("1h"),
                        df_4h=bundle.get("4h"),
                        btc_df_1h=btc_df_1h,
                        risk_config=self.risk_config,
                    )
                    if sig is None:
                        continue

                    # Pre-validate against Conservative Pro Risk Guardrails
                    size_res = self.risk_mgr.validate_new_entry(
                        signal=sig,
                        open_positions=open_positions,
                        daily_stats=daily,
                        total_equity_usdt=bal.total_equity_usdt,
                        available_cash_usdt=bal.free_usdt,
                    )
                    if not size_res.approved:
                        self.logger.info(
                            "Signal skipped for %s (%s): %s", sig.symbol, strat_name, size_res.reason
                        )
                        continue

                    sig.suggested_quantity = round(size_res.quantity, 8)
                    sig.suggested_notional_usdt = round(size_res.notional_usdt, 2)
                    sig.estimated_risk_usdt = round(size_res.estimated_risk_usdt, 2)
                    sig.risk_reward_ratio = size_res.net_rr
                    self.db.save_signal(sig)
                    pending_keys.add((sig.symbol, strat_name))
                    new_signals.append(sig)
                    self._emit("signal_created", sig.to_dict())

                    # Hybrid Routing: Auto-execute ONLY if FULL_AUTO and strategy is whitelisted
                    if exec_mode == ExecutionMode.FULL_AUTO and strat_name in full_auto_strats:
                        try:
                            pos = self.approve_signal(sig.id, auto=True)
                            auto_executed.append(pos.id)
                            open_positions = self.db.list_positions(
                                status=PositionStatus.OPEN, mode=self.trading_mode
                            )
                            bal = self.broker.get_balance(self._last_prices)
                        except Exception as exc:
                            self.logger.warning("Full-auto execution failed for %s: %s", sig.id, exc)

        self._last_scan_at = utc_now_iso()
        return {
            "scanned_at": self._last_scan_at,
            "btc_regime_ok": self._btc_regime_ok,
            "expired_signals": expired_count,
            "closed_positions": closed_this_tick,
            "trailed_positions": trailed_this_tick,
            "new_signals": [s.to_dict() for s in new_signals],
            "auto_executed_positions": auto_executed,
            "daily_loss_locked": daily.daily_loss_locked,
            "equity_usdt": bal.total_equity_usdt,
        }

    def get_status_snapshot(self) -> Dict[str, Any]:
        """Return full live dashboard snapshot for FastAPI & Telegram /status."""
        bal = self.broker.get_balance(self._last_prices)
        daily = self.db.get_or_create_daily_stats(bal.total_equity_usdt)
        daily.current_equity = bal.total_equity_usdt
        open_positions = self.db.list_positions(status=PositionStatus.OPEN, mode=self.trading_mode)
        pending_signals = self.db.list_signals(status=SignalStatus.PENDING, limit=50)

        enriched_positions = []
        for p in open_positions:
            d = p.to_dict()
            mark = self._last_prices.get(p.symbol, p.entry_price)
            unrealized = (mark - p.entry_price) * p.quantity - p.entry_fee_usdt
            unrealized_pct = (unrealized / p.cost_usdt) * 100.0 if p.cost_usdt > 0 else 0.0
            d["mark_price"] = round(mark, 8)
            d["unrealized_pnl_usdt"] = round(unrealized, 4)
            d["unrealized_pnl_pct"] = round(unrealized_pct, 2)
            enriched_positions.append(d)

        return {
            "trading_mode": self.trading_mode.value,
            "execution_mode": self.db.get_setting("execution_mode", ExecutionMode.SEMI_AUTO.value),
            "paused": self.is_paused(),
            "btc_regime_ok": self._btc_regime_ok,
            "last_scan_at": self._last_scan_at,
            "balance": {
                "free_usdt": bal.free_usdt,
                "total_equity_usdt": bal.total_equity_usdt,
                "assets": bal.assets,
            },
            "daily_stats": daily.to_dict(),
            "risk_config": self.risk_config.to_dict(),
            "active_strategies": self.db.get_setting("active_strategies", []),
            "full_auto_strategies": self.db.get_setting("full_auto_strategies", []),
            "open_positions": enriched_positions,
            "pending_signals": [s.to_dict() for s in pending_signals],
            "watchlist": [w.to_dict() for w in self.db.list_watchlist()],
            "last_prices": self._last_prices,
        }
