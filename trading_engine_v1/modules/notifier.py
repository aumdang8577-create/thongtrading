import requests
import logging

class TelegramNotifier:
    def __init__(self, bot_token=None, chat_id=None):
        """
        ระบบแจ้งเตือนผ่าน Telegram
        หากไม่ได้ระบุ Token และ Chat ID ระบบจะแค่ Print ลง Terminal ถือเป็น Mock Notifier
        """
        self.bot_token = bot_token
        self.chat_id = chat_id
        self.offset = None # สำหรับ Telegram Polling
        self.logger = logging.getLogger('trading_bot.notifier')
        
    def send_message(self, message):
        """ส่งข้อความทาง Telegram หรือ Print หากไม่มี Token"""
        
        # สลักข้อความลง Log เสมอ
        self.logger.info(f"📱 [NOTIFY] {message}")
        
        if not self.bot_token or not self.chat_id:
            return False
            
        try:
            url = f"https://api.telegram.org/bot{self.bot_token}/sendMessage"
            payload = {
                "chat_id": self.chat_id,
                "text": message,
                "parse_mode": "Markdown"
            }
            response = requests.post(url, json=payload, timeout=10)
            
            if response.status_code == 200:
                return True
            else:
                self.logger.error(f"❌ Telegram API Error: {response.text}")
                return False
                
        except Exception as e:
            self.logger.error(f"❌ ไม่สามารถส่งข้อความ Telegram ได้: {e}")
            return False

    def check_for_commands(self):
        """ตรวจสอบคำสั่งจากผู้ใช้งาน (เช่น /status) โหมด Long Polling"""
        if not self.bot_token or not self.chat_id:
            return None
            
        try:
            url = f"https://api.telegram.org/bot{self.bot_token}/getUpdates"
            params = {
                "timeout": 10, # Long Polling 10 วินาที
                "allowed_updates": ["message"]
            }
            if self.offset:
                params["offset"] = self.offset
                
            response = requests.get(url, params=params, timeout=12)
            
            if response.status_code == 200:
                data = response.json()
                if data.get("ok") and data.get("result"):
                    for update in data["result"]:
                        self.offset = update["update_id"] + 1
                        
                        message = update.get("message", {})
                        text = message.get("text", "")
                        sender_id = str(message.get("chat", {}).get("id", ""))
                        
                        # Security Guard: รับคำสั่งจากเจ้าของบอทเท่านั้น
                        if sender_id != str(self.chat_id):
                            self.logger.warning(f"⚠️ มีผู้บุกรุก (Chat ID: {sender_id}) พยายามสั่งบอท!")
                            continue
                            
                        cmd = text.strip().lower()
                        if cmd == "/status":
                            return "STATUS"
                        elif cmd == "/pause":
                            return "PAUSE"
                        elif cmd == "/resume":
                            return "RESUME"
                        elif cmd == "/help":
                            return "HELP"
        except requests.exceptions.ReadTimeout:
            # เป็นเรื่องปกติสำหรับ Long Polling
            pass
        except Exception as e:
            self.logger.error(f"❌ ไม่สามารถตรวจสอบคำสั่ง Telegram ได้: {e}")
            
        return None
