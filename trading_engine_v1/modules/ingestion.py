import ccxt
import pandas as pd
import os
from datetime import datetime

class DataCollector:
    def __init__(self, exchange_id='binance'):
        # สร้าง Connection กับ Exchange
        self.exchange = getattr(ccxt, exchange_id)()
        # Ensure data directory exists
        self.data_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'data')
        if not os.path.exists(self.data_dir):
            os.makedirs(self.data_dir)
        
    def fetch_historical_ohlcv(self, symbol='BTC/USDT', timeframe='1h', limit=500):
        print(f"[*] กำลังดึงข้อมูล {symbol} ({timeframe}) จาก {self.exchange.id}...")
        
        try:
            # ดึงข้อมูล Open, High, Low, Close, Volume
            ohlcv = self.exchange.fetch_ohlcv(symbol, timeframe=timeframe, limit=limit)
            
            # แปลงเป็น DataFrame เพื่อการจัดการที่ง่ายขึ้น
            df = pd.DataFrame(ohlcv, columns=['timestamp', 'open', 'high', 'low', 'close', 'volume'])
            
            # แปลง timestamp ให้เป็นรูปแบบ datetime เพื่อให้อ่านง่าย
            df['timestamp'] = pd.to_datetime(df['timestamp'], unit='ms')
            
            # บันทึกลงในโฟลเดอร์ data/
            filename = f"{symbol.replace('/', '_')}_{timeframe}.csv"
            file_path = os.path.join(self.data_dir, filename)
            df.to_csv(file_path, index=False)
            
            print(f"[+] บันทึกข้อมูลสำเร็จ: {file_path}")
            return df
            
        except ccxt.NetworkError as e:
            print(f"[-] Network Error: {e}")
        except ccxt.ExchangeError as e:
            print(f"[-] Exchange Error: {e}")
        except Exception as e:
            print(f"[-] Unexpected Error: {e}")
            
        return None

# --- ตัวอย่างการรันเฉพาะส่วน ---
if __name__ == "__main__":
    collector = DataCollector()
    collector.fetch_historical_ohlcv()
