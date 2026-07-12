import ccxt
import time
import json
import logging

class TradeExecutor:
    def __init__(self, exchange_connection, config=None, state_manager=None):
        """
        :param exchange_connection: ccxt exchange object (already authenticated)
        :param config: dict of config settings (จาก config.json)
        :param state_manager: instance of StateManager (สำหรับดึง/อัปเดตราคา Stop Loss อัตโนมัติ)
        """
        self.exchange = exchange_connection
        self.config = config or {}
        self.state = state_manager
        
        # ตลาด Spot Market (ความเสี่ยงต่ำกว่า Futures)
        self.is_spot = True
        self.logger = logging.getLogger('trading_bot.executor')
        
    def calculate_position_size(self, symbol, risk_pc=None, current_price=None):
        """
        คำนวณจำนวนที่ควรซื้อตามความเสี่ยงที่กำหนด (Fixed Percentage Risk)
        เช่น ใช้เงินเพียง 1-2% ของ Quote Balance (USDT) เพื่อซื้อ Base Asset (BTC)
        """
        if risk_pc is None:
            # ดึงค่าจาก config หากไม่ได้ระบุ
            risk_pc = self.config.get('risk_management', {}).get('risk_per_trade', 0.02)
            
        base, quote = symbol.split('/')
        try:
            # ดึงยอดเงินในบัญชี Spot
            balance = self.exchange.fetch_balance()
            quote_balance = balance['free'].get(quote, 0)
            
            # จำนวนเงินลงทุนในไม้ทึ่กำลังจะเข้า (เช่น 2% ของ USDT ที่มีอยู่)
            allocated_funds = quote_balance * risk_pc
            
            if current_price is None:
                ticker = self.exchange.fetch_ticker(symbol)
                current_price = ticker['last']
                
            # คำนวณปริมาณที่ควรซื้อ (Position Size)
            amount_to_buy = allocated_funds / current_price
            
            self.logger.info(f"💰 Balance: {quote_balance:.2f} {quote} | Allocated: {allocated_funds:.2f} {quote} ({risk_pc*100:.1f}%)")
            self.logger.info(f"📊 Position Size: {amount_to_buy:.6f} {base} @ {current_price}")
            
            return amount_to_buy, allocated_funds, current_price
            
        except Exception as e:
            self.logger.error(f"[Executor] ข้อผิดพลาดในการคำนวณ Position Size: {e}")
            return 0, 0, 0

    def open_position(self, symbol, side, amount, price=None, order_type='limit'):
        """ส่งคำสั่งเปิดสถานะซื้อหรือขาย (รองรับเฉพาะ Limit Order ป้องกัน Slippage)"""
        if order_type != 'limit':
            self.logger.warning("[Executor] คำเตือน: ระบบถูกออกแบบมาให้เน้นใช้ Limit Order เพื่อป้องกัน Slippage (เปลี่ยนกลับเป็น limit อัตโนมัติ)")
            order_type = 'limit'
            
        try:
            if price is None:
                ticker = self.exchange.fetch_ticker(symbol)
                # สำหรับ Limit Buy เราจะตั้งที่ฝั่ง Ask, ถ้า Limit Sell ไปตั้งฝั่ง Bid
                price = ticker['ask'] if side == 'buy' else ticker['bid']
                
            self.logger.info(f"🚀 เตรียมส่งคำสั่ง {side.upper()} {amount:.6f} {symbol}")
            self.logger.info(f"   => ประเภท: {order_type.upper()} | ราคา: {price:.2f}")
            
            # ----------------------------------------------------
            # !!! โค้ดยิงออเดอร์ของจริง (ให้ Uncomment ตอนจะเทรดจริง) !!!
            # order = self.exchange.create_order(symbol, order_type, side, amount, price)
            # return order
            # ----------------------------------------------------
            
            # (จำลองการทำงานตอนยังไม่ได้ใส่ API Key)
            self.logger.info(f"✅ [SIMULATED] คำสั่ง {side.upper()} สำเร็จ! ส่งเข้า Exchange เรียบร้อยแล้ว")
            
            return {
                "id": f"simulated_order_{int(time.time())}", 
                "symbol": symbol, 
                "side": side, 
                "amount": amount, 
                "price": price, 
                "status": "closed"
            }
            
        except ccxt.InsufficientFunds:
            self.logger.error(f"❌ [Executor] ยอดเงิน {symbol} ไม่พอสำหรับการเปิดสถานะ")
        except ccxt.NetworkError as e:
            self.logger.error(f"❌ [Executor] ปัญหาเครือข่าย อินเทอร์เน็ตหลุด/ช้า (Network Error): {e}")
            self.logger.info("[Executor] บอทจะพยายามลองส่งคำสั่งใหม่ในรอบถัดไป")
        except Exception as e:
            self.logger.error(f"❌ [Executor] Error ตอนส่งคำสั่ง {side.upper()}: {e}")
            
        return None

    def manage_risk(self, symbol, amount, entry_price, stop_loss_price, take_profit_price):
        """ตั้งค่า Stop Loss และ Take Profit ทันทีที่ Order แรกถูกยืนยัน"""
        self.logger.info(f"🛡️ ตั้งค่า Risk Management สำหรับ {symbol}:")
        self.logger.info(f"   - ต้นทุน (Entry): {entry_price:.2f}")
        self.logger.info(f"   - ตัดขาดทุน (SL): {stop_loss_price:.2f} (-{abs(entry_price-stop_loss_price)/entry_price*100:.2f}%)")
        self.logger.info(f"   - จุดทำกำไร (TP): {take_profit_price:.2f} (+{(take_profit_price-entry_price)/entry_price*100:.2f}%)")
        
        try:
            # การตั้ง SL/TP ใน Spot ของ ccxt มักจะต้องใช้ order_type = stop_loss_limit, take_profit_limit, OCO
            
            # ----------------------------------------------------
            # โค้ดส่ง Stop Loss (ตัวอย่างการทำงานบน Binance)
            # sl_params = {'stopPrice': stop_loss_price}
            # sl_order = self.exchange.create_order(symbol, 'stop_loss_limit', 'sell', amount, stop_loss_price * 0.999, sl_params)
            
            # โค้ดส่ง Take Profit
            # tp_order = self.exchange.create_order(symbol, 'limit', 'sell', amount, take_profit_price)
            # ----------------------------------------------------
            
            self.logger.info("✅ [SIMULATED] ติดตั้งตาข่ายนิรภัย (Hard Stop Loss & Take Profit Active!)")
            return True
            
        except Exception as e:
            self.logger.error(f"❌ [Executor] แจ้งเตือน: ไม่สามารถทำ Hard Stop Loss ได้! ต้องใช้โหมด Manual Exit: {e}")
            return False

    def update_trailing_stop(self, current_price, atr_value=None, trailing_percent=0.02):
        """
        [Chandelier Exit] อัปเดตจุดตัดขาดทุน (Trailing Stop Loss) แบบ Dynamic
        หากถือครองอยู่ ราคาขึ้น => จุด SL ขยับตาม
        ราคาลง => เกิดการชนจุด SL คืน True กลับไปให้ main loop เพื่อสั่งขาย
        """
        if not self.state:
            self.logger.error("❌ การเรียกใช้งาน Trailing Stop จำเป็นต้องใส่ state_manager เข้ามาตอน Init TradeExecutor")
            return False
            
        is_holding = self.state.get("is_in_position", False)
        if not is_holding:
            return False

        highest_price = self.state.get("highest_price", current_price)
        current_stop_loss = self.state.get("stop_loss_price", 0.0)

        # 1. ถ้าราคาวิ่งทำ All Time High ใหม่ในรอบการเทรดนี้ ให้ขยับ SL ตาม
        if current_price > highest_price:
            # ใช้ ATR (Chandelier) ถ้ามีให้ ไม่งั้นใช้ % ปกติ
            if atr_value and atr_value > 0:
                multiplier = 2.0 # 2x ATR ห่างจากจุดสูงสุด
                new_stop_loss = current_price - (atr_value * multiplier)
                log_cause = "ATR-Based"
            else:
                new_stop_loss = current_price * (1 - trailing_percent)
                log_cause = "Fixed %"
                
            # รับประกันว่า Stop Loss ราคาจะไม่มีวันลดต่ำลงจากเดิม
            updated_stop = max(current_stop_loss, new_stop_loss)
            
            self.state.update_position(
                is_in_position=True,
                highest_price=current_price,
                stop_loss_price=updated_stop
            )
            
            if updated_stop > current_stop_loss:
                self.logger.info(f"↗️ [TRAILING STOP] ดันเป้าตัดขาดทุนขึ้นเป็น {updated_stop:.2f} ({log_cause})")

        # 2. เช็คว่าราคาปัจจุบันร่วงลงมาชน SL หรือยัง?
        final_stop_loss = self.state.get("stop_loss_price", 0.0)
        if final_stop_loss > 0 and current_price <= final_stop_loss:
            self.logger.warning(f"💥 [TRAILING STOP TRIGGERED] ราคา {current_price:.2f} ทะลุแนวรับที่ {final_stop_loss:.2f} กลับตัวชัดเจน!")
            return True

        return False

    def circuit_breaker(self, initial_portfolio_value, current_portfolio_value):
        """หยุดการทำงานของบอททันทีหากพอร์ตลดลงเกินค่า Drawdown ที่ยอมรับได้ (Emergency Exit)"""
        max_drawdown = self.config.get('risk_management', {}).get('max_drawdown_limit', 0.20)
        
        current_drawdown = (initial_portfolio_value - current_portfolio_value) / initial_portfolio_value
        
        if current_drawdown >= max_drawdown:
            self.logger.critical("!!! 🚨 [EMERGENCY] CIRCUIT BREAKER TRIGGERED 🚨 !!!")
            self.logger.critical(f"พอร์ตติดลบไปแล้ว {current_drawdown*100:.2f}% (เกิน Limit {max_drawdown*100:.2f}%)")
            self.logger.critical("บอทเข้าสู่โหมด Safe Mode: ยกเลิกคำสั่งซื้อขายทั้งหมดและหยุดทำงาน")
            
            try:
                # Cancel All Orders เพื่อเซฟเงินสด
                # self.exchange.cancel_all_orders()
                self.logger.warning("=> [SIMULATED] ส่งคำสั่ง Cancel All Orders ไปที่ Exchange แล้ว")
            except Exception as e:
                self.logger.error(f"ไม่สามารถยกเลิกออเดอร์ได้: {e}")
                
            return True
            
        return False
