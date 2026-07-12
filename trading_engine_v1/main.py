import json
import os
import vectorbt as vbt
from modules.ingestion import DataCollector

def load_config(config_path="config.json"):
    with open(config_path, "r") as f:
        return json.load(f)

def run_simulation(data_df, config):
    print("\n--- เริ่มการทดสอบกลยุทธ์ RSI + EMA ---")
    print(f"วิเคราะห์ข้อมูล {len(data_df)} แท่งเทียนล่าสุด...")

    # Ensure timestamp is the index for vectorbt
    if 'timestamp' in data_df.columns:
        data_df = data_df.set_index('timestamp')

    price = data_df['close']
    
    # 2. คำนวณทางเทคนิค (จาก config)
    strat_cfg = config['strategy']
    ema_200 = vbt.MA.run(price, window=strat_cfg['ema_window'], ewm=True)
    rsi = vbt.RSI.run(price, window=strat_cfg['rsi_window'])

    # 3. กำหนดเงื่อนไขการเข้า-ออก
    entries = (price > ema_200.ma) & (rsi.rsi_below(strat_cfg['rsi_oversold']))
    exits = rsi.rsi_above(strat_cfg['rsi_overbought'])

    # 4. ทดสอบ 
    pf = vbt.Portfolio.from_signals(price, entries, exits, init_cash=10000, fees=0.001)
    
    # Extract readable stats for our specific output formatting
    stats = pf.stats()
    
    print("\n--- ผลสรุปประสิทธิภาพ (Performance Metrics) ---")
    try:
        # Some stats might not be available if no trades occurred
        total_return = stats['Total Return [%]']
        max_drawdown = stats['Max Drawdown [%]']
        win_rate = stats['Win Rate [%]']
        sharpe = stats['Sharpe Ratio']
        
        print(f"Total Return: {total_return:.2f}%")
        print(f"Max Drawdown: {max_drawdown:.2f}%")
        print(f"Win Rate: {win_rate:.1f}%")
        print(f"Sharpe Ratio: {sharpe:.2f}")
    except KeyError:
        print("Not enough data or trades to calculate full metrics.")
        print(stats)

def main():
    import datetime
    now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    print(f"[{now_str}] System Initializing...")
    print(f"[{now_str}] Mode: Backtesting")
    
    # Load settings
    config_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json")
    config = load_config(config_path)
    
    # Ingest Data
    collector = DataCollector(exchange_id=config['exchange']['id'])
    df = collector.fetch_historical_ohlcv(
        symbol=config['trading']['symbol'],
        timeframe=config['trading']['timeframe'],
        limit=config['trading']['limit']
    )
    
    if df is not None and not df.empty:
        run_simulation(df, config)
    else:
        print("[-] ไม่สามารถรันระบบต่อได้เนื่องจากโหลดข้อมูลไม่สำเร็จ")

if __name__ == "__main__":
    main()
