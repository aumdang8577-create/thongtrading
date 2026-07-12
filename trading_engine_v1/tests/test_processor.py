"""
Processor Isolated Test — ทดสอบ SignalProcessor แยกจากระบบจริง
ใช้ Dummy Data + Mock เพื่อให้แต่ละ test case ควบคุม input/output ได้ 100%
"""

import pytest
import pandas as pd
import numpy as np
from unittest.mock import patch
from modules.processor import SignalProcessor

try:
    import pandas_ta
    TA_MODULE = 'pandas_ta'
except ModuleNotFoundError:
    import pandas_ta_classic
    TA_MODULE = 'pandas_ta_classic'



# ==================== Helper ====================

def make_dummy_ohlcv(n=250, base_close=50.0):
    """สร้าง DataFrame OHLCV จำลอง n แท่ง"""
    close = np.full(n, base_close)
    return pd.DataFrame({
        "open": close * 0.99,
        "high": close * 1.02,
        "low": close * 0.98,
        "close": close.copy(),
        "volume": np.full(n, 1000.0)
    })


# ==================== RSI + EMA Strategy ====================

class TestRsiEmaStrategy:
    """ทดสอบ calculate_rsi_ema — กลยุทธ์หลัก"""

    def test_buy_signal_ema_rsi(self):
        """
        เงื่อนไข BUY: ราคา > EMA_200 และ RSI ตัดขึ้นจากต่ำกว่า 30
        สร้าง Dummy 250 แท่ง, mock EMA=50, ราคาล่าสุด=60 (>EMA),
        RSI: prev=25 (<30), last=35 (>=30) → ต้องคืน 'BUY'
        """
        processor = SignalProcessor()
        df = make_dummy_ohlcv(250, base_close=50.0)
        df.loc[249, 'close'] = 60.0  # ราคาล่าสุดสูงกว่า EMA

        with patch(f'{TA_MODULE}.ema') as mock_ema, patch(f'{TA_MODULE}.rsi') as mock_rsi:
            mock_ema.return_value = pd.Series([50.0] * 250)
            rsi_vals = [50.0] * 248 + [25.0, 35.0]  # cross 30 ขึ้น
            mock_rsi.return_value = pd.Series(rsi_vals)

            signal, price = processor.calculate_rsi_ema(df)

        assert signal == 'BUY', f"Expected BUY, got {signal}"
        assert price == 60.0

    def test_sell_signal_overbought(self):
        """
        เงื่อนไข SELL (Overbought): RSI ตัดลงจากเหนือ 70
        RSI: prev=75 (>70), last=65 (<=70) → ต้องคืน 'SELL'
        """
        processor = SignalProcessor()
        df = make_dummy_ohlcv(250, base_close=50.0)

        with patch(f'{TA_MODULE}.ema') as mock_ema, patch(f'{TA_MODULE}.rsi') as mock_rsi:
            mock_ema.return_value = pd.Series([50.0] * 250)
            rsi_vals = [50.0] * 248 + [75.0, 65.0]  # cross 70 ลง
            mock_rsi.return_value = pd.Series(rsi_vals)

            signal, price = processor.calculate_rsi_ema(df)

        assert signal == 'SELL', f"Expected SELL, got {signal}"

    def test_sell_signal_trailing_stop_ema(self):
        """
        เงื่อนไข SELL (Trailing Stop): ราคาหลุดต่ำกว่า EMA_SHORT (เส้นสั้น)
        ราคาปิด=40, EMA_SHORT=45 → ราคา < EMA_SHORT → ต้องคืน 'SELL'
        (ไม่ trigger RSI overbought เพื่อให้ชัดว่าเป็น trailing stop)
        """
        processor = SignalProcessor()
        df = make_dummy_ohlcv(250, base_close=50.0)
        df.loc[249, 'close'] = 40.0  # ต่ำกว่า EMA_SHORT

        with patch(f'{TA_MODULE}.ema') as mock_ema, patch(f'{TA_MODULE}.rsi') as mock_rsi:
            # mock_ema ถูกเรียก 2 ครั้ง: EMA_200 แล้ว EMA_SHORT
            ema_long = pd.Series([50.0] * 250)   # ราคา 40 < EMA_200 50 → ไม่ใช่ uptrend
            ema_short = pd.Series([45.0] * 250)  # ราคา 40 < EMA_SHORT 45 → trigger
            mock_ema.side_effect = [ema_long, ema_short]

            rsi_vals = [50.0] * 250  # กลาง ๆ ไม่ trigger buy/sell RSI
            mock_rsi.return_value = pd.Series(rsi_vals)

            signal, price = processor.calculate_rsi_ema(df)

        assert signal == 'SELL', f"Expected SELL (Trailing Stop), got {signal}"

    def test_hold_signal_no_conditions_met(self):
        """
        ไม่เข้าเงื่อนไขใดเลย → ต้องคืน 'HOLD'
        ราคา > EMA (uptrend) แต่ RSI ไม่ได้ cross 30 ขึ้น และไม่ได้ cross 70 ลง
        """
        processor = SignalProcessor()
        df = make_dummy_ohlcv(250, base_close=50.0)
        df.loc[249, 'close'] = 55.0

        with patch(f'{TA_MODULE}.ema') as mock_ema, patch(f'{TA_MODULE}.rsi') as mock_rsi:
            mock_ema.return_value = pd.Series([50.0] * 250)
            rsi_vals = [50.0] * 250  # อยู่กลางๆ ตลอด
            mock_rsi.return_value = pd.Series(rsi_vals)

            signal, price = processor.calculate_rsi_ema(df)

        assert signal == 'HOLD', f"Expected HOLD, got {signal}"

    def test_insufficient_data_returns_hold(self):
        """
        DataFrame < 200 แท่ง → ข้อมูลไม่พอคำนวณ EMA_200
        ต้องคืน ('HOLD', None) โดยไม่ error
        """
        processor = SignalProcessor()
        df = make_dummy_ohlcv(100)  # แค่ 100 แท่ง

        signal, price = processor.calculate_rsi_ema(df)

        assert signal == 'HOLD'
        assert price is None


# ==================== Advanced (Mean Reversion + ATR) ====================

class TestAdvancedSignals:
    """ทดสอบ calculate_advanced_signals — Bollinger Bands + RSI + ATR"""

    def test_advanced_buy_mean_reversion(self):
        """
        BUY: ราคา < BB Lower Band (40) + RSI < 30 (25.0)
        ต้องคืน ('BUY', price, atr)
        """
        processor = SignalProcessor()
        df = make_dummy_ohlcv(50, base_close=50.0)
        df['high'] = df['close'] * 1.02
        df['low'] = df['close'] * 0.98
        df.loc[49, 'close'] = 35.0  # < lower band 40

        with patch(f'{TA_MODULE}.atr') as mock_atr, \
             patch(f'{TA_MODULE}.bbands') as mock_bb, \
             patch(f'{TA_MODULE}.rsi') as mock_rsi:

            mock_atr.return_value = pd.Series([2.0] * 50)
            mock_bb.return_value = pd.DataFrame({
                'BBL_20_2.0': [40.0] * 50,
                'BBM_20_2.0': [50.0] * 50,
                'BBU_20_2.0': [60.0] * 50,
            })
            rsi_vals = [50.0] * 49 + [25.0]
            mock_rsi.return_value = pd.Series(rsi_vals)

            signal, price, atr = processor.calculate_advanced_signals(df)

        assert signal == 'BUY', f"Expected BUY, got {signal}"
        assert price == 35.0
        assert atr == 2.0

    def test_advanced_sell_overbought(self):
        """
        SELL: RSI > 70 (75.0) หรือ ราคา > BB Upper Band
        ใช้ RSI > 70 เพื่อ trigger → ต้องคืน 'SELL'
        """
        processor = SignalProcessor()
        df = make_dummy_ohlcv(50, base_close=50.0)
        df['high'] = df['close'] * 1.02
        df['low'] = df['close'] * 0.98
        df.loc[49, 'close'] = 55.0  # อยู่ระหว่าง bands

        with patch(f'{TA_MODULE}.atr') as mock_atr, \
             patch(f'{TA_MODULE}.bbands') as mock_bb, \
             patch(f'{TA_MODULE}.rsi') as mock_rsi:

            mock_atr.return_value = pd.Series([2.0] * 50)
            mock_bb.return_value = pd.DataFrame({
                'BBL_20_2.0': [40.0] * 50,
                'BBM_20_2.0': [50.0] * 50,
                'BBU_20_2.0': [60.0] * 50,
            })
            rsi_vals = [50.0] * 49 + [75.0]  # Overbought
            mock_rsi.return_value = pd.Series(rsi_vals)

            signal, price, atr = processor.calculate_advanced_signals(df)

        assert signal == 'SELL', f"Expected SELL, got {signal}"
        assert price == 55.0


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
