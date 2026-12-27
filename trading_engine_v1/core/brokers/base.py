"""Abstract Broker interface and execution result models."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Dict, Optional

from ..models import Position, TradingMode


class LiveTradingLockedError(PermissionError):
    """Raised when attempting to instantiate or execute LIVE orders without explicit unlock."""


@dataclass
class OrderFill:
    order_id: str
    symbol: str
    side: str  # "BUY" or "SELL"
    filled_qty: float
    avg_price: float
    notional_usdt: float
    fee_usdt: float
    status: str = "FILLED"
    exit_reason: Optional[str] = None
    raw: Dict[str, Any] = field(default_factory=dict)


@dataclass
class OCOOrderResult:
    oco_order_id: str
    symbol: str
    quantity: float
    stop_loss: float
    take_profit: float
    status: str = "OPEN"
    raw: Dict[str, Any] = field(default_factory=dict)


@dataclass
class BrokerBalance:
    free_usdt: float
    total_equity_usdt: float
    assets: Dict[str, float] = field(default_factory=dict)


class BaseBroker(ABC):
    """Common interface implemented by PaperSpotBroker and BinanceSpotBroker."""

    mode: TradingMode

    @abstractmethod
    def get_balance(self, mark_prices: Optional[Dict[str, float]] = None) -> BrokerBalance:
        """Return free USDT cash and total marked-to-market equity in USDT."""

    @abstractmethod
    def place_market_buy(
        self, symbol: str, quantity: float, reference_price: float
    ) -> OrderFill:
        """Execute a Spot BUY order."""

    @abstractmethod
    def place_oco_protection(
        self, symbol: str, quantity: float, stop_loss: float, take_profit: float
    ) -> OCOOrderResult:
        """Place exchange-side (or virtual) Hard Stop-Loss + Take-Profit OCO protection."""

    @abstractmethod
    def replace_oco_protection(
        self,
        symbol: str,
        old_oco_id: Optional[str],
        quantity: float,
        new_stop_loss: float,
        take_profit: float,
    ) -> OCOOrderResult:
        """Cancel old OCO protection and attach updated Trailing Stop + Take-Profit OCO."""

    @abstractmethod
    def cancel_order(self, symbol: str, order_id: str) -> bool:
        """Cancel an open order or OCO order list."""

    @abstractmethod
    def place_market_sell(
        self,
        symbol: str,
        quantity: float,
        reference_price: float,
        oco_order_id: Optional[str] = None,
    ) -> OrderFill:
        """Cancel any attached OCO and exit position via Spot SELL."""

    @abstractmethod
    def sync_open_position(
        self,
        position: Position,
        current_price: float,
        bar_low: Optional[float] = None,
        bar_high: Optional[float] = None,
        bar_open: Optional[float] = None,
    ) -> Optional[OrderFill]:
        """
        Check if an open position's SL/TP OCO order has already been filled.
        Returns OrderFill if closed, else None.
        """
