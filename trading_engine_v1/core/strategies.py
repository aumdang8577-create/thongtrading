"""Modular Multi-Timeframe (MTF) Spot Day-Trading Strategies + BTC Regime Filter."""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Type
import numpy as np
import pandas as pd

from .indicators import (
    align_closed_htf,
    atr,
    bollinger_bands,
    donchian_channels,
    ema,
    ensure_datetime_index,
    intraday_vwap,
    resample_ohlcv,
    rsi,
    volume_ratio,
)
from .models import RiskConfig, Side, SignalStatus, TradeSignal


class MarketRegimeFilter:
    """
    Evaluates BTC/USDT higher-timeframe health to guard altcoin Long entries.
    Blocks altcoin Longs when BTC is below its 1h EMA50 AND EMA200, or dropping
    sharply (>2.5% over the last 4 closed 1h bars).
    """

    def __init__(self, drop_threshold_pct: float = -0.025):
        self.drop_threshold_pct = drop_threshold_pct

    def build_regime_series(
        self, df_15m: pd.DataFrame, btc_df_1h: Optional[pd.DataFrame]
    ) -> pd.Series:
        """Return boolean Series aligned to `df_15m` (True = safe to long altcoins)."""
        if btc_df_1h is None or btc_df_1h.empty:
            return pd.Series(True, index=df_15m.index)

        btc = ensure_datetime_index(btc_df_1h)
        btc["ema50"] = ema(btc["close"], 50)
        btc["ema200"] = ema(btc["close"], 200)
        btc["ret_4h"] = btc["close"].pct_change(4)

        # Bullish or neutral constructive regime: above EMA50 OR above EMA200, and no sharp dump
        above_trend = (btc["close"] >= btc["ema50"]) | (btc["close"] >= btc["ema200"])
        no_dump = btc["ret_4h"].fillna(0.0) > self.drop_threshold_pct
        btc["regime_ok"] = (above_trend & no_dump).astype(float)

        aligned = align_closed_htf(
            df_base=df_15m,
            df_htf=btc,
            htf_minutes=60,
            prefix="btc",
            columns=("regime_ok",),
        )
        return aligned["btc_regime_ok"].fillna(1.0) >= 0.5

    def is_bullish_now(self, btc_df_1h: Optional[pd.DataFrame]) -> bool:
        if btc_df_1h is None or len(btc_df_1h) < 55:
            return True
        btc = ensure_datetime_index(btc_df_1h)
        ema50_val = ema(btc["close"], 50).iloc[-1]
        ema200_series = ema(btc["close"], 200)
        ema200_val = ema200_series.iloc[-1] if not pd.isna(ema200_series.iloc[-1]) else ema50_val
        last_close = float(btc["close"].iloc[-1])
        ret_4h = float(btc["close"].pct_change(4).iloc[-1])
        above_trend = (last_close >= float(ema50_val)) or (last_close >= float(ema200_val))
        no_dump = (not np.isnan(ret_4h)) and (ret_4h > self.drop_threshold_pct)
        return bool(above_trend and no_dump)


class BaseStrategy(ABC):
    name: str = "base"
    display_name: str = "Base Strategy"
    description: str = ""
    default_params: Dict[str, Any] = {}

    def __init__(self, params: Optional[Dict[str, Any]] = None):
        self.params = {**self.default_params, **(params or {})}

    def _prepare_mtf(
        self,
        df_15m: pd.DataFrame,
        df_1h: Optional[pd.DataFrame] = None,
        df_4h: Optional[pd.DataFrame] = None,
    ) -> pd.DataFrame:
        base = ensure_datetime_index(df_15m)
        htf_1h = ensure_datetime_index(df_1h) if df_1h is not None and not df_1h.empty else resample_ohlcv(base, "1h")
        htf_4h = ensure_datetime_index(df_4h) if df_4h is not None and not df_4h.empty else resample_ohlcv(base, "4h")

        # 1h trend indicators
        htf_1h["ema20"] = ema(htf_1h["close"], 20)
        htf_1h["ema50"] = ema(htf_1h["close"], 50)
        aligned_1h = align_closed_htf(
            base, htf_1h, htf_minutes=60, prefix="h1", columns=("close", "ema20", "ema50")
        )

        # 4h trend indicators
        htf_4h["ema50"] = ema(htf_4h["close"], 50)
        htf_4h["ema200"] = ema(htf_4h["close"], 200)
        aligned_4h = align_closed_htf(
            base, htf_4h, htf_minutes=240, prefix="h4", columns=("close", "ema50", "ema200")
        )

        return pd.concat([base, aligned_1h, aligned_4h], axis=1)

    @abstractmethod
    def generate_signals_df(
        self,
        symbol: str,
        df_15m: pd.DataFrame,
        df_1h: Optional[pd.DataFrame] = None,
        df_4h: Optional[pd.DataFrame] = None,
        btc_df_1h: Optional[pd.DataFrame] = None,
        risk_config: Optional[RiskConfig] = None,
    ) -> pd.DataFrame:
        """
        Return `df_15m` augmented with:
          - `signal` ('BUY', 'HOLD')
          - `stop_loss` (float)
          - `take_profit` (float)
          - `atr` (float)
          - `btc_regime_ok` (bool)
          - `confidence` (float)
          - `reason` (str)
        """

    def evaluate_latest(
        self,
        symbol: str,
        df_15m: pd.DataFrame,
        df_1h: Optional[pd.DataFrame] = None,
        df_4h: Optional[pd.DataFrame] = None,
        btc_df_1h: Optional[pd.DataFrame] = None,
        risk_config: Optional[RiskConfig] = None,
        signal_ttl_minutes: int = 15,
    ) -> Optional[TradeSignal]:
        """Evaluate the most recently closed candle and return a TradeSignal if BUY triggers."""
        cfg = risk_config or RiskConfig()
        enriched = self.generate_signals_df(
            symbol=symbol,
            df_15m=df_15m,
            df_1h=df_1h,
            df_4h=df_4h,
            btc_df_1h=btc_df_1h,
            risk_config=cfg,
        )
        if enriched.empty:
            return None

        last = enriched.iloc[-1]
        if last["signal"] != "BUY":
            return None

        entry = float(last["close"])
        sl = float(last["stop_loss"])
        tp = float(last["take_profit"])
        atr_val = float(last["atr"])
        if sl <= 0 or tp <= entry or sl >= entry or np.isnan(atr_val):
            return None

        # Compute net R:R after fees & slippage
        eff_entry = entry * (1.0 + cfg.slippage_rate)
        eff_sl = sl * (1.0 - cfg.slippage_rate)
        eff_tp = tp * (1.0 - cfg.slippage_rate)
        round_trip_fee = (eff_entry + eff_tp) * cfg.fee_rate
        net_reward = (eff_tp - eff_entry) - round_trip_fee
        net_risk = (eff_entry - eff_sl) + (eff_entry + eff_sl) * cfg.fee_rate
        rr = net_reward / net_risk if net_risk > 0 else 0.0

        now = datetime.now(timezone.utc)
        expires = (now + timedelta(minutes=signal_ttl_minutes)).isoformat()
        reasons = [r.strip() for r in str(last.get("reason", "")).split("|") if r.strip()]

        return TradeSignal(
            symbol=symbol,
            strategy_name=self.name,
            timeframe="15m",
            side=Side.BUY,
            entry_price=round(entry, 8),
            stop_loss=round(sl, 8),
            take_profit=round(tp, 8),
            atr=round(atr_val, 8),
            risk_reward_ratio=round(rr, 2),
            confidence=round(float(last.get("confidence", 0.7)), 2),
            reasons=reasons,
            btc_regime_ok=bool(last.get("btc_regime_ok", True)),
            status=SignalStatus.PENDING,
            created_at=now.isoformat(),
            expires_at=expires,
        )


class MTFTrendPullbackStrategy(BaseStrategy):
    """
    Strategy 1: Multi-Timeframe Trend Pullback (Spot Long).
    - Higher Timeframe: 1h EMA20 > EMA50 & 1h close > EMA50 (plus 4h close >= EMA50 when available)
    - Entry (15m): Pullback into EMA20 or intraday VWAP, bullish reclaim close above EMA20,
      RSI in healthy pullback range [35, 62] and rising, volume >= 1.1x 20-bar average.
    - Stop Loss: min(recent 6-bar swing low, entry - 1.5 * ATR), bounded to [0.6%, 4.0%] from entry.
    - Take Profit: entry + rr_target * risk_distance (default 2.4R gross so net R:R >= 2.0 after Spot fees).
    """

    name = "mtf_trend_pullback"
    display_name = "MTF Trend Pullback"
    description = "4h/1h uptrend + 15m pullback to EMA20/VWAP with bullish reclaim & volume confirmation."
    default_params = {
        "ema_fast": 20,
        "ema_slow": 50,
        "rsi_length": 14,
        "rsi_min": 35.0,
        "rsi_max": 62.0,
        "vol_mult": 1.1,
        "atr_length": 14,
        "sl_atr_mult": 1.5,
        "rr_target": 2.4,
        "min_sl_pct": 0.007,
        "max_sl_pct": 0.04,
    }

    def generate_signals_df(
        self,
        symbol: str,
        df_15m: pd.DataFrame,
        df_1h: Optional[pd.DataFrame] = None,
        df_4h: Optional[pd.DataFrame] = None,
        btc_df_1h: Optional[pd.DataFrame] = None,
        risk_config: Optional[RiskConfig] = None,
    ) -> pd.DataFrame:
        cfg = risk_config or RiskConfig()
        p = self.params
        df = self._prepare_mtf(df_15m, df_1h, df_4h)

        df["ema20"] = ema(df["close"], int(p["ema_fast"]))
        df["ema50"] = ema(df["close"], int(p["ema_slow"]))
        df["vwap"] = intraday_vwap(df)
        df["rsi"] = rsi(df["close"], int(p["rsi_length"]))
        df["atr"] = atr(df, int(p["atr_length"]))
        df["vol_ratio"] = volume_ratio(df, 20)
        df["swing_low"] = df["low"].rolling(window=6, min_periods=3).min()

        # Higher-timeframe uptrend confirmation
        h1_uptrend = (df["h1_ema20"] > df["h1_ema50"]) & (df["h1_close"] > df["h1_ema50"])
        h4_ok = df["h4_ema50"].isna() | (df["h4_close"] >= df["h4_ema50"] * 0.995)

        # 15m pullback touch near EMA20 or VWAP + bullish reclaim candle
        touched_ema = df["low"] <= df["ema20"] * 1.003
        touched_vwap = df["low"] <= df["vwap"] * 1.003
        bullish_reclaim = (df["close"] > df["open"]) & (df["close"] > df["ema20"]) & (df["ema20"] > df["ema50"])
        rsi_ok = (df["rsi"] >= p["rsi_min"]) & (df["rsi"] <= p["rsi_max"]) & (df["rsi"] > df["rsi"].shift(1))
        vol_ok = df["vol_ratio"] >= p["vol_mult"]

        # BTC regime filter (skip for BTC itself)
        is_btc = symbol.upper().startswith("BTC/")
        if cfg.require_btc_regime and not is_btc:
            btc_ok = MarketRegimeFilter().build_regime_series(df, btc_df_1h)
        else:
            btc_ok = pd.Series(True, index=df.index)

        raw_buy = h1_uptrend & h4_ok & (touched_ema | touched_vwap) & bullish_reclaim & rsi_ok & vol_ok & btc_ok
        valid_ind = df["atr"].notna() & df["ema50"].notna() & df["h1_ema50"].notna()
        buy_mask = (raw_buy & valid_ind).fillna(False)

        # Calculate SL & TP
        atr_sl = df["close"] - df["atr"] * p["sl_atr_mult"]
        raw_sl = np.minimum(df["swing_low"] * 0.999, atr_sl)
        min_sl = df["close"] * (1.0 - p["max_sl_pct"])
        max_sl = df["close"] * (1.0 - p["min_sl_pct"])
        sl = np.clip(raw_sl, min_sl, max_sl)
        risk_dist = df["close"] - sl
        tp = df["close"] + risk_dist * p["rr_target"]

        df["signal"] = np.where(buy_mask, "BUY", "HOLD")
        df["stop_loss"] = np.where(buy_mask, sl, np.nan)
        df["take_profit"] = np.where(buy_mask, tp, np.nan)
        df["btc_regime_ok"] = btc_ok.astype(bool)
        df["confidence"] = np.where(
            buy_mask,
            np.clip(0.65 + 0.1 * (df["vol_ratio"] - 1.0).clip(0, 2.0), 0.6, 0.95),
            0.0,
        )
        df["reason"] = np.where(
            buy_mask,
            "1h/4h Uptrend | 15m EMA20/VWAP Pullback Reclaim | Rising RSI & Volume",
            "",
        )
        return df


class VolatilityBreakoutStrategy(BaseStrategy):
    """
    Strategy 2: Volatility & Donchian Breakout (Spot Long).
    - Higher Timeframe: 1h close > EMA50 & 1h EMA20 >= EMA50 * 0.995
    - Entry (15m): Close breaks above 20-bar Donchian High with volume spike >= 1.5x,
      RSI in momentum sweet spot [52, 74], candle close above intraday VWAP.
    - Stop Loss: entry - 1.8 * ATR (clamped to [0.8%, 4.5%]).
    - Take Profit: entry + 2.5 * risk_distance.
    """

    name = "volatility_breakout"
    display_name = "Volatility Breakout"
    description = "15m Donchian resistance breakout with 1.5x volume spike, VWAP alignment & 1h trend filter."
    default_params = {
        "donchian_length": 20,
        "rsi_length": 14,
        "rsi_min": 52.0,
        "rsi_max": 74.0,
        "vol_mult": 1.5,
        "atr_length": 14,
        "sl_atr_mult": 1.8,
        "rr_target": 2.5,
        "min_sl_pct": 0.008,
        "max_sl_pct": 0.045,
    }

    def generate_signals_df(
        self,
        symbol: str,
        df_15m: pd.DataFrame,
        df_1h: Optional[pd.DataFrame] = None,
        df_4h: Optional[pd.DataFrame] = None,
        btc_df_1h: Optional[pd.DataFrame] = None,
        risk_config: Optional[RiskConfig] = None,
    ) -> pd.DataFrame:
        cfg = risk_config or RiskConfig()
        p = self.params
        df = self._prepare_mtf(df_15m, df_1h, df_4h)

        _, dc_high = donchian_channels(df, int(p["donchian_length"]))
        df["dc_high"] = dc_high
        df["vwap"] = intraday_vwap(df)
        df["rsi"] = rsi(df["close"], int(p["rsi_length"]))
        df["atr"] = atr(df, int(p["atr_length"]))
        df["vol_ratio"] = volume_ratio(df, 20)

        h1_ok = (df["h1_close"] > df["h1_ema50"]) & (df["h1_ema20"] >= df["h1_ema50"] * 0.995)
        fresh_breakout = (df["close"] > df["dc_high"]) & (df["close"].shift(1) <= df["dc_high"].shift(1))
        above_vwap = df["close"] > df["vwap"]
        rsi_ok = (df["rsi"] >= p["rsi_min"]) & (df["rsi"] <= p["rsi_max"])
        vol_spike = df["vol_ratio"] >= p["vol_mult"]

        is_btc = symbol.upper().startswith("BTC/")
        if cfg.require_btc_regime and not is_btc:
            btc_ok = MarketRegimeFilter().build_regime_series(df, btc_df_1h)
        else:
            btc_ok = pd.Series(True, index=df.index)

        valid_ind = df["atr"].notna() & df["dc_high"].notna() & df["h1_ema50"].notna()
        buy_mask = (h1_ok & fresh_breakout & above_vwap & rsi_ok & vol_spike & btc_ok & valid_ind).fillna(False)

        raw_sl = df["close"] - df["atr"] * p["sl_atr_mult"]
        min_sl = df["close"] * (1.0 - p["max_sl_pct"])
        max_sl = df["close"] * (1.0 - p["min_sl_pct"])
        sl = np.clip(raw_sl, min_sl, max_sl)
        risk_dist = df["close"] - sl
        tp = df["close"] + risk_dist * p["rr_target"]

        df["signal"] = np.where(buy_mask, "BUY", "HOLD")
        df["stop_loss"] = np.where(buy_mask, sl, np.nan)
        df["take_profit"] = np.where(buy_mask, tp, np.nan)
        df["btc_regime_ok"] = btc_ok.astype(bool)
        df["confidence"] = np.where(
            buy_mask,
            np.clip(0.68 + 0.08 * (df["vol_ratio"] - 1.5).clip(0, 2.5), 0.65, 0.95),
            0.0,
        )
        df["reason"] = np.where(
            buy_mask,
            "1h Constructive Trend | 15m Donchian Breakout | Volume Spike > 1.5x & Above VWAP",
            "",
        )
        return df


class MeanReversionBounceStrategy(BaseStrategy):
    """
    Strategy 3: Upgraded Mean Reversion Bounce (BB + RSI + ATR + Non-Crash Filter).
    - Higher Timeframe: 4h not in severe crash (close >= 4h EMA200 * 0.96 when available)
    - Entry (15m): Prior bar pierced/touched lower Bollinger Band (20, 2.0) with RSI < 32,
      current bar prints bullish reversal close back above prior close with volume >= 1.0x.
    - Stop Loss: min(current/prior low) - 1.0 * ATR (clamped to [0.7%, 4.0%]).
    - Take Profit: entry + 2.3 * risk_distance.
    """

    name = "mean_reversion_bounce"
    display_name = "Mean Reversion Bounce"
    description = "Oversold lower Bollinger Band pierce + RSI < 32 bullish confirmation with BTC regime guard."
    default_params = {
        "bb_length": 20,
        "bb_std": 2.0,
        "rsi_length": 14,
        "rsi_oversold": 32.0,
        "vol_mult": 1.0,
        "atr_length": 14,
        "sl_atr_mult": 1.0,
        "rr_target": 2.3,
        "min_sl_pct": 0.007,
        "max_sl_pct": 0.04,
    }

    def generate_signals_df(
        self,
        symbol: str,
        df_15m: pd.DataFrame,
        df_1h: Optional[pd.DataFrame] = None,
        df_4h: Optional[pd.DataFrame] = None,
        btc_df_1h: Optional[pd.DataFrame] = None,
        risk_config: Optional[RiskConfig] = None,
    ) -> pd.DataFrame:
        cfg = risk_config or RiskConfig()
        p = self.params
        df = self._prepare_mtf(df_15m, df_1h, df_4h)

        bb_low, bb_mid, bb_up = bollinger_bands(df["close"], int(p["bb_length"]), float(p["bb_std"]))
        df["bb_low"] = bb_low
        df["bb_mid"] = bb_mid
        df["bb_up"] = bb_up
        df["rsi"] = rsi(df["close"], int(p["rsi_length"]))
        df["atr"] = atr(df, int(p["atr_length"]))
        df["vol_ratio"] = volume_ratio(df, 20)

        h4_no_crash = df["h4_ema200"].isna() | (df["h4_close"] >= df["h4_ema200"] * 0.96)
        prev_oversold = (df["low"].shift(1) <= df["bb_low"].shift(1)) & (df["rsi"].shift(1) <= p["rsi_oversold"])
        bullish_bounce = (df["close"] > df["open"]) & (df["close"] > df["close"].shift(1)) & (df["close"] > df["bb_low"])
        vol_ok = df["vol_ratio"] >= p["vol_mult"]

        is_btc = symbol.upper().startswith("BTC/")
        if cfg.require_btc_regime and not is_btc:
            btc_ok = MarketRegimeFilter().build_regime_series(df, btc_df_1h)
        else:
            btc_ok = pd.Series(True, index=df.index)

        valid_ind = df["atr"].notna() & df["bb_low"].notna() & df["rsi"].notna()
        buy_mask = (h4_no_crash & prev_oversold & bullish_bounce & vol_ok & btc_ok & valid_ind).fillna(False)

        local_low = np.minimum(df["low"], df["low"].shift(1))
        raw_sl = local_low - df["atr"] * p["sl_atr_mult"]
        min_sl = df["close"] * (1.0 - p["max_sl_pct"])
        max_sl = df["close"] * (1.0 - p["min_sl_pct"])
        sl = np.clip(raw_sl, min_sl, max_sl)
        risk_dist = df["close"] - sl
        tp = df["close"] + risk_dist * p["rr_target"]

        df["signal"] = np.where(buy_mask, "BUY", "HOLD")
        df["stop_loss"] = np.where(buy_mask, sl, np.nan)
        df["take_profit"] = np.where(buy_mask, tp, np.nan)
        df["btc_regime_ok"] = btc_ok.astype(bool)
        df["confidence"] = np.where(buy_mask, 0.72, 0.0)
        df["reason"] = np.where(
            buy_mask,
            "15m Lower Bollinger Band Oversold Pierce | RSI Bounce Reversal",
            "",
        )
        return df


class StrategyRegistry:
    """Central registry for strategy discovery, instantiation, and comparison."""

    _registry: Dict[str, Type[BaseStrategy]] = {
        MTFTrendPullbackStrategy.name: MTFTrendPullbackStrategy,
        VolatilityBreakoutStrategy.name: VolatilityBreakoutStrategy,
        MeanReversionBounceStrategy.name: MeanReversionBounceStrategy,
    }

    @classmethod
    def list_strategies(cls) -> List[Dict[str, Any]]:
        return [
            {
                "name": strat_cls.name,
                "display_name": strat_cls.display_name,
                "description": strat_cls.description,
                "default_params": strat_cls.default_params,
            }
            for strat_cls in cls._registry.values()
        ]

    @classmethod
    def get(cls, name: str, params: Optional[Dict[str, Any]] = None) -> BaseStrategy:
        if name not in cls._registry:
            raise ValueError(f"Unknown strategy '{name}'. Available: {list(cls._registry.keys())}")
        return cls._registry[name](params=params)
