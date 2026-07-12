try:
    import pandas_ta as ta
except ModuleNotFoundError:
    import pandas_ta_classic as ta
import pandas as pd
import logging


class SignalProcessor:
    def __init__(self, config=None):
        self.config = config or {}
        self.logger = logging.getLogger('trading_bot.processor')

    def calculate_rsi_ema(self, df):
        """
        คำนวณ Signal จากกลยุทธ์ RSI + EMA จาก DataFrame (OHLCV)
        Logic: 
        - BUY: ราคาปัจจุบัน > EMA_200 และ RSI_14 ตัดขึ้นจาก 30 (Oversold)
        - SELL: RSI_14 ตัดลงจาก 70 (Overbought)
        """
        strat_cfg = self.config.get('strategy', {
            "ema_window": 200,
            "ema_short_window": 9,  # เส้น EMA ระยะสั้นสำหรับ Trailing Stop
            "rsi_window": 14,
            "rsi_oversold": 30,
            "rsi_overbought": 70
        })
        
        # ตรวจสอบว่ามีข้อมูลเพียงพอสำหรับการคำนวณ EMA 200 หรือไม่
        if len(df) <= strat_cfg['ema_window']:
            self.logger.warning(f"⚠️ ข้อมูลไม่เพียงพอ ({len(df)} แท่ง) ต้องการอย่างน้อย {strat_cfg['ema_window']} แท่ง")
            return 'HOLD', None

        # คำนวณ Indicators
        df['EMA_200'] = ta.ema(df['close'], length=strat_cfg['ema_window'])
        df['EMA_SHORT'] = ta.ema(df['close'], length=strat_cfg.get('ema_short_window', 9))
        df['RSI_14'] = ta.rsi(df['close'], length=strat_cfg['rsi_window'])
        
        # ถอยหลัง 2 แท่งล่าสุดเพื่อดูการ "ตัดผ่าน" (Crossover)
        last_row = df.iloc[-1]
        prev_row = df.iloc[-2]
        
        # ป้องกันค่า NaN
        if pd.isna(last_row['EMA_200']) or pd.isna(last_row['RSI_14']):
            return 'HOLD', last_row['close']
            
        current_price = last_row['close']
        
        # 1. เงื่อนไข BUY
        # ราคาอยู่เหนือ EMA เส้น 200 (ขอบเขตขาขึ้น)
        uptrend = current_price > last_row['EMA_200']
        # RSI ทะลุ 30 ขึ้นมา (Oversold Bounce)
        rsi_bullish_cross = (prev_row['RSI_14'] < strat_cfg['rsi_oversold']) and (last_row['RSI_14'] >= strat_cfg['rsi_oversold'])
        
        if uptrend and rsi_bullish_cross:
            self.logger.info(f"📈 [SIGNAL] พบสัญญาณ BUY ที่ราคา {current_price:.2f} (RSI: {last_row['RSI_14']:.2f}, EMA: {last_row['EMA_200']:.2f})")
            return 'BUY', current_price

        # 2. เงื่อนไข SELL (Take Profit / Exit)
        # 2.1 ขายเมื่อ Overbought (RSI > 70)
        rsi_bearish_cross = (prev_row['RSI_14'] > strat_cfg['rsi_overbought']) and (last_row['RSI_14'] <= strat_cfg['rsi_overbought'])
        
        # 2.2 ขายเมื่อราคาหลุดแนวรับสั้น (Trailing Stop)
        # หากราคาปิดต่ำกว่าเส้น EMA ระยะสั้น (เช่น 9 หรือ 20) แบบชัดเจน (เทรนด์เริ่มพัง)
        trailing_stop_triggered = ('EMA_SHORT' in last_row) and (not pd.isna(last_row['EMA_SHORT'])) and (current_price < last_row['EMA_SHORT'])
        
        if rsi_bearish_cross:
            self.logger.info(f"📉 [SIGNAL] พบสัญญาณ SELL (Overbought Exit) ที่ราคา {current_price:.2f} (RSI: {last_row['RSI_14']:.2f})")
            return 'SELL', current_price
        elif trailing_stop_triggered:
             # หมายเหตุ: ในระบบจริง อาจส่ง Flag เพิ่มว่านี่คือ Trailing Stop เพื่อเก็บสถิติ
             # แต่ในโปรโตไทป์นี้ เราจะให้มันสั่งขายเหมือนกัน
             self.logger.info(f"🛡️ [SIGNAL] พบสัญญาณ SELL (Trailing Stop) ราคาหลุดเส้น EMA ที่ {last_row['EMA_SHORT']:.2f}")
             return 'SELL', current_price
            
        return 'HOLD', current_price

    def calculate_advanced_signals(self, df):
        """
        คำนวณ Signal ขั้นสูง (Mean Reversion + ATR)
        - ATR: ใช้ระบุความผันผวนสำหรับวาง Stop Loss และ Position Size
        - Bollinger Bands + RSI: หาราคาที่เบี่ยงเบนทางสถิติ (Oversold Extreme)
        """
        strat_cfg = self.config.get('strategy', {
            "rsi_window": 14,
            "bb_window": 20,
            "bb_std": 2.0,
            "atr_window": 14
        })

        if len(df) <= max(strat_cfg['bb_window'], strat_cfg['atr_window']):
            self.logger.warning(f"⚠️ ข้อมูลไม่เพียงพอสำหรับการคำนวณขั้นสูง (ต้องการอย่างน้อย {max(strat_cfg['bb_window'], strat_cfg['atr_window'])} แท่ง)")
            return 'HOLD', None, None

        # 1. คำนวณ ATR สำหรับจัดการความเสี่ยง
        df['ATR'] = ta.atr(df['high'], df['low'], df['close'], length=strat_cfg['atr_window'])
        
        # 2. คำนวณ Bollinger Bands
        bb_df = ta.bbands(df['close'], length=strat_cfg['bb_window'], std=strat_cfg['bb_std'])
        # bbands returns multiple columns, e.g., BBL_20_2.0, BBM_20_2.0, BBU_20_2.0
        # Check if the dataframe is properly returned before concatenating
        if bb_df is not None:
             df = pd.concat([df, bb_df], axis=1)
        
        df['RSI_14'] = ta.rsi(df['close'], length=strat_cfg.get('rsi_window', 14))

        last_row = df.iloc[-1]
        prev_row = df.iloc[-2]
        
        if pd.isna(last_row['ATR']) or pd.isna(last_row['RSI_14']):
             return 'HOLD', last_row['close'], None

        current_price = last_row['close']
        
        # หา Column ชื่อ Lower Band อย่างปลอดภัย
        bbl_col = [col for col in df.columns if col.startswith('BBL_')]
        bbu_col = [col for col in df.columns if col.startswith('BBU_')]
        
        if not bbl_col or not bbu_col:
            # ถ้าคำนวณ BB ไม่ผ่าน ให้ข้ามการเทรดตาข่ายล่างไป
            return 'HOLD', current_price, last_row['ATR']

        lower_band = last_row[bbl_col[0]]
        upper_band = last_row[bbu_col[0]]

        # 3. Logic BUY: ซื้อเมื่อราคาหลุดขอบล่าง (Lower Band) และ RSI ต่ำกว่า 30 (Oversold Extreme)
        # นี่คือความเบี่ยงเบนทางสถิติที่ 95% Confidence Interval (2 StdDev)
        buy_signal = (current_price < lower_band) and (last_row['RSI_14'] < 30)

        # 4. Logic SELL: ขายเมื่อราคาขึ้นไปแตะขอบบน (Upper Band) หรือ RSI > 70
        sell_signal = (current_price > upper_band) or (last_row['RSI_14'] > 70)

        if buy_signal:
             self.logger.info(f"📈 [ADVANCED SIGNAL] BUY (Mean Reversion) ที่ {current_price:.2f} (BB_Lower: {lower_band:.2f}, RSI: {last_row['RSI_14']:.2f})")
             return 'BUY', current_price, last_row['ATR']
        elif sell_signal:
             self.logger.info(f"📉 [ADVANCED SIGNAL] SELL (Mean Reversion / TP) ที่ {current_price:.2f} (BB_Upper: {upper_band:.2f}, RSI: {last_row['RSI_14']:.2f})")
             return 'SELL', current_price, last_row['ATR']

        return 'HOLD', current_price, last_row['ATR']
