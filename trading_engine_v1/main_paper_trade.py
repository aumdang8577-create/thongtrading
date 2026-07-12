import time
import os
import json
from datetime import datetime
import traceback

from modules import DataCollector, TradeExecutor, SignalProcessor, TelegramNotifier, StateManager
from utils.logger import setup_logger # ใช้ของเดิม

def load_config(config_path="config.json"):
    with open(config_path, "r") as f:
        return json.load(f)

def run_paper_trading():
    logger = setup_logger("paper_trading")
    base_dir = os.path.dirname(os.path.abspath(__file__))
    config_path = os.path.join(base_dir, "config.json")
    
    # 1. โหลด Config & Setup
    config = load_config(config_path)
    state_mgr = StateManager(state_file="state_test.json")
    
    symbol = config['trading']['symbol']
    timeframe = config['trading']['timeframe']
    
    # 2. ทำการ Init ระบบย่อยทั้งหมด
    collector = DataCollector(exchange_id=config['exchange']['id'])
    processor = SignalProcessor(config=config)
    executor = TradeExecutor(exchange_connection=collector.exchange, config=config, state_manager=state_mgr)
    
    # ตั้งแจ้งเตือน (ต้องใส่ Token ใน config ถ้าระบุ, แต่ถ้าไม่มีระบบจะใช้เป็น Mock Notifier)
    tg_token = config.get("telegram", {}).get("bot_token", None)
    tg_chat_id = config.get("telegram", {}).get("chat_id", None)
    notifier = TelegramNotifier(bot_token=tg_token, chat_id=tg_chat_id)
    
    # ดึงค่า Notifier Logger ออกมาให้ทำงานร่วมกัน
    notifier.logger = logger
    executor.logger = logger
    processor.logger = logger
    
    msg = f"🚀 Bot Started: Running in **Simulated (Paper Trading)** Mode for {symbol}"
    logger.info(msg)
    notifier.send_message(msg)

    # State Variables (Runtime)
    bot_paused = False
    api_error_count = 0
    trade_timestamps = []

    # วงล้อการทำงาน (Infinite Loop)
    while True:
        try:
            logger.info(f"--- [TICK] กำลังตรวจสอบตลาด {symbol} ---")
            
            # --- PHASE 1: INGESTION WITH EXPONENTIAL BACKOFF (ดึงข้อมูล) ---
            df = None
            max_retries = 3
            backoff_factor = 2
            
            for attempt in range(max_retries):
                df = collector.fetch_historical_ohlcv(symbol=symbol, timeframe=timeframe, limit=250)
                if df is not None and not df.empty:
                    api_error_count = 0 # รีเซ็ตเมื่อข้อมูลมาปกติ
                    break
                    
                wait_time = backoff_factor ** attempt
                logger.warning(f"⚠️ [API] ดึงข้อมูลไม่สำเร็จ (Attempt {attempt+1}/{max_retries}). รอ {wait_time} วินาทีเพื่อลองใหม่...")
                time.sleep(wait_time)
            
            if df is None or df.empty:
                api_error_count += 1
                logger.error(f"🛑 [API] ล้มเหลวในการดึงข้อมูลครบทุกครั้ง (Failed {api_error_count} times in a row)")
                
                if api_error_count >= 3:
                    notifier.send_message(f"🚨 **Exchange API Offline**\nขาดการติดต่อกับระบบ ({api_error_count} ครั้งรวด) บอทกำลังรอการเชื่อมต่อ...")
                else:
                    notifier.send_message("⚠️ **API/Network Issue**\nระบบดึงข้อมูลจาก Exchange ล้มเหลว (Retried 3 times)")
                    
                time.sleep(60)
                continue
                
            # --- PHASE 2: PROCESSING (คำนวณ Signal) ---
            # สลับมาใช้ Advanced Signal (Bollinger Bands + RSI Extremes + ATR)
            signal, current_price, atr_value = processor.calculate_advanced_signals(df)
            
            # --- PHASE 2.5: VALIDATION & TELEGRAM COMMANDS ---
            # Logical Consistency Check (Portfolio Bounds, Inventory)
            if not state_mgr.validate_paper_trading_state(current_price, notifier):
                logger.critical("🛑 [FATAL] State Desynchronization Detected! Haulting systems.")
                break
                
            command = notifier.check_for_commands()
            if command == "STATUS":
                is_hold = state_mgr.get("is_in_position", False)
                paper_bal = state_mgr.get("paper_trading_balance", 0.0)
                paper_asset = state_mgr.get("paper_trading_asset", 0.0)
                total_val = paper_bal + (paper_asset * current_price)
                
                current_t = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                status_icon = "HOLDING 🟢" if is_hold else "WAITING ⚪"
                mode_str = "PAUSED ⏸️" if bot_paused else "RUNNING ▶️"
                
                status_msg = f"📊 **Bot Status Report (Simulated)**\n"
                status_msg += f"Current Time: {current_t}\n"
                status_msg += f"System Mode: Paper Trading 🧪\n"
                status_msg += f"Status: {status_icon}\n\n"
                
                status_msg += f"Asset: {symbol}\n"

                if is_hold:
                    entry = state_mgr.get("entry_price", 0.0)
                    sz = state_mgr.get("position_size", 0.0)
                    sl = state_mgr.get("stop_loss_price", 0.0)
                    hp = state_mgr.get("highest_price", 0.0)
                    pnl_pc = ((current_price - entry) / entry) * 100 if entry > 0 else 0
                    pnl_usd = (current_price - entry) * sz
                    sl_dist = ((current_price - sl) / current_price) * 100 if current_price > 0 else 0
                    
                    status_msg += f"Entry Price: ${entry:,.2f}\n"
                    status_msg += f"Current Price: ${current_price:,.2f}\n"
                    pnl_sign = "+" if pnl_pc >= 0 else ""
                    status_msg += f"Unrealized PnL: {pnl_sign}{pnl_pc:.2f}% ({pnl_sign}${pnl_usd:,.2f})\n\n"
                    
                    status_msg += f"Risk Management:\n"
                    status_msg += f"Highest Price Seen: ${hp:,.2f}\n"
                    status_msg += f"Trailing SL: ${sl:,.2f} 🛡️\n"
                    status_msg += f"Distance to SL: -{sl_dist:.2f}%\n\n"
                else:
                    status_msg += f"Current Price: ${current_price:,.2f}\n"
                    status_msg += f"Unrealized PnL: 0.00% ($0.00)\n\n"
                    
                status_msg += f"Portfolio Summary:\n"
                status_msg += f"Total Equity: ${total_val:,.2f}\n"
                
                initial_capital = config.get('trading', {}).get('paper_initial_balance', 1000.0)
                drawdown = ((total_val - initial_capital) / initial_capital) * 100
                status_msg += f"Max Drawdown: {drawdown:.2f}%\n\n"
                
                if bot_paused:
                    status_msg += f"Bot is currently {mode_str}. Type /resume to continue.\n"
                else:
                    status_msg += f"Type /pause to halt logic or /help for more commands."

                notifier.send_message(status_msg)
            elif command == "PAUSE":
                bot_paused = True
                notifier.send_message("⏸️ **Bot Paused**\nระบบหยุดการจำลองเทรดชั่วคราวแล้ว พิมพ์ `/resume` เพื่อทำงานต่อ")
            elif command == "RESUME":
                bot_paused = False
                notifier.send_message("▶️ **Bot Resumed**\nระบบกลับมาทำงานตาม Logic ตามปกติ")
            elif command == "HELP":
                notifier.send_message("🤖 **Bot Commands**\n`/status` - ดูยอดและพอร์ตปัจจุบัน\n`/pause` - หยุดบอทชั่วคราว (Emergency Stop)\n`/resume` - ให้บอททำงานต่อ\n`/help` - ดูคำสั่งทั้งหมด")

            if bot_paused:
                logger.info("⏸️ บอทอยู่ในโหมด PAUSE โดนระงับการเทรดชั่วคราว...")
                time.sleep(30)
                continue

            # เช็ค State ปัจจุบันว่าถือของอยู่ไหม
            is_in_position = state_mgr.get("is_in_position", False)
            exit_reason = "Signal_SELL"
            
            # --- NEW: ตรวจสอบ Trailing Stop ทันทีเมื่อถือของอยู่
            if is_in_position:
                is_trailing_stop_hit = executor.update_trailing_stop(current_price, atr_value=atr_value)
                if is_trailing_stop_hit:
                    logger.warning("📉 บังคับออกไม้ (Force Exit) เนื่องจากโดน Trailing Stop!")
                    signal = 'SELL'
                    exit_reason = "Trailing_Stop_Triggered"
            
            # --- PHASE 3: EXECUTION (ตัดสินใจเทรด) ---
            if signal == 'BUY' and not is_in_position:
                logger.info(f"🔥 เงื่อนไข BUY เข้าเป้า (ราคา: {current_price})")
                
                # 3.1 คำนวณความเสี่ยงด้วย Paper Trading Balance
                balance = state_mgr.get("paper_trading_balance", 1000.0)
                
                # --- Volatility-Adjusted Position Sizing ---
                # หากมีค่า ATR จากโมดูล Processor, ให้คำนวณ Position Sizing ตามความเสี่ยงแบบ Hedge Fund
                if atr_value and atr_value > 0:
                    # สมมติเรารับความเสี่ยงได้ 2% ของพอร์ต = จำนวนเงินที่ยอมเสียได้
                    risk_amount = balance * config['risk_management']['risk_per_trade']
                    # วาง Stop Loss ที่ 2x ATR
                    stop_loss_distance = atr_value * 2 
                    # จำนวนเหรียญที่ควรซื้อ = เงินที่ยอมเสียได้ / ระยะ Stop Loss
                    buy_amount = risk_amount / stop_loss_distance
                    invest_amt = buy_amount * current_price
                    initial_sl = current_price - stop_loss_distance
                    
                    # ป้องกันการซื้อเกินเงินต้น (แคปที่ 100% ของพอร์ต)
                    if invest_amt > balance:
                        invest_amt = balance
                        buy_amount = invest_amt / current_price
                        
                    logger.info(f"   => 🛡️ ATR-Based Sizing: ความผันผวน(ATR)={atr_value:.2f}, ยอมเสียได้={risk_amount:.2f} USDT")
                else:
                    # ถ้าไม่มี ATR ให้ใช้ Fixed Risk ธรรมดา
                    risk_pc = config['risk_management']['risk_per_trade']
                    invest_amt = balance * risk_pc
                    buy_amount = invest_amt / current_price
                    initial_sl = current_price * 0.98 # default 2%
                
                # 3.2 จำลองการเข้าซื้อ (Limit)
                logger.info(f"   => สมมติยิงออเดอร์ LIMIT ซื้อเข้าพอร์ต (ทุน: {invest_amt:.2f} USDT -> ตีเป็น {buy_amount:.6f} {symbol})")
                
                # 3.3 ซิมูเลตการเปลี่ยนมือสินทรัพย์บน Paper Trading
                state_mgr.set("paper_trading_balance", balance - invest_amt)
                state_mgr.set("paper_trading_asset", state_mgr.get("paper_trading_asset", 0) + buy_amount)
                
                # 3.4 ระบุสถานะว่า 'ถือของอยู่' (State Update พ่วง Initial Trailing Stop)
                state_mgr.update_position(
                    is_in_position=True, 
                    entry_price=current_price, 
                    position_size=buy_amount, 
                    symbol=symbol,
                    highest_price=current_price,
                    stop_loss_price=initial_sl
                )
                
                # เก็บ Timestamp เพื่อหา Max Trade Frequency
                current_t = time.time()
                trade_timestamps = [t for t in trade_timestamps if current_t - t < 60]
                trade_timestamps.append(current_t)
                
                # บันทึกประวัติ Forensic Audit
                state_mgr.log_transaction(
                    action="BUY", symbol=symbol, price=current_price, quantity=buy_amount, pnl="-", state_after="HOLDING", reason="Signal_BUY"
                )
                
                notifier.send_message(f"🟢 **SIGNAL BUY:** {symbol}\n- Price: {current_price:.2f}\n- Size: {buy_amount:.6f}\n- Value: {invest_amt:.2f} USDT")
                
                if len(trade_timestamps) > 10:
                    bot_paused = True
                    msg = "🚨 **MAX TRADE FREQUENCY EXCEEDED**\nบอทยิงออเดอร์ถี่เกินไป (10+ ครั้งใน 1 นาที) - ระบบเข้าสู่หมวด PAUSE อัตโนมัติ ป้องกัน Logic Error ล้างพอร์ต"
                    logger.critical(msg)
                    notifier.send_message(msg)
                
            elif signal == 'SELL' and is_in_position:
                logger.info(f"💦 เงื่อนไข SELL เข้าเป้า (ราคา: {current_price}) - เตรียมเทขายรวบยอด")
                
                # คำนวณกำไร/ขาดทุน
                entry_price = state_mgr.get("entry_price")
                size = state_mgr.get("position_size")
                revenue = size * current_price
                cost = size * entry_price
                profit_loss_usd = revenue - cost
                profit_loss_pc = (profit_loss_usd / cost) * 100
                
                # จำลองการขายคืน
                current_balance = state_mgr.get("paper_trading_balance", 0)
                state_mgr.set("paper_trading_balance", current_balance + revenue)
                state_mgr.set("paper_trading_asset", 0)
                
                # ล้าง State
                state_mgr.update_position(
                    is_in_position=False, 
                    entry_price=0.0, 
                    position_size=0.0, 
                    symbol="",
                    highest_price=0.0,
                    stop_loss_price=0.0
                )
                
                # เก็บ Timestamp เพื่อหา Max Trade Frequency
                current_t = time.time()
                trade_timestamps = [t for t in trade_timestamps if current_t - t < 60]
                trade_timestamps.append(current_t)
                
                # บันทึกประวัติ Forensic Audit
                state_mgr.log_transaction(
                    action="SELL", symbol=symbol, price=current_price, quantity=size, pnl=f"{profit_loss_pc:.2f}", state_after="IDLE", reason=exit_reason
                )
                
                icon = "💸" if profit_loss_usd > 0 else "🩸"
                result_msg = f"{icon} **SIGNAL SELL:** {symbol}\n- Exit Price: {current_price:.2f}\n- PnL: {profit_loss_usd:.2f} USDT ({profit_loss_pc:.2f}%)\n- Reason: {exit_reason}"
                notifier.send_message(result_msg)
                
                if len(trade_timestamps) > 10:
                    bot_paused = True
                    msg = "🚨 **MAX TRADE FREQUENCY EXCEEDED**\nบอทยิงออเดอร์ถี่เกินไป (10+ ครั้งใน 1 นาที) - ระบบเข้าสู่หมวด PAUSE อัตโนมัติ ป้องกัน Logic Error ล้างพอร์ต"
                    logger.critical(msg)
                    notifier.send_message(msg)
                
            else:
                # ถ้าเป็น HOLD หรือมีของอยู่แล้วแต่ signal เป็น BUY ซ้ำ
                status_text = "Holding Position" if is_in_position else "Waiting for Signal"
                logger.info(f"   => Signal: {signal} | State: {status_text} | รอตรวจสอบรอบถัดไป...")

            # --- PHASE 4: CHECK CIRCUIT BREAKER ---
            # Paper trading จำลองพอร์ตเริ่มที่ 1,000 USDT 
            current_portfolio_value = state_mgr.get("paper_trading_balance") + (state_mgr.get("paper_trading_asset", 0) * current_price)
            if executor.circuit_breaker(initial_portfolio_value=1000.0, current_portfolio_value=current_portfolio_value):
                notifier.send_message("🚨 **CIRCUIT BREAKER TRIGGERED!** 🚨\nระบบตัดวงจรเนื่องจาก Drawdown เกินกำหนด บอทจะหยุดทำงาน")
                break # หยุดลูป

            # นอนพักเพื่อรอโหลดรอบหน้า
            # จำลอง: เช็คทุกๆ 5 นาที 
            logger.info("💤 หลับพัก 60 วินาที...")
            time.sleep(60)

        except KeyboardInterrupt:
            logger.warning("🛑 ระบบโดนสั่งหยุดการทำงานจากภายนอก (Ctrl+C)")
            notifier.send_message("🛑 Bot Shutdown Manually")
            break
        except Exception as e:
            error_trace = traceback.format_exc()
            logger.error(f"⚠️ System Error (Unhandled): {e}\n{error_trace}")
            notifier.send_message(f"⚠️ **System Error!**\n`{str(e)}`")
            time.sleep(30) # ให้เวลาพักผ่อนหายใจก่อนเริ่มทำงานใหม่กรณี API มีปัญหา

if __name__ == "__main__":
    run_paper_trading()
