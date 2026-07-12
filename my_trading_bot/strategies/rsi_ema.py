import vectorbt as vbt
import pandas as pd

def run_backtest():
    print("Downloading BTC-USD data from Yahoo Finance...")
    # 1. ดึงข้อมูลย้อนหลัง (ในที่นี้ขอใช้ข้อมูลตัวอย่างของ BTC/USD)
    price = vbt.YFData.download('BTC-USD', start='2023-01-01').get('Close')

    # 2. คำนวณทางเทคนิค
    print("Calculating technical indicators (EMA 200, RSI)...")
    # Exponential Moving Average (EMA) 200 วัน
    ema_200 = vbt.MA.run(price, window=200, ewm=True)
    # Relative Strength Index (RSI) 14 วัน
    rsi = vbt.RSI.run(price, window=14)

    # 3. กำหนดเงื่อนไขการเข้า-ออก (Logic)
    # ซื้อเมื่อ: ราคา > EMA 200 และ RSI ตัดขึ้นผ่าน 30
    entries = (price > ema_200.ma) & (rsi.rsi_below(30))
    # ขายเมื่อ: RSI ตัดขึ้นผ่าน 70 (Overbought)
    exits = rsi.rsi_above(70)

    # 4. เริ่มทำการจำลองการเทรด (Backtest)
    print("Simulating trading...")
    pf = vbt.Portfolio.from_signals(price, entries, exits, init_cash=10000, fees=0.001)

    # 5. แสดงผลลัพธ์
    print("\n=== Backtest Results ===")
    print(pf.stats())
    
    # Uncomment the line below if you want to see the charts visually
    # pf.plot().show()
    
    return pf

if __name__ == "__main__":
    run_backtest()
