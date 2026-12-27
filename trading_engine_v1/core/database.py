"""SQLite persistence layer (WAL mode) for the Day-Trading Engine."""

from __future__ import annotations

from contextlib import contextmanager
import json
import os
import sqlite3
from typing import Any, Dict, Iterator, List, Optional

from .models import (
    DailyStats,
    ExecutionMode,
    Position,
    PositionStatus,
    RiskConfig,
    Side,
    SignalStatus,
    TradeSignal,
    TradingMode,
    WatchlistItem,
    utc_now_iso,
    utc_today_str,
)

DEFAULT_WATCHLIST = [
    "BTC/USDT",
    "ETH/USDT",
    "SOL/USDT",
    "BNB/USDT",
    "XRP/USDT",
    "DOGE/USDT",
    "SUI/USDT",
]


class TradingDatabase:
    """Thread-safe, ACID SQLite store for watchlist, signals, positions, journal, and backtests."""

    def __init__(self, db_path: Optional[str] = None):
        if db_path is None:
            base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
            data_dir = os.path.join(base_dir, "data")
            os.makedirs(data_dir, exist_ok=True)
            db_path = os.path.join(data_dir, "daytrade.db")
        else:
            parent = os.path.dirname(os.path.abspath(db_path))
            if parent:
                os.makedirs(parent, exist_ok=True)

        self.db_path = db_path
        self._init_schema()
        self._seed_defaults()

    @contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path, timeout=15.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._conn() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS watchlist (
                    symbol TEXT PRIMARY KEY,
                    enabled INTEGER NOT NULL DEFAULT 1,
                    timeframe TEXT NOT NULL DEFAULT '15m',
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS signals (
                    id TEXT PRIMARY KEY,
                    symbol TEXT NOT NULL,
                    strategy_name TEXT NOT NULL,
                    timeframe TEXT NOT NULL,
                    side TEXT NOT NULL,
                    entry_price REAL NOT NULL,
                    stop_loss REAL NOT NULL,
                    take_profit REAL NOT NULL,
                    atr REAL NOT NULL,
                    risk_reward_ratio REAL NOT NULL,
                    confidence REAL NOT NULL,
                    reasons_json TEXT NOT NULL,
                    btc_regime_ok INTEGER NOT NULL,
                    status TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    expires_at TEXT,
                    suggested_quantity REAL NOT NULL DEFAULT 0.0,
                    suggested_notional_usdt REAL NOT NULL DEFAULT 0.0,
                    estimated_risk_usdt REAL NOT NULL DEFAULT 0.0
                );

                CREATE INDEX IF NOT EXISTS idx_signals_status_created
                    ON signals (status, created_at DESC);

                CREATE TABLE IF NOT EXISTS positions (
                    id TEXT PRIMARY KEY,
                    signal_id TEXT,
                    symbol TEXT NOT NULL,
                    strategy_name TEXT NOT NULL,
                    mode TEXT NOT NULL,
                    entry_price REAL NOT NULL,
                    quantity REAL NOT NULL,
                    cost_usdt REAL NOT NULL,
                    entry_fee_usdt REAL NOT NULL,
                    stop_loss REAL NOT NULL,
                    take_profit REAL NOT NULL,
                    initial_stop_loss REAL NOT NULL,
                    atr_at_entry REAL NOT NULL,
                    highest_price REAL NOT NULL,
                    exchange_order_id TEXT,
                    oco_order_id TEXT,
                    status TEXT NOT NULL,
                    trailing_active INTEGER NOT NULL DEFAULT 0,
                    opened_at TEXT NOT NULL,
                    closed_at TEXT,
                    exit_price REAL,
                    exit_fee_usdt REAL NOT NULL DEFAULT 0.0,
                    exit_reason TEXT,
                    realized_pnl_usdt REAL NOT NULL DEFAULT 0.0,
                    realized_pnl_pct REAL NOT NULL DEFAULT 0.0
                );

                CREATE INDEX IF NOT EXISTS idx_positions_status
                    ON positions (status, opened_at DESC);

                CREATE TABLE IF NOT EXISTS trade_journal (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp TEXT NOT NULL,
                    mode TEXT NOT NULL,
                    symbol TEXT NOT NULL,
                    strategy_name TEXT NOT NULL,
                    action TEXT NOT NULL,
                    price REAL NOT NULL,
                    quantity REAL NOT NULL,
                    notional_usdt REAL NOT NULL,
                    fee_usdt REAL NOT NULL DEFAULT 0.0,
                    pnl_usdt REAL,
                    pnl_pct REAL,
                    reason TEXT NOT NULL,
                    position_id TEXT,
                    order_id TEXT
                );

                CREATE TABLE IF NOT EXISTS daily_stats (
                    date_utc TEXT PRIMARY KEY,
                    starting_equity REAL NOT NULL,
                    current_equity REAL NOT NULL,
                    realized_pnl_usdt REAL NOT NULL DEFAULT 0.0,
                    trades_count INTEGER NOT NULL DEFAULT 0,
                    wins INTEGER NOT NULL DEFAULT 0,
                    losses INTEGER NOT NULL DEFAULT 0,
                    daily_loss_locked INTEGER NOT NULL DEFAULT 0
                );

                CREATE TABLE IF NOT EXISTS backtest_runs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    symbol TEXT NOT NULL,
                    strategy_name TEXT NOT NULL,
                    timeframe TEXT NOT NULL,
                    start_time TEXT NOT NULL,
                    end_time TEXT NOT NULL,
                    params_json TEXT NOT NULL,
                    metrics_json TEXT NOT NULL,
                    live_ready INTEGER NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS engine_settings (
                    key TEXT PRIMARY KEY,
                    value_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                """
            )

    def _seed_defaults(self) -> None:
        now = utc_now_iso()
        with self._conn() as conn:
            count = conn.execute("SELECT COUNT(*) FROM watchlist").fetchone()[0]
            if count == 0:
                conn.executemany(
                    "INSERT OR IGNORE INTO watchlist (symbol, enabled, timeframe, created_at) VALUES (?, 1, '15m', ?)",
                    [(sym, now) for sym in DEFAULT_WATCHLIST],
                )

            defaults: Dict[str, Any] = {
                "trading_mode": TradingMode.PAPER.value,
                "execution_mode": ExecutionMode.SEMI_AUTO.value,
                "paused": False,
                "active_strategies": ["mtf_trend_pullback", "volatility_breakout"],
                "full_auto_strategies": [],
                "paper_cash_usdt": 1000.0,
                "paper_initial_capital": 1000.0,
                "risk_config": RiskConfig().to_dict(),
            }
            for k, v in defaults.items():
                conn.execute(
                    "INSERT OR IGNORE INTO engine_settings (key, value_json, updated_at) VALUES (?, ?, ?)",
                    (k, json.dumps(v), now),
                )

    # ---------------- Settings ----------------

    def get_setting(self, key: str, default: Any = None) -> Any:
        with self._conn() as conn:
            row = conn.execute(
                "SELECT value_json FROM engine_settings WHERE key = ?", (key,)
            ).fetchone()
            if not row:
                return default
            return json.loads(row["value_json"])

    def set_setting(self, key: str, value: Any) -> None:
        now = utc_now_iso()
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO engine_settings (key, value_json, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json, updated_at = excluded.updated_at
                """,
                (key, json.dumps(value), now),
            )

    def get_risk_config(self) -> RiskConfig:
        raw = self.get_setting("risk_config", {})
        return RiskConfig.from_dict(raw or {})

    def set_risk_config(self, cfg: RiskConfig) -> None:
        self.set_setting("risk_config", cfg.to_dict())

    # ---------------- Watchlist ----------------

    def list_watchlist(self, enabled_only: bool = False) -> List[WatchlistItem]:
        query = "SELECT symbol, enabled, timeframe, created_at FROM watchlist"
        if enabled_only:
            query += " WHERE enabled = 1"
        query += " ORDER BY rowid ASC"
        with self._conn() as conn:
            rows = conn.execute(query).fetchall()
        return [
            WatchlistItem(
                symbol=r["symbol"],
                enabled=bool(r["enabled"]),
                timeframe=r["timeframe"],
                created_at=r["created_at"],
            )
            for r in rows
        ]

    def upsert_watchlist(self, symbol: str, enabled: bool = True, timeframe: str = "15m") -> WatchlistItem:
        normalized = symbol.strip().upper()
        if "/" not in normalized:
            normalized = f"{normalized}/USDT"
        now = utc_now_iso()
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO watchlist (symbol, enabled, timeframe, created_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(symbol) DO UPDATE SET enabled = excluded.enabled, timeframe = excluded.timeframe
                """,
                (normalized, int(enabled), timeframe, now),
            )
        return WatchlistItem(symbol=normalized, enabled=enabled, timeframe=timeframe, created_at=now)

    def remove_watchlist(self, symbol: str) -> bool:
        normalized = symbol.strip().upper()
        with self._conn() as conn:
            cur = conn.execute("DELETE FROM watchlist WHERE symbol = ?", (normalized,))
            return cur.rowcount > 0

    # ---------------- Signals ----------------

    def save_signal(self, signal: TradeSignal) -> TradeSignal:
        with self._conn() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO signals (
                    id, symbol, strategy_name, timeframe, side, entry_price,
                    stop_loss, take_profit, atr, risk_reward_ratio, confidence,
                    reasons_json, btc_regime_ok, status, created_at, expires_at,
                    suggested_quantity, suggested_notional_usdt, estimated_risk_usdt
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    signal.id,
                    signal.symbol,
                    signal.strategy_name,
                    signal.timeframe,
                    signal.side.value,
                    signal.entry_price,
                    signal.stop_loss,
                    signal.take_profit,
                    signal.atr,
                    signal.risk_reward_ratio,
                    signal.confidence,
                    json.dumps(signal.reasons),
                    int(signal.btc_regime_ok),
                    signal.status.value,
                    signal.created_at,
                    signal.expires_at,
                    signal.suggested_quantity,
                    signal.suggested_notional_usdt,
                    signal.estimated_risk_usdt,
                ),
            )
        return signal

    def update_signal_status(self, signal_id: str, status: SignalStatus) -> bool:
        with self._conn() as conn:
            cur = conn.execute(
                "UPDATE signals SET status = ? WHERE id = ?",
                (status.value, signal_id),
            )
            return cur.rowcount > 0

    def get_signal(self, signal_id: str) -> Optional[TradeSignal]:
        with self._conn() as conn:
            row = conn.execute("SELECT * FROM signals WHERE id = ?", (signal_id,)).fetchone()
        return self._row_to_signal(row) if row else None

    def list_signals(self, status: Optional[SignalStatus] = None, limit: int = 50) -> List[TradeSignal]:
        with self._conn() as conn:
            if status is not None:
                rows = conn.execute(
                    "SELECT * FROM signals WHERE status = ? ORDER BY created_at DESC LIMIT ?",
                    (status.value, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM signals ORDER BY created_at DESC LIMIT ?",
                    (limit,),
                ).fetchall()
        return [self._row_to_signal(r) for r in rows]

    @staticmethod
    def _row_to_signal(r: sqlite3.Row) -> TradeSignal:
        return TradeSignal(
            id=r["id"],
            symbol=r["symbol"],
            strategy_name=r["strategy_name"],
            timeframe=r["timeframe"],
            side=Side(r["side"]),
            entry_price=r["entry_price"],
            stop_loss=r["stop_loss"],
            take_profit=r["take_profit"],
            atr=r["atr"],
            risk_reward_ratio=r["risk_reward_ratio"],
            confidence=r["confidence"],
            reasons=json.loads(r["reasons_json"]),
            btc_regime_ok=bool(r["btc_regime_ok"]),
            status=SignalStatus(r["status"]),
            created_at=r["created_at"],
            expires_at=r["expires_at"],
            suggested_quantity=r["suggested_quantity"],
            suggested_notional_usdt=r["suggested_notional_usdt"],
            estimated_risk_usdt=r["estimated_risk_usdt"],
        )

    # ---------------- Positions ----------------

    def save_position(self, pos: Position) -> Position:
        with self._conn() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO positions (
                    id, signal_id, symbol, strategy_name, mode, entry_price,
                    quantity, cost_usdt, entry_fee_usdt, stop_loss, take_profit,
                    initial_stop_loss, atr_at_entry, highest_price,
                    exchange_order_id, oco_order_id, status, trailing_active,
                    opened_at, closed_at, exit_price, exit_fee_usdt,
                    exit_reason, realized_pnl_usdt, realized_pnl_pct
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    pos.id,
                    pos.signal_id,
                    pos.symbol,
                    pos.strategy_name,
                    pos.mode.value,
                    pos.entry_price,
                    pos.quantity,
                    pos.cost_usdt,
                    pos.entry_fee_usdt,
                    pos.stop_loss,
                    pos.take_profit,
                    pos.initial_stop_loss,
                    pos.atr_at_entry,
                    pos.highest_price,
                    pos.exchange_order_id,
                    pos.oco_order_id,
                    pos.status.value,
                    int(pos.trailing_active),
                    pos.opened_at,
                    pos.closed_at,
                    pos.exit_price,
                    pos.exit_fee_usdt,
                    pos.exit_reason,
                    pos.realized_pnl_usdt,
                    pos.realized_pnl_pct,
                ),
            )
        return pos

    def get_position(self, position_id: str) -> Optional[Position]:
        with self._conn() as conn:
            row = conn.execute("SELECT * FROM positions WHERE id = ?", (position_id,)).fetchone()
        return self._row_to_position(row) if row else None

    def list_positions(
        self,
        status: Optional[PositionStatus] = None,
        mode: Optional[TradingMode] = None,
        limit: int = 100,
    ) -> List[Position]:
        clauses: List[str] = []
        params: List[Any] = []
        if status is not None:
            clauses.append("status = ?")
            params.append(status.value)
        if mode is not None:
            clauses.append("mode = ?")
            params.append(mode.value)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(limit)
        with self._conn() as conn:
            rows = conn.execute(
                f"SELECT * FROM positions {where} ORDER BY opened_at DESC LIMIT ?",
                params,
            ).fetchall()
        return [self._row_to_position(r) for r in rows]

    @staticmethod
    def _row_to_position(r: sqlite3.Row) -> Position:
        return Position(
            id=r["id"],
            signal_id=r["signal_id"],
            symbol=r["symbol"],
            strategy_name=r["strategy_name"],
            mode=TradingMode(r["mode"]),
            entry_price=r["entry_price"],
            quantity=r["quantity"],
            cost_usdt=r["cost_usdt"],
            entry_fee_usdt=r["entry_fee_usdt"],
            stop_loss=r["stop_loss"],
            take_profit=r["take_profit"],
            initial_stop_loss=r["initial_stop_loss"],
            atr_at_entry=r["atr_at_entry"],
            highest_price=r["highest_price"],
            exchange_order_id=r["exchange_order_id"],
            oco_order_id=r["oco_order_id"],
            status=PositionStatus(r["status"]),
            trailing_active=bool(r["trailing_active"]),
            opened_at=r["opened_at"],
            closed_at=r["closed_at"],
            exit_price=r["exit_price"],
            exit_fee_usdt=r["exit_fee_usdt"],
            exit_reason=r["exit_reason"],
            realized_pnl_usdt=r["realized_pnl_usdt"],
            realized_pnl_pct=r["realized_pnl_pct"],
        )

    # ---------------- Trade Journal ----------------

    def log_journal(
        self,
        *,
        mode: TradingMode,
        symbol: str,
        strategy_name: str,
        action: str,
        price: float,
        quantity: float,
        notional_usdt: float,
        fee_usdt: float = 0.0,
        pnl_usdt: Optional[float] = None,
        pnl_pct: Optional[float] = None,
        reason: str = "",
        position_id: Optional[str] = None,
        order_id: Optional[str] = None,
    ) -> int:
        with self._conn() as conn:
            cur = conn.execute(
                """
                INSERT INTO trade_journal (
                    timestamp, mode, symbol, strategy_name, action, price,
                    quantity, notional_usdt, fee_usdt, pnl_usdt, pnl_pct,
                    reason, position_id, order_id
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    utc_now_iso(),
                    mode.value,
                    symbol,
                    strategy_name,
                    action,
                    price,
                    quantity,
                    notional_usdt,
                    fee_usdt,
                    pnl_usdt,
                    pnl_pct,
                    reason,
                    position_id,
                    order_id,
                ),
            )
            return int(cur.lastrowid)

    def list_journal(self, limit: int = 100) -> List[Dict[str, Any]]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT * FROM trade_journal ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
        return [dict(r) for r in rows]

    # ---------------- Daily Stats ----------------

    def get_or_create_daily_stats(
        self, current_equity: float, date_utc: Optional[str] = None
    ) -> DailyStats:
        day = date_utc or utc_today_str()
        with self._conn() as conn:
            row = conn.execute(
                "SELECT * FROM daily_stats WHERE date_utc = ?", (day,)
            ).fetchone()
            if row:
                return DailyStats(
                    date_utc=row["date_utc"],
                    starting_equity=row["starting_equity"],
                    current_equity=row["current_equity"],
                    realized_pnl_usdt=row["realized_pnl_usdt"],
                    trades_count=row["trades_count"],
                    wins=row["wins"],
                    losses=row["losses"],
                    daily_loss_locked=bool(row["daily_loss_locked"]),
                )
            conn.execute(
                """
                INSERT INTO daily_stats (
                    date_utc, starting_equity, current_equity, realized_pnl_usdt,
                    trades_count, wins, losses, daily_loss_locked
                ) VALUES (?, ?, ?, 0.0, 0, 0, 0, 0)
                """,
                (day, current_equity, current_equity),
            )
        return DailyStats(
            date_utc=day,
            starting_equity=current_equity,
            current_equity=current_equity,
        )

    def save_daily_stats(self, stats: DailyStats) -> None:
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO daily_stats (
                    date_utc, starting_equity, current_equity, realized_pnl_usdt,
                    trades_count, wins, losses, daily_loss_locked
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(date_utc) DO UPDATE SET
                    current_equity = excluded.current_equity,
                    realized_pnl_usdt = excluded.realized_pnl_usdt,
                    trades_count = excluded.trades_count,
                    wins = excluded.wins,
                    losses = excluded.losses,
                    daily_loss_locked = excluded.daily_loss_locked
                """,
                (
                    stats.date_utc,
                    stats.starting_equity,
                    stats.current_equity,
                    stats.realized_pnl_usdt,
                    stats.trades_count,
                    stats.wins,
                    stats.losses,
                    int(stats.daily_loss_locked),
                ),
            )

    # ---------------- Backtest Runs ----------------

    def save_backtest_run(
        self,
        *,
        symbol: str,
        strategy_name: str,
        timeframe: str,
        start_time: str,
        end_time: str,
        params: Dict[str, Any],
        metrics: Dict[str, Any],
        live_ready: bool,
    ) -> int:
        with self._conn() as conn:
            cur = conn.execute(
                """
                INSERT INTO backtest_runs (
                    symbol, strategy_name, timeframe, start_time, end_time,
                    params_json, metrics_json, live_ready, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    symbol,
                    strategy_name,
                    timeframe,
                    start_time,
                    end_time,
                    json.dumps(params),
                    json.dumps(metrics),
                    int(live_ready),
                    utc_now_iso(),
                ),
            )
            return int(cur.lastrowid)

    def list_backtest_runs(self, limit: int = 50) -> List[Dict[str, Any]]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT * FROM backtest_runs ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
        results = []
        for r in rows:
            item = dict(r)
            item["params"] = json.loads(item.pop("params_json"))
            item["metrics"] = json.loads(item.pop("metrics_json"))
            item["live_ready"] = bool(item["live_ready"])
            results.append(item)
        return results
