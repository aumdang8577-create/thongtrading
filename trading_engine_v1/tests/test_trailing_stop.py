"""
State & Trailing Stop Isolated Test
ทดสอบ StateManager + TradeExecutor.update_trailing_stop แยกจาก Exchange
ตรวจสอบว่า state.json ถูกอัปเดตถูกต้องตามคณิตศาสตร์
"""

import pytest
import os
from modules.state import StateManager
from modules.executor import TradeExecutor


# ==================== Fixtures ====================

@pytest.fixture
def state_env(tmp_path):
    """
    สร้าง StateManager + TradeExecutor ที่ใช้ไฟล์ temp
    เพื่อให้ไม่กระทบ state.json ของจริง
    """
    state_file = str(tmp_path / "test_state.json")
    state_mgr = StateManager.__new__(StateManager)
    state_mgr.state_file = state_file
    state_mgr.state = {
        "is_in_position": False,
        "entry_price": 0.0,
        "highest_price": 0.0,
        "stop_loss_price": 0.0,
        "position_size": 0.0,
        "symbol": "",
        "last_signal_time": "",
        "paper_trading_balance": 1000.0,
        "paper_trading_asset": 0.0
    }
    import logging
    state_mgr.logger = logging.getLogger('test_state')

    executor = TradeExecutor(exchange_connection=None, state_manager=state_mgr)
    return state_mgr, executor


def open_position(state_mgr, entry=100.0, sl=95.0):
    """จำลองการเปิดสถานะ"""
    state_mgr.update_position(
        is_in_position=True,
        symbol="BTC/USDT",
        position_size=1.0,
        entry_price=entry,
        highest_price=entry,
        stop_loss_price=sl
    )


# ==================== Tests ====================

class TestTrailingStopPercentBased:
    """ทดสอบ Trailing Stop แบบ Fixed Percentage (default 2%)"""

    def test_trailing_stop_moves_up(self, state_env):
        """
        ราคาขึ้น 100 → 110 → 120
        SL ต้องขยับขึ้นตาม:
          110 * 0.98 = 107.80
          120 * 0.98 = 117.60
        """
        state_mgr, executor = state_env
        open_position(state_mgr, entry=100.0, sl=95.0)

        # ราคาขึ้น 110
        triggered = executor.update_trailing_stop(current_price=110.0, trailing_percent=0.02)
        assert not triggered
        assert state_mgr.get("highest_price") == 110.0
        assert state_mgr.get("stop_loss_price") == pytest.approx(107.80)

        # ราคาขึ้นอีก 120
        triggered = executor.update_trailing_stop(current_price=120.0, trailing_percent=0.02)
        assert not triggered
        assert state_mgr.get("highest_price") == 120.0
        assert state_mgr.get("stop_loss_price") == pytest.approx(117.60)

    def test_trailing_stop_never_decreases(self, state_env):
        """
        ราคาขึ้น 110 แล้วลง 109 (ยังไม่ชน SL)
        SL ต้อง *ไม่* ลดลงจาก 107.80
        """
        state_mgr, executor = state_env
        open_position(state_mgr, entry=100.0, sl=95.0)

        # ขึ้นไป 110
        executor.update_trailing_stop(current_price=110.0, trailing_percent=0.02)
        sl_after_up = state_mgr.get("stop_loss_price")
        assert sl_after_up == pytest.approx(107.80)

        # ลงมา 109 (ไม่ชน SL ที่ 107.80)
        triggered = executor.update_trailing_stop(current_price=109.0, trailing_percent=0.02)
        assert not triggered
        sl_after_down = state_mgr.get("stop_loss_price")
        assert sl_after_down == sl_after_up, "Stop Loss ต้องไม่ลดลงเมื่อราคาย่อตัว"

    def test_trailing_stop_triggers(self, state_env):
        """
        ราคาขึ้น 110 → SL=107.80
        ราคาลง 107.0 (< 107.80) → ต้อง trigger = True
        """
        state_mgr, executor = state_env
        open_position(state_mgr, entry=100.0, sl=95.0)

        executor.update_trailing_stop(current_price=110.0, trailing_percent=0.02)
        triggered = executor.update_trailing_stop(current_price=107.0, trailing_percent=0.02)

        assert triggered is True, "SL ต้อง trigger เมื่อราคาหลุดลงไปต่ำกว่า stop_loss_price"


class TestTrailingStopATRBased:
    """ทดสอบ Trailing Stop แบบ ATR (Chandelier Exit)"""

    def test_trailing_stop_atr_based(self, state_env):
        """
        ATR-based: SL = highest_price - (ATR * 2.0)
        ราคาขึ้น 110, ATR=3.0 → SL = 110 - 6.0 = 104.0
        """
        state_mgr, executor = state_env
        open_position(state_mgr, entry=100.0, sl=95.0)

        triggered = executor.update_trailing_stop(
            current_price=110.0,
            atr_value=3.0,
            trailing_percent=0.02  # ถูก override โดย ATR
        )

        assert not triggered
        assert state_mgr.get("stop_loss_price") == pytest.approx(104.0)
        assert state_mgr.get("highest_price") == 110.0


class TestTrailingStopEdgeCases:
    """ทดสอบ Edge Cases"""

    def test_no_position_returns_false(self, state_env):
        """ไม่ถือครอง → update_trailing_stop ต้องคืน False ทันที"""
        state_mgr, executor = state_env
        # ไม่ได้ open_position → is_in_position = False

        triggered = executor.update_trailing_stop(current_price=100.0)
        assert triggered is False


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
