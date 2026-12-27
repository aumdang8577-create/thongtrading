"""Binance Global Spot Broker supporting Testnet and Live execution with OCO Hard SL/TP."""

from __future__ import annotations

import logging
import os
from typing import Any, Dict, Optional
try:
    import ccxt
except ImportError:  # pragma: no cover
    ccxt = None  # type: ignore[assignment]

from ..models import Position, RiskConfig, TradingMode
from .base import (
    BaseBroker,
    BrokerBalance,
    LiveTradingLockedError,
    OCOOrderResult,
    OrderFill,
)


class BinanceSpotBroker(BaseBroker):
    """
    Production Binance Global Spot broker via ccxt.
    - Enforces explicit double-lock before LIVE mode can ever send orders.
    - Uses native exchange-side OCO orders (Take-Profit LIMIT_MAKER + Stop-Loss STOP_LOSS_LIMIT).
    - Falls back to standalone STOP_LOSS_LIMIT if OCO fails, ensuring no live trade is unprotected.
    """

    def __init__(
        self,
        mode: TradingMode = TradingMode.TESTNET,
        api_key: Optional[str] = None,
        api_secret: Optional[str] = None,
        live_confirmed: bool = False,
        risk_config: Optional[RiskConfig] = None,
        exchange: Optional[ccxt.Exchange] = None,
    ):
        if mode not in (TradingMode.TESTNET, TradingMode.LIVE):
            raise ValueError("BinanceSpotBroker only supports TESTNET or LIVE mode.")

        self.logger = logging.getLogger("daytrade.binance_spot")
        self.mode = mode
        self.risk_config = risk_config or RiskConfig()
        self._markets_loaded = False

        if mode == TradingMode.LIVE:
            env_unlocked = os.getenv("LIVE_TRADING_ENABLED", "").strip().lower() == "true"
            if not (env_unlocked and live_confirmed):
                raise LiveTradingLockedError(
                    "LIVE trading is locked. Set LIVE_TRADING_ENABLED=true in environment "
                    "AND pass live_confirmed=True after verifying backtest & testnet readiness."
                )

        if exchange is not None:
            self.exchange = exchange
        else:
            if mode == TradingMode.TESTNET:
                key = api_key or os.getenv("BINANCE_TESTNET_API_KEY", "")
                secret = api_secret or os.getenv("BINANCE_TESTNET_SECRET", "")
            else:
                key = api_key or os.getenv("BINANCE_API_KEY", "")
                secret = api_secret or os.getenv("BINANCE_SECRET", "")

            if not key or not secret:
                env_hint = (
                    "BINANCE_TESTNET_API_KEY / BINANCE_TESTNET_SECRET"
                    if mode == TradingMode.TESTNET
                    else "BINANCE_API_KEY / BINANCE_SECRET"
                )
                raise ValueError(f"Missing Binance API credentials ({env_hint}) for {mode.value} mode.")

            self.exchange = ccxt.binance(
                {
                    "apiKey": key,
                    "secret": secret,
                    "enableRateLimit": True,
                    "options": {
                        "defaultType": "spot",
                        "adjustForTimeDifference": True,
                    },
                }
            )
            if mode == TradingMode.TESTNET:
                self.exchange.set_sandbox_mode(True)

    def _ensure_markets(self) -> None:
        if not self._markets_loaded:
            self.exchange.load_markets()
            self._markets_loaded = True

    def _round_qty(self, symbol: str, quantity: float) -> float:
        self._ensure_markets()
        return float(self.exchange.amount_to_precision(symbol, quantity))

    def _round_price(self, symbol: str, price: float) -> float:
        self._ensure_markets()
        return float(self.exchange.price_to_precision(symbol, price))

    def _market_id(self, symbol: str) -> str:
        self._ensure_markets()
        return str(self.exchange.market(symbol)["id"])

    def _extract_fee_usdt(self, order: Dict[str, Any], avg_price: float, notional: float) -> float:
        fee_info = order.get("fee") or {}
        cost = fee_info.get("cost")
        currency = str(fee_info.get("currency") or "").upper()
        if cost is not None:
            cost_f = float(cost)
            if currency == "USDT":
                return cost_f
            # Base asset fee converted to USDT
            if currency and avg_price > 0 and currency != "BNB":
                return cost_f * avg_price
        return notional * self.risk_config.fee_rate

    def get_balance(self, mark_prices: Optional[Dict[str, float]] = None) -> BrokerBalance:
        prices = mark_prices or {}
        bal = self.exchange.fetch_balance()
        free_map = bal.get("free", {}) or {}
        total_map = bal.get("total", {}) or {}

        free_usdt = float(free_map.get("USDT", 0.0) or 0.0)
        total_usdt = float(total_map.get("USDT", 0.0) or 0.0)

        assets: Dict[str, float] = {"USDT": total_usdt}
        equity = total_usdt

        for asset, qty in total_map.items():
            qty_f = float(qty or 0.0)
            if asset == "USDT" or qty_f <= 0:
                continue
            assets[asset] = qty_f
            sym = f"{asset}/USDT"
            if sym in prices:
                equity += qty_f * float(prices[sym])

        return BrokerBalance(
            free_usdt=round(free_usdt, 4),
            total_equity_usdt=round(equity, 4),
            assets=assets,
        )

    def place_market_buy(
        self, symbol: str, quantity: float, reference_price: float
    ) -> OrderFill:
        qty = self._round_qty(symbol, quantity)
        if qty * reference_price < self.risk_config.min_notional_usdt:
            raise ValueError(
                f"Rounded order notional ${qty * reference_price:.2f} below MIN_NOTIONAL ${self.risk_config.min_notional_usdt:.2f}"
            )

        order = self.exchange.create_order(symbol, "market", "buy", qty)
        filled_qty = float(order.get("filled") or order.get("amount") or qty)
        avg_price = float(order.get("average") or order.get("price") or reference_price)
        notional = float(order.get("cost") or (filled_qty * avg_price))
        fee_usdt = self._extract_fee_usdt(order, avg_price, notional)

        # Spot buy fee may be deducted from base asset; adjust net held qty if fee was in base coin
        fee_info = order.get("fee") or {}
        base_asset = symbol.split("/")[0].upper()
        if str(fee_info.get("currency") or "").upper() == base_asset and fee_info.get("cost"):
            filled_qty = max(0.0, filled_qty - float(fee_info["cost"]))

        return OrderFill(
            order_id=str(order.get("id", "")),
            symbol=symbol,
            side="BUY",
            filled_qty=filled_qty,
            avg_price=avg_price,
            notional_usdt=notional,
            fee_usdt=fee_usdt,
            status=str(order.get("status", "FILLED")).upper(),
            raw=order,
        )

    def place_oco_protection(
        self, symbol: str, quantity: float, stop_loss: float, take_profit: float
    ) -> OCOOrderResult:
        qty = self._round_qty(symbol, quantity)
        tp_px = self._round_price(symbol, take_profit)
        sl_stop_px = self._round_price(symbol, stop_loss)
        sl_limit_px = self._round_price(symbol, stop_loss * 0.997)
        market_id = self._market_id(symbol)

        # Try modern Binance Spot OCO endpoint (/api/v3/orderList/oco)
        try:
            if hasattr(self.exchange, "private_post_order_list_oco"):
                resp = self.exchange.private_post_order_list_oco(
                    {
                        "symbol": market_id,
                        "side": "SELL",
                        "quantity": qty,
                        "aboveType": "LIMIT_MAKER",
                        "abovePrice": tp_px,
                        "belowType": "STOP_LOSS_LIMIT",
                        "belowStopPrice": sl_stop_px,
                        "belowPrice": sl_limit_px,
                        "belowTimeInForce": "GTC",
                    }
                )
                return OCOOrderResult(
                    oco_order_id=str(resp.get("orderListId", "")),
                    symbol=symbol,
                    quantity=qty,
                    stop_loss=sl_stop_px,
                    take_profit=tp_px,
                    status="OPEN",
                    raw=resp,
                )
            elif hasattr(self.exchange, "private_post_order_oco"):
                resp = self.exchange.private_post_order_oco(
                    {
                        "symbol": market_id,
                        "side": "SELL",
                        "quantity": qty,
                        "price": tp_px,
                        "stopPrice": sl_stop_px,
                        "stopLimitPrice": sl_limit_px,
                        "stopLimitTimeInForce": "GTC",
                    }
                )
                return OCOOrderResult(
                    oco_order_id=str(resp.get("orderListId", "")),
                    symbol=symbol,
                    quantity=qty,
                    stop_loss=sl_stop_px,
                    take_profit=tp_px,
                    status="OPEN",
                    raw=resp,
                )
        except Exception as exc:
            self.logger.warning(
                "Native OCO placement failed for %s (%s); falling back to standalone STOP_LOSS_LIMIT.",
                symbol,
                exc,
            )

        # Safety Fallback: Standalone exchange-side STOP_LOSS_LIMIT so live trade is NEVER naked
        sl_order = self.exchange.create_order(
            symbol,
            "stop_loss_limit",
            "sell",
            qty,
            sl_limit_px,
            {"stopPrice": sl_stop_px, "timeInForce": "GTC"},
        )
        return OCOOrderResult(
            oco_order_id=f"sl:{sl_order.get('id', '')}",
            symbol=symbol,
            quantity=qty,
            stop_loss=sl_stop_px,
            take_profit=tp_px,
            status="SL_ONLY",
            raw=sl_order,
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
        if not order_id:
            return False
        market_id = self._market_id(symbol)
        try:
            if order_id.startswith("sl:"):
                raw_id = order_id.split("sl:", 1)[1]
                self.exchange.cancel_order(raw_id, symbol)
                return True
            if hasattr(self.exchange, "private_delete_orderlist"):
                self.exchange.private_delete_orderlist(
                    {"symbol": market_id, "orderListId": int(order_id)}
                )
                return True
            self.exchange.cancel_order(order_id, symbol)
            return True
        except Exception as exc:
            self.logger.warning("Cancel order %s on %s returned: %s", order_id, symbol, exc)
            return False

    def place_market_sell(
        self,
        symbol: str,
        quantity: float,
        reference_price: float,
        oco_order_id: Optional[str] = None,
    ) -> OrderFill:
        if oco_order_id:
            self.cancel_order(symbol, oco_order_id)

        qty = self._round_qty(symbol, quantity)
        order = self.exchange.create_order(symbol, "market", "sell", qty)
        filled_qty = float(order.get("filled") or order.get("amount") or qty)
        avg_price = float(order.get("average") or order.get("price") or reference_price)
        notional = float(order.get("cost") or (filled_qty * avg_price))
        fee_usdt = self._extract_fee_usdt(order, avg_price, notional)

        return OrderFill(
            order_id=str(order.get("id", "")),
            symbol=symbol,
            side="SELL",
            filled_qty=filled_qty,
            avg_price=avg_price,
            notional_usdt=notional,
            fee_usdt=fee_usdt,
            status=str(order.get("status", "FILLED")).upper(),
            raw=order,
        )

    def sync_open_position(
        self,
        position: Position,
        current_price: float,
        bar_low: Optional[float] = None,
        bar_high: Optional[float] = None,
        bar_open: Optional[float] = None,
    ) -> Optional[OrderFill]:
        """Reconcile exchange-side OCO / SL order status to detect fills while running or offline."""
        if not position.oco_order_id:
            return None

        try:
            if position.oco_order_id.startswith("sl:"):
                raw_id = position.oco_order_id.split("sl:", 1)[1]
                order = self.exchange.fetch_order(raw_id, position.symbol)
                if str(order.get("status", "")).lower() == "closed":
                    filled_qty = float(order.get("filled") or position.quantity)
                    avg_price = float(order.get("average") or order.get("price") or position.stop_loss)
                    notional = float(order.get("cost") or (filled_qty * avg_price))
                    fee_usdt = self._extract_fee_usdt(order, avg_price, notional)
                    reason = "TRAILING_STOP" if position.trailing_active else "STOP_LOSS"
                    return OrderFill(
                        order_id=str(order.get("id", raw_id)),
                        symbol=position.symbol,
                        side="SELL",
                        filled_qty=filled_qty,
                        avg_price=avg_price,
                        notional_usdt=notional,
                        fee_usdt=fee_usdt,
                        status="FILLED",
                        exit_reason=reason,
                        raw=order,
                    )
                return None

            # Native OCO order list status check
            if hasattr(self.exchange, "private_get_orderlist"):
                oco_info = self.exchange.private_get_orderlist(
                    {"orderListId": int(position.oco_order_id)}
                )
                list_status = str(oco_info.get("listOrderStatus", "")).upper()
                if list_status != "ALL_DONE":
                    return None

                # Inspect child orders to find which leg filled
                for child in oco_info.get("orders", []):
                    child_id = str(child.get("orderId", ""))
                    if not child_id:
                        continue
                    order = self.exchange.fetch_order(child_id, position.symbol)
                    if str(order.get("status", "")).lower() == "closed" and float(order.get("filled") or 0) > 0:
                        filled_qty = float(order.get("filled") or position.quantity)
                        avg_price = float(order.get("average") or order.get("price") or current_price)
                        notional = float(order.get("cost") or (filled_qty * avg_price))
                        fee_usdt = self._extract_fee_usdt(order, avg_price, notional)
                        o_type = str(order.get("type", "")).lower()
                        if "stop" in o_type or avg_price <= position.stop_loss * 1.005:
                            reason = "TRAILING_STOP" if position.trailing_active else "STOP_LOSS"
                        else:
                            reason = "TAKE_PROFIT"
                        return OrderFill(
                            order_id=child_id,
                            symbol=position.symbol,
                            side="SELL",
                            filled_qty=filled_qty,
                            avg_price=avg_price,
                            notional_usdt=notional,
                            fee_usdt=fee_usdt,
                            status="FILLED",
                            exit_reason=reason,
                            raw=order,
                        )
        except Exception as exc:
            self.logger.error("Failed to sync OCO %s for %s: %s", position.oco_order_id, position.symbol, exc)

        return None
