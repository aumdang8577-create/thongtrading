"""Realistic Local Paper Spot Broker with persisted cash, fees, slippage, and virtual OCO."""

from __future__ import annotations

from typing import Dict, Optional
import uuid

from ..database import TradingDatabase
from ..models import Position, PositionStatus, RiskConfig, TradingMode
from .base import BaseBroker, BrokerBalance, OCOOrderResult, OrderFill


class PaperSpotBroker(BaseBroker):
    """
    Simulates Binance Spot orders using live market reference prices, deducting
    realistic Spot fees (0.10%/side) and slippage (0.05%/side), and persisting
    cash state in SQLite so restarts preserve the exact paper portfolio.
    """

    mode = TradingMode.PAPER

    def __init__(self, db: TradingDatabase, risk_config: Optional[RiskConfig] = None):
        self.db = db
        self.risk_config = risk_config or db.get_risk_config()

    def _get_cash(self) -> float:
        return float(self.db.get_setting("paper_cash_usdt", 1000.0))

    def _set_cash(self, value: float) -> None:
        self.db.set_setting("paper_cash_usdt", round(float(value), 6))

    def reset_balance(self, initial_usdt: float = 1000.0) -> None:
        self._set_cash(initial_usdt)
        self.db.set_setting("paper_initial_capital", float(initial_usdt))

    def get_balance(self, mark_prices: Optional[Dict[str, float]] = None) -> BrokerBalance:
        prices = mark_prices or {}
        cash = self._get_cash()
        open_positions = self.db.list_positions(status=PositionStatus.OPEN, mode=TradingMode.PAPER)

        assets: Dict[str, float] = {"USDT": cash}
        positions_val = 0.0
        for pos in open_positions:
            base = pos.symbol.split("/")[0]
            assets[base] = assets.get(base, 0.0) + pos.quantity
            px = float(prices.get(pos.symbol, pos.entry_price))
            positions_val += pos.quantity * px

        return BrokerBalance(
            free_usdt=round(cash, 4),
            total_equity_usdt=round(cash + positions_val, 4),
            assets=assets,
        )

    def place_market_buy(
        self, symbol: str, quantity: float, reference_price: float
    ) -> OrderFill:
        if quantity <= 0 or reference_price <= 0:
            raise ValueError("Quantity and reference_price must be positive.")

        fill_price = reference_price * (1.0 + self.risk_config.slippage_rate)
        notional = quantity * fill_price
        fee = notional * self.risk_config.fee_rate
        total_debit = notional + fee

        cash = self._get_cash()
        if total_debit > cash + 1e-6:
            raise ValueError(
                f"Insufficient paper USDT balance: need ${total_debit:.2f}, have ${cash:.2f}"
            )

        self._set_cash(max(0.0, cash - total_debit))
        order_id = f"paper-buy-{uuid.uuid4().hex[:10]}"
        return OrderFill(
            order_id=order_id,
            symbol=symbol,
            side="BUY",
            filled_qty=quantity,
            avg_price=fill_price,
            notional_usdt=notional,
            fee_usdt=fee,
            status="FILLED",
            raw={"simulated": True, "reference_price": reference_price},
        )

    def place_oco_protection(
        self, symbol: str, quantity: float, stop_loss: float, take_profit: float
    ) -> OCOOrderResult:
        if stop_loss <= 0 or take_profit <= stop_loss:
            raise ValueError("Invalid OCO levels: take_profit must exceed stop_loss > 0.")
        oco_id = f"paper-oco-{uuid.uuid4().hex[:10]}"
        return OCOOrderResult(
            oco_order_id=oco_id,
            symbol=symbol,
            quantity=quantity,
            stop_loss=stop_loss,
            take_profit=take_profit,
            status="OPEN",
            raw={"simulated": True},
        )

    def replace_oco_protection(
        self,
        symbol: str,
        old_oco_id: Optional[str],
        quantity: float,
        new_stop_loss: float,
        take_profit: float,
    ) -> OCOOrderResult:
        if old_oco_id:
            self.cancel_order(symbol, old_oco_id)
        return self.place_oco_protection(symbol, quantity, new_stop_loss, take_profit)

    def cancel_order(self, symbol: str, order_id: str) -> bool:
        return bool(order_id)

    def place_market_sell(
        self,
        symbol: str,
        quantity: float,
        reference_price: float,
        oco_order_id: Optional[str] = None,
    ) -> OrderFill:
        if quantity <= 0 or reference_price <= 0:
            raise ValueError("Quantity and reference_price must be positive.")

        if oco_order_id:
            self.cancel_order(symbol, oco_order_id)

        fill_price = reference_price * (1.0 - self.risk_config.slippage_rate)
        proceeds = quantity * fill_price
        fee = proceeds * self.risk_config.fee_rate
        net_credit = proceeds - fee

        self._set_cash(self._get_cash() + net_credit)
        order_id = f"paper-sell-{uuid.uuid4().hex[:10]}"
        return OrderFill(
            order_id=order_id,
            symbol=symbol,
            side="SELL",
            filled_qty=quantity,
            avg_price=fill_price,
            notional_usdt=proceeds,
            fee_usdt=fee,
            status="FILLED",
            raw={"simulated": True, "reference_price": reference_price},
        )

    def sync_open_position(
        self,
        position: Position,
        current_price: float,
        bar_low: Optional[float] = None,
        bar_high: Optional[float] = None,
        bar_open: Optional[float] = None,
    ) -> Optional[OrderFill]:
        """
        Evaluate virtual OCO protection against current price / latest candle H-L.
        Conservative tie-breaker: if both SL and TP touched in same bar, SL fills first.
        """
        check_low = min(current_price, bar_low) if bar_low is not None else current_price
        check_high = max(current_price, bar_high) if bar_high is not None else current_price

        if check_low <= position.stop_loss:
            # Stop-Loss triggers at stop_loss (or bar_open if gapped below SL), minus slippage
            trigger_price = (
                min(bar_open, position.stop_loss)
                if bar_open is not None
                else min(current_price, position.stop_loss)
            )
            fill_price = trigger_price * (1.0 - self.risk_config.slippage_rate)
            proceeds = position.quantity * fill_price
            fee = proceeds * self.risk_config.fee_rate
            self._set_cash(self._get_cash() + proceeds - fee)
            reason = "TRAILING_STOP" if position.trailing_active else "STOP_LOSS"
            return OrderFill(
                order_id=f"paper-sl-{uuid.uuid4().hex[:10]}",
                symbol=position.symbol,
                side="SELL",
                filled_qty=position.quantity,
                avg_price=fill_price,
                notional_usdt=proceeds,
                fee_usdt=fee,
                status="FILLED",
                exit_reason=reason,
            )

        if check_high >= position.take_profit:
            # Limit TP fills at take_profit without negative market slippage
            fill_price = position.take_profit
            proceeds = position.quantity * fill_price
            fee = proceeds * self.risk_config.fee_rate
            self._set_cash(self._get_cash() + proceeds - fee)
            return OrderFill(
                order_id=f"paper-tp-{uuid.uuid4().hex[:10]}",
                symbol=position.symbol,
                side="SELL",
                filled_qty=position.quantity,
                avg_price=fill_price,
                notional_usdt=proceeds,
                fee_usdt=fee,
                status="FILLED",
                exit_reason="TAKE_PROFIT",
            )

        return None
