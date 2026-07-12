import sys
import os

# เพิ่ม path ให้ Python มองเห็นโฟลเดอร์หลัก
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from config import SYMBOL, TIMEFRAME
from strategies.rsi_ema import run_backtest
from utils.logger import setup_logger

logger = setup_logger()

def main():
    logger.info("=== Trading Bot Initialized ===")
    logger.info(f"Target Pair: {SYMBOL} | Timeframe: {TIMEFRAME}")
    logger.info("Running initial backtest strategy (EMA 200 + RSI)...")
    
    try:
        # ทดสอบรัน Backtest ก่อนนำไปใช้เชื่อมต่อระบบจริง
        run_backtest()
        logger.info("Backtest completed successfully.")
    except Exception as e:
        logger.error(f"Error occurred during backtest: {e}")

if __name__ == "__main__":
    main()
