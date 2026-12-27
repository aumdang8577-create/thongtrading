"""Interactive Telegram Bot Controller with Inline Keyboard Approve/Reject/Pause/Kill Switch."""

from __future__ import annotations

import logging
import os
from typing import Any, Dict, List, Optional
try:
    import requests as _http_requests
except ImportError:  # pragma: no cover
    _http_requests = None  # type: ignore[assignment]

try:
    import httpx as _http_httpx
except ImportError:  # pragma: no cover
    _http_httpx = None  # type: ignore[assignment]

from .models import PositionStatus, SignalStatus


class TelegramBotController:
    """
    Two-way Telegram bot for Crypto Spot Day Trading:
    - Pushes formatted signal alerts with Inline Keyboard [Approve & Buy] / [Reject].
    - Pushes execution, trailing stop, daily loss lock, and kill switch alerts.
    - Polls commands (/status, /positions, /daily, /pause, /resume, /kill, /help)
      and inline button callbacks strictly restricted to the configured `chat_id`.
    """

    def __init__(
        self,
        engine: Any,
        bot_token: Optional[str] = None,
        chat_id: Optional[str] = None,
    ):
        self.engine = engine
        self.bot_token = (bot_token if bot_token is not None else os.getenv("TELEGRAM_BOT_TOKEN", "")).strip()
        self.chat_id = str(chat_id if chat_id is not None else os.getenv("TELEGRAM_CHAT_ID", "")).strip()
        self.offset: Optional[int] = None
        self.logger = logging.getLogger("daytrade.telegram")

    @property
    def enabled(self) -> bool:
        return bool(self.bot_token and self.chat_id)

    def _api_url(self, method: str) -> str:
        return f"https://api.telegram.org/bot{self.bot_token}/{method}"

    def _http_post(self, url: str, payload: Dict[str, Any], timeout: int = 10):
        if _http_requests is not None:
            return _http_requests.post(url, json=payload, timeout=timeout)
        if _http_httpx is not None:
            return _http_httpx.post(url, json=payload, timeout=timeout)
        raise RuntimeError("Neither requests nor httpx is installed.")

    def _http_get(self, url: str, params: Dict[str, Any], timeout: int = 13):
        if _http_requests is not None:
            return _http_requests.get(url, params=params, timeout=timeout)
        if _http_httpx is not None:
            return _http_httpx.get(url, params=params, timeout=timeout)
        raise RuntimeError("Neither requests nor httpx is installed.")

    def send_message(
        self,
        text: str,
        inline_keyboard: Optional[List[List[Dict[str, str]]]] = None,
    ) -> bool:
        self.logger.info("[TG] %s", text.replace("\n", " | "))
        if not self.enabled:
            return False

        payload: Dict[str, Any] = {
            "chat_id": self.chat_id,
            "text": text,
            "parse_mode": "Markdown",
        }
        if inline_keyboard:
            payload["reply_markup"] = {"inline_keyboard": inline_keyboard}

        try:
            resp = self._http_post(self._api_url("sendMessage"), payload, timeout=10)
            if resp.status_code == 200:
                return True
            self.logger.error("Telegram sendMessage failed (%s): %s", resp.status_code, resp.text)
        except Exception as exc:
            self.logger.error("Telegram sendMessage error: %s", exc)
        return False

    def answer_callback(self, callback_query_id: str, text: str) -> None:
        if not self.enabled or not callback_query_id:
            return
        try:
            self._http_post(
                self._api_url("answerCallbackQuery"),
                {"callback_query_id": callback_query_id, "text": text[:190]},
                timeout=8,
            )
        except Exception as exc:
            self.logger.warning("answerCallbackQuery failed: %s", exc)

    # ---------------- Outgoing Engine Event Formatter ----------------

    def handle_engine_event(self, event_type: str, payload: Dict[str, Any]) -> None:
        """Subscribe directly to DayTradingEngine.on_event."""
        if event_type == "signal_created":
            reasons = "\n".join(f"• {r}" for r in payload.get("reasons", []))
            msg = (
                f"🎯 *NEW DAY-TRADE SIGNAL* ({payload.get('strategy_name')})\n"
                f"Symbol: `{payload.get('symbol')}` ({payload.get('timeframe', '15m')})\n"
                f"Entry: `${payload.get('entry_price')}`\n"
                f"Stop Loss: `${payload.get('stop_loss')}`\n"
                f"Take Profit: `${payload.get('take_profit')}`\n"
                f"Net R:R: `{payload.get('risk_reward_ratio')}:1`\n"
                f"Size: `{payload.get('suggested_quantity')}` (~`${payload.get('suggested_notional_usdt')}` | Risk `${payload.get('estimated_risk_usdt')}`)\n"
            )
            if reasons:
                msg += f"\n{reasons}"
            sig_id = payload.get("id", "")
            buttons = [
                [
                    {"text": "✅ Approve & Buy", "callback_data": f"approve:{sig_id}"},
                    {"text": "❌ Reject", "callback_data": f"reject:{sig_id}"},
                ]
            ]
            self.send_message(msg, inline_keyboard=buttons)

        elif event_type == "position_opened":
            msg = (
                f"🟢 *POSITION OPENED* (`{payload.get('mode')}`)\n"
                f"Symbol: `{payload.get('symbol')}` | Qty: `{payload.get('quantity')}`\n"
                f"Fill: `${payload.get('entry_price')}` | Cost: `${payload.get('cost_usdt')}`\n"
                f"Hard SL: `${payload.get('stop_loss')}` | TP: `${payload.get('take_profit')}`\n"
                f"OCO ID: `{payload.get('oco_order_id')}`"
            )
            self.send_message(msg)

        elif event_type == "position_closed":
            pnl = float(payload.get("realized_pnl_usdt", 0.0))
            pnl_pct = float(payload.get("realized_pnl_pct", 0.0))
            icon = "💰" if pnl > 0 else "🛑"
            msg = (
                f"{icon} *POSITION CLOSED* ({payload.get('exit_reason')})\n"
                f"Symbol: `{payload.get('symbol')}`\n"
                f"Entry: `${payload.get('entry_price')}` -> Exit: `${payload.get('exit_price')}`\n"
                f"Net PnL: `{pnl:+.2f} USDT ({pnl_pct:+.2f}%)`"
            )
            self.send_message(msg)

        elif event_type == "trailing_updated":
            msg = (
                f"🛡️ *TRAILING STOP RAISED*\n"
                f"Symbol: `{payload.get('symbol')}`\n"
                f"New SL: `${payload.get('stop_loss')}` (Peak: `${payload.get('highest_price')}`)"
            )
            self.send_message(msg)

        elif event_type == "daily_loss_locked":
            msg = (
                f"🚨 *DAILY LOSS LIMIT HIT (-3%)*\n"
                f"Trading locked automatically until next UTC day.\n"
                f"Daily PnL: `{payload.get('daily_pnl_pct')}%` | Equity: `${payload.get('current_equity')}`"
            )
            self.send_message(msg)

        elif event_type == "kill_switch_triggered":
            msg = (
                f"☠️ *KILL SWITCH ACTIVATED*\n"
                f"Engine paused | Rejected signals: `{payload.get('rejected_signals')}` | "
                f"Closed positions: `{len(payload.get('closed_positions', []))}`"
            )
            self.send_message(msg)

    # ---------------- Incoming Commands & Inline Callback Handling ----------------

    def _is_authorized(self, sender_chat_id: Any) -> bool:
        return bool(self.chat_id) and str(sender_chat_id) == self.chat_id

    def process_command_text(self, text: str) -> str:
        cmd = text.strip().split()[0].lower() if text.strip() else ""
        if cmd == "/status":
            snap = self.engine.get_status_snapshot()
            bal = snap["balance"]
            daily = snap["daily_stats"]
            state_str = "PAUSED ⏸️" if snap["paused"] else "RUNNING ▶️"
            regime_str = "BULLISH 🟢" if snap["btc_regime_ok"] else "BEARISH/DUMP 🔴"
            msg = (
                f"📊 *Day-Trade Cockpit Status*\n"
                f"Mode: `{snap['trading_mode']}` | Exec: `{snap['execution_mode']}`\n"
                f"Engine: {state_str} | BTC Regime: {regime_str}\n"
                f"Equity: `${bal['total_equity_usdt']:,.2f}` (Free: `${bal['free_usdt']:,.2f}`)\n"
                f"Daily PnL: `{daily['daily_pnl_pct']:+.2f}%` | Locked: `{daily['daily_loss_locked']}`\n"
                f"Open Positions: `{len(snap['open_positions'])}` | Pending Signals: `{len(snap['pending_signals'])}`"
            )
            toggle_cb = "resume" if snap["paused"] else "pause"
            toggle_label = "▶️ Resume" if snap["paused"] else "⏸️ Pause"
            buttons = [
                [
                    {"text": toggle_label, "callback_data": f"ctrl:{toggle_cb}"},
                    {"text": "🚨 KILL SWITCH", "callback_data": "ctrl:kill"},
                ]
            ]
            self.send_message(msg, inline_keyboard=buttons)
            return msg

        if cmd == "/positions":
            snap = self.engine.get_status_snapshot()
            positions = snap["open_positions"]
            if not positions:
                msg = "📭 No open positions."
                self.send_message(msg)
                return msg
            lines = ["📈 *Open Positions:*"]
            buttons: List[List[Dict[str, str]]] = []
            for p in positions:
                lines.append(
                    f"• `{p['symbol']}` Qty `{p['quantity']}` | Entry `${p['entry_price']}` | "
                    f"Mark `${p['mark_price']}` | uPnL `{p['unrealized_pnl_usdt']:+.2f} ({p['unrealized_pnl_pct']:+.2f}%)` | "
                    f"SL `${p['stop_loss']}` / TP `${p['take_profit']}`"
                )
                buttons.append([{"text": f"Close {p['symbol']}", "callback_data": f"close:{p['id']}"}])
            msg = "\n".join(lines)
            self.send_message(msg, inline_keyboard=buttons)
            return msg

        if cmd == "/daily":
            snap = self.engine.get_status_snapshot()
            d = snap["daily_stats"]
            msg = (
                f"📅 *Daily Stats ({d['date_utc']} UTC)*\n"
                f"Start Equity: `${d['starting_equity']:,.2f}`\n"
                f"Current Equity: `${d['current_equity']:,.2f}` (`{d['daily_pnl_pct']:+.2f}%`)\n"
                f"Realized PnL: `{d['realized_pnl_usdt']:+.2f} USDT`\n"
                f"Trades: `{d['trades_count']}` (W: `{d['wins']}` / L: `{d['losses']}`)\n"
                f"Daily Loss Lock: `{d['daily_loss_locked']}`"
            )
            self.send_message(msg)
            return msg

        if cmd == "/pause":
            self.engine.set_paused(True)
            msg = "⏸️ Engine PAUSED (existing OCO protections remain active)."
            self.send_message(msg)
            return msg

        if cmd == "/resume":
            self.engine.set_paused(False)
            msg = "▶️ Engine RESUMED scanning."
            self.send_message(msg)
            return msg

        if cmd == "/kill":
            summary = self.engine.kill_switch()
            return f"Kill switch triggered: closed {len(summary['closed_positions'])} positions"

        msg = (
            "🤖 *Day-Trade Bot Commands*\n"
            "`/status` - Equity, mode & quick controls\n"
            "`/positions` - Open positions & 1-click close\n"
            "`/daily` - Daily PnL & -3% loss lock status\n"
            "`/pause` - Pause new entries\n"
            "`/resume` - Resume scanning\n"
            "`/kill` - Emergency Kill Switch (flatten all)"
        )
        self.send_message(msg)
        return msg

    def process_callback_data(self, callback_data: str) -> str:
        if ":" not in callback_data:
            return "Unknown action"
        action, target = callback_data.split(":", 1)

        if action == "approve":
            try:
                pos = self.engine.approve_signal(target)
                return f"Approved & opened {pos.symbol} @ {pos.entry_price}"
            except Exception as exc:
                self.send_message(f"⚠️ Could not approve `{target}`: {exc}")
                return f"Approve failed: {exc}"

        if action == "reject":
            ok = self.engine.reject_signal(target)
            msg = f"❌ Rejected signal `{target}`" if ok else f"Signal `{target}` already handled"
            self.send_message(msg)
            return msg

        if action == "close":
            try:
                pos = self.engine.close_position(target, reason="TELEGRAM_CLOSE")
                return f"Closed {pos.symbol} PnL {pos.realized_pnl_usdt:+.2f} USDT"
            except Exception as exc:
                self.send_message(f"⚠️ Could not close `{target}`: {exc}")
                return f"Close failed: {exc}"

        if action == "ctrl":
            if target == "pause":
                self.engine.set_paused(True)
                self.send_message("⏸️ Engine PAUSED via Telegram button.")
                return "Engine paused"
            if target == "resume":
                self.engine.set_paused(False)
                self.send_message("▶️ Engine RESUMED via Telegram button.")
                return "Engine resumed"
            if target == "kill":
                summary = self.engine.kill_switch()
                return f"Kill switch closed {len(summary['closed_positions'])} positions"

        return "Unhandled action"

    def process_update(self, update: Dict[str, Any]) -> Optional[str]:
        """Process a single Telegram getUpdates item with strict chat_id authorization."""
        if "update_id" in update:
            self.offset = int(update["update_id"]) + 1

        if "callback_query" in update:
            cq = update["callback_query"]
            sender_id = cq.get("message", {}).get("chat", {}).get("id") or cq.get("from", {}).get("id")
            if not self._is_authorized(sender_id):
                self.logger.warning("Unauthorized Telegram callback from chat_id=%s", sender_id)
                return None
            result_text = self.process_callback_data(str(cq.get("data", "")))
            self.answer_callback(str(cq.get("id", "")), result_text)
            return result_text

        if "message" in update:
            msg = update["message"]
            sender_id = msg.get("chat", {}).get("id")
            if not self._is_authorized(sender_id):
                self.logger.warning("Unauthorized Telegram message from chat_id=%s", sender_id)
                return None
            text = str(msg.get("text", ""))
            if text.startswith("/"):
                return self.process_command_text(text)

        return None

    def poll_once(self, timeout: int = 10) -> List[str]:
        """Fetch and handle pending updates via Telegram Long Polling."""
        if not self.enabled:
            return []
        params: Dict[str, Any] = {
            "timeout": timeout,
            "allowed_updates": ["message", "callback_query"],
        }
        if self.offset is not None:
            params["offset"] = self.offset

        results: List[str] = []
        try:
            resp = self._http_get(self._api_url("getUpdates"), params=params, timeout=timeout + 3)
            if resp.status_code == 200:
                data = resp.json()
                if data.get("ok"):
                    for upd in data.get("result", []):
                        res = self.process_update(upd)
                        if res:
                            results.append(res)
        except TimeoutError:
            pass
        except Exception as exc:
            if "timeout" not in str(exc).lower():
                self.logger.error("Telegram poll_once error: %s", exc)
        return results
