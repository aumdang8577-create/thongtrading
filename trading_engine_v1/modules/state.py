import json
import os
import logging

class StateManager:
    def __init__(self, state_file="state.json"):
        # หา Path ที่แท้จริงของโฟลเดอร์รันโปรเจกต์
        base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        self.state_file = os.path.join(base_dir, state_file)
        self.logger = logging.getLogger('trading_bot.state')
        self.state = self._load_state()

    def _load_state(self):
        """โหลดสถานะจากไฟล์ JSON"""
        default_state = {
            "is_in_position": False,
            "entry_price": 0.0,
            "highest_price": 0.0,
            "stop_loss_price": 0.0,
            "position_size": 0.0,
            "symbol": "",
            "last_signal_time": "",
            "paper_trading_balance": 1000.0, # จำลองทุนเริ่มต้น 1000 USDT
            "paper_trading_asset": 0.0       # จำนวนเหรียญที่ถืออยู่
        }
        
        if os.path.exists(self.state_file):
            try:
                with open(self.state_file, 'r') as f:
                    data = json.load(f)
                    # Merge default with loaded data to ensure all keys exist
                    return {**default_state, **data}
            except Exception as e:
                self.logger.error(f"❌ ไม่สามารถโหลด State ได้ ({e}) จะใช้ค่า Default")
                
        return default_state

    def save_state(self):
        """บันทึกสถานะลงไฟล์ JSON (Atomic Write)"""
        tmp_file = self.state_file + ".tmp"
        try:
            with open(tmp_file, 'w') as f:
                json.dump(self.state, f, indent=4)
                f.flush()
                # ตรวจสอบระบบปฏิบัติการก่อนใช้ fsync (Windows ใช้ได้ปกติ)
                os.fsync(f.fileno())
            os.replace(tmp_file, self.state_file)
        except Exception as e:
            self.logger.error(f"❌ ไม่สามารถบันทึก State ได้: {e}")
        finally:
            # ลบไฟล์ tmp ทิ้งเสมอหากมีหลงเหลืออยู่
            if os.path.exists(tmp_file):
                try:
                    os.remove(tmp_file)
                except OSError:
                    pass

    def log_transaction(self, action, symbol, price, quantity, pnl="-", state_after="", reason="System"):
        """บันทึกประวัติการเทรดเป็น CSV"""
        try:
            from datetime import datetime
            import csv
            log_file = os.path.join(os.path.dirname(self.state_file), "transaction_log.csv")
            file_exists = os.path.isfile(log_file)
            
            with open(log_file, 'a', newline='') as f:
                writer = csv.writer(f)
                if not file_exists:
                    writer.writerow(["Timestamp", "Action", "Symbol", "Price", "Quantity", "PnL (%)", "Final_State", "Reason"])
                
                now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                writer.writerow([now, action, symbol, price, quantity, pnl, state_after, reason])
        except Exception as e:
            self.logger.error(f"❌ ไม่สามารถบันทึก Transaction Log ได้: {e}")

    def validate_paper_trading_state(self, current_price, notifier=None):
        """Logical Consistency Check"""
        is_holding = self.get("is_in_position", False)
        entry_price = self.get("entry_price", 0.0)
        size = self.get("position_size", 0.0)
        paper_bal = self.get("paper_trading_balance", 0.0)
        paper_asset = self.get("paper_trading_asset", 0.0)
        
        if is_holding and (entry_price <= 0 or size <= 0):
            msg = f"⚠️ [STATE DESYNC] Logical Error! is_holding=True แต่ Entry={entry_price}, Size={size}"
            self.logger.error(msg)
            if notifier: notifier.send_message(msg)
            return False
            
        total_value = paper_bal + (paper_asset * current_price)
        if total_value < 0 or total_value > 1000000:
            msg = f"⚠️ [STATE DESYNC] Portfolio Value ผิดปกติ! Total={total_value:.2f}"
            self.logger.error(msg)
            if notifier: notifier.send_message(msg)
            return False
            
        return True

    def update_position(self, is_in_position, **kwargs):
        """อัปเดตสถานะการถือครองและพารามิเตอร์อื่นๆ ที่เกี่ยวข้อง"""
        self.state["is_in_position"] = is_in_position
        for key, value in kwargs.items():
            self.state[key] = value
        self.save_state()
        
    def get(self, key, default=None):
        """ดึงค่า State"""
        return self.state.get(key, default)
        
    def set(self, key, value):
        """ตั้งค่า State ทั่วไป"""
        self.state[key] = value
        self.save_state()
