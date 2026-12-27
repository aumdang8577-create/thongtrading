"""Typed domain models for the Crypto Spot Day-Trading Platform."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional
import uuid


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).isoformat()


def utc_today_str() -> str:
    """Return current UTC calendar date (YYYY-MM-DD)."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


class TradingMode(str, Enum):
    PAPER = "PAPER"
    TESTNET = "TESTNET"
    LIVE = "LIVE"


class ExecutionMode(str, Enum):
    SEMI_AUTO = "SEMI_AUTO"
    FULL_AUTO = "FULL_AUTO"


class Side(str, Enum):
    BUY = "BUY"
    SELL = "SELL"


class SignalStatus(str, Enum):
    PENDING = "PENDING"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    EXPIRED = "EXPIRED"
    EXECUTED = "EXECUTED"


class PositionStatus(str, Enum):
    OPEN = "OPEN"
    CLOSED = "CLOSED"


@dataclass
class RiskConfig:
    """Conservative Pro risk guardrails for Binance Spot Day Trading."""

    max_risk_per_trade_pct: float = 0.01        # Max 1.0% account equity risked per trade
    max_concurrent_positions: int = 3           # Max 2-3 correlated crypto positions at once
    daily_loss_limit_pct: float = 0.03          # -3.0% daily drawdown locks trading for UTC day
    min_rr_ratio: float = 2.0                   # Minimum net Risk:Reward after fees + slippage
    fee_rate: float = 0.001                     # 0.10% Binance Spot fee per side (0.20% round-trip)
    slippage_rate: float = 0.0005               # 0.05% realistic slippage per side
    max_position_pct: float = 0.35              # Cap any single position to 35% of equity
    min_notional_usdt: float = 10.0             # Binance Spot MIN_NOTIONAL safety floor
    trailing_activation_r: float = 1.0          # Move to breakeven & trail after +1R profit
    trailing_atr_mult: float = 2.0              # Trail 2x ATR below highest price seen
    require_btc_regime: bool = True             # Block altcoin Longs when BTC regime is bearish

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "RiskConfig":
        valid = {f.name for f in cls.__dataclass_fields__.values()}
        filtered = {k: v for k, v in data.items() if k in valid}
        return cls(**filtered)


@dataclass
class WatchlistItem:
    symbol: str
    enabled: bool = True
    timeframe: str = "15m"
    created_at: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class TradeSignal:
    symbol: str
    strategy_name: str
    timeframe: str
    side: Side
    entry_price: float
    stop_loss: float
    take_profit: float
    atr: float
    risk_reward_ratio: float
    confidence: float = 0.7
    reasons: List[str] = field(default_factory=list)
    btc_regime_ok: bool = True
    id: str = field(default_factory=lambda: f"sig-{uuid.uuid4().hex[:12]}")
    status: SignalStatus = SignalStatus.PENDING
    created_at: str = field(default_factory=utc_now_iso)
    expires_at: Optional[str] = None
    suggested_quantity: float = 0.0
    suggested_notional_usdt: float = 0.0
    estimated_risk_usdt: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["side"] = self.side.value
        d["status"] = self.status.value
        return d


@dataclass
class Position:
    symbol: str
    strategy_name: str
    mode: TradingMode
    entry_price: float
    quantity: float
    cost_usdt: float
    entry_fee_usdt: float
    stop_loss: float
    take_profit: float
    initial_stop_loss: float
    atr_at_entry: float
    highest_price: float
    id: str = field(default_factory=lambda: f"pos-{uuid.uuid4().hex[:12]}")
    signal_id: Optional[str] = None
    exchange_order_id: Optional[str] = None
    oco_order_id: Optional[str] = None
    status: PositionStatus = PositionStatus.OPEN
    trailing_active: bool = False
    opened_at: str = field(default_factory=utc_now_iso)
    closed_at: Optional[str] = None
    exit_price: Optional[float] = None
    exit_fee_usdt: float = 0.0
    exit_reason: Optional[str] = None
    realized_pnl_usdt: float = 0.0
    realized_pnl_pct: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["mode"] = self.mode.value
        d["status"] = self.status.value
        return d


@dataclass
class DailyStats:
    date_utc: str
    starting_equity: float
    current_equity: float
    realized_pnl_usdt: float = 0.0
    trades_count: int = 0
    wins: int = 0
    losses: int = 0
    daily_loss_locked: bool = False

    @property
    def daily_pnl_pct(self) -> float:
        if self.starting_equity <= 0:
            return 0.0
        return (self.current_equity - self.starting_equity) / self.starting_equity

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["daily_pnl_pct"] = round(self.daily_pnl_pct * 100, 4)
        return d


@dataclass
class BacktestTrade:
    symbol: str
    strategy_name: str
    entry_time: str
    exit_time: str
    entry_price: float
    exit_price: float
    stop_loss: float
    take_profit: float
    quantity: float
    gross_pnl_usdt: float
    fees_usdt: float
    net_pnl_usdt: float
    net_pnl_pct: float
    r_multiple: float
    exit_reason: str

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class BacktestMetrics:
    initial_capital: float
    final_equity: float
    net_profit_usdt: float
    total_return_pct: float
    total_trades: int
    wins: int
    losses: int
    win_rate_pct: float
    profit_factor: float
    expectancy_usdt: float
    avg_r_multiple: float
    max_drawdown_pct: float
    sharpe_ratio: float
    total_fees_usdt: float
    daily_loss_lock_days: int
    live_ready: bool
    readiness_reasons: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class BacktestResult:
    symbol: str
    strategy_name: str
    timeframe: str
    start_time: str
    end_time: str
    params: Dict[str, Any]
    metrics: BacktestMetrics
    trades: List[BacktestTrade] = field(default_factory=list)
    equity_curve: List[Dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "symbol": self.symbol,
            "strategy_name": self.strategy_name,
            "timeframe": self.timeframe,
            "start_time": self.start_time,
            "end_time": self.end_time,
            "params": self.params,
            "metrics": self.metrics.to_dict(),
            "trades": [t.to_dict() for t in self.trades],
            "equity_curve": self.equity_curve,
        }


@dataclass
class WalkForwardResult:
    symbol: str
    strategy_name: str
    timeframe: str
    in_sample: BacktestMetrics
    out_of_sample: BacktestMetrics
    oos_passed: bool
    verdict_reasons: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "symbol": self.symbol,
            "strategy_name": self.strategy_name,
            "timeframe": self.timeframe,
            "in_sample": self.in_sample.to_dict(),
            "out_of_sample": self.out_of_sample.to_dict(),
            "oos_passed": self.oos_passed,
            "verdict_reasons": self.verdict_reasons,
        }
