"""
Atomic Write Integrity Test
ทดสอบว่า save_state ใช้ atomic write (tmp → os.replace) ได้ผลจริง
โดยการวน save 2,000 ครั้ง แล้ว Kill Process กลางทาง
ตรวจสอบว่า state.json ยังอ่านได้และไม่ว่างเปล่า
"""

import pytest
import os
import sys
import json
import time
import multiprocessing


def _worker_loop_saves(state_file_path, iterations=2000):
    """
    Worker function สำหรับ child process
    วนบันทึก save_state ซ้ำหลายพันครั้ง
    ต้อง import ที่นี่เพราะ multiprocessing spawn ใหม่บน Windows
    """
    # Reconstruct path for child process
    parent_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    sys.path.insert(0, parent_dir)

    from modules.state import StateManager

    # สร้าง StateManager ที่ชี้ไปไฟล์ทดสอบ
    mgr = StateManager.__new__(StateManager)
    mgr.state_file = state_file_path
    mgr.state = {
        "is_in_position": False,
        "entry_price": 0.0,
        "highest_price": 0.0,
        "stop_loss_price": 0.0,
        "position_size": 0.0,
        "symbol": "",
        "last_signal_time": "",
        "paper_trading_balance": 0.0,
        "paper_trading_asset": 0.0
    }
    import logging
    mgr.logger = logging.getLogger('atomic_worker')

    for i in range(iterations):
        mgr.state["paper_trading_balance"] = float(i)
        mgr.save_state()
        time.sleep(0.0005)  # เพิ่มโอกาส kill ระหว่าง write


class TestAtomicWrite:
    """ทดสอบความทนทานของ Atomic Write"""

    def test_atomic_write_survive_kill(self, tmp_path):
        """
        วน save_state 2,000 ครั้ง แล้ว p.kill() (SIGKILL / TerminateProcess)
        ตรวจว่า JSON ยังอ่านได้ถูก format
        """
        state_path = str(tmp_path / "atomic_test_state.json")

        p = multiprocessing.Process(
            target=_worker_loop_saves,
            args=(state_path, 2000)
        )
        p.start()

        # ปล่อยให้ write สักพัก แล้ว HARD KILL
        time.sleep(1.5)  
        p.kill()  # ใช้ kill() ไม่ใช่ terminate() → ไม่มี graceful shutdown
        p.join()

        # ถ้าไฟล์ไม่ถูกสร้าง (kill เร็วเกินไป) ให้ pass ไปเลย
        if not os.path.exists(state_path):
            pytest.skip("Process ถูก kill ก่อน save ครั้งแรกจะเสร็จ")

        # Verify: JSON ต้องอ่านได้
        with open(state_path, 'r') as f:
            content = f.read()
        assert len(content) > 0, "ไฟล์ว่างเปล่า — atomic write ล้มเหลว"

        data = json.loads(content)  # ถ้า corrupt จะ raise JSONDecodeError
        assert "paper_trading_balance" in data

    def test_atomic_write_rapid_fire(self, tmp_path):
        """
        วน save_state 1,000 ครั้ง ปล่อยให้จบปกติ
        ตรวจว่าค่าสุดท้าย = 999 (0-indexed)
        """
        state_path = str(tmp_path / "rapid_test_state.json")

        p = multiprocessing.Process(
            target=_worker_loop_saves,
            args=(state_path, 1000)
        )
        p.start()
        p.join(timeout=30)  # รอจบปกติ สูงสุด 30 วินาที

        assert os.path.exists(state_path), "ไฟล์ไม่ถูกสร้าง"

        with open(state_path, 'r') as f:
            data = json.load(f)

        assert data["paper_trading_balance"] == 999.0, \
            f"ค่าสุดท้ายควรเป็น 999.0, ได้ {data['paper_trading_balance']}"

    def test_state_file_not_empty_after_kill(self, tmp_path):
        """
        หลัง kill ตรวจว่า file size > 0 bytes
        (กันกรณี os.replace ยังไม่ทันรัน แล้ว tmp ก็ถูก clean ไป)
        """
        state_path = str(tmp_path / "size_test_state.json")

        p = multiprocessing.Process(
            target=_worker_loop_saves,
            args=(state_path, 2000)
        )
        p.start()
        time.sleep(1.0)
        p.kill()
        p.join()

        if not os.path.exists(state_path):
            pytest.skip("Process ถูก kill ก่อนจะ save ทัน")

        file_size = os.path.getsize(state_path)
        assert file_size > 0, f"ไฟล์มีขนาด {file_size} bytes — ว่างเปล่า!"


if __name__ == "__main__":
    multiprocessing.freeze_support()  # จำเป็นสำหรับ Windows
    pytest.main([__file__, "-v"])
