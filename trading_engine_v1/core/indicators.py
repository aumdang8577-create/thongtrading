"""Deterministic vectorized technical indicators and leak-free MTF alignment."""

from __future__ import annotations

from typing import Tuple
import numpy as np
import pandas as pd


def ensure_datetime_index(df: pd.DataFrame) -> pd.DataFrame:
    """Return a copy of OHLCV DataFrame sorted by UTC datetime column `timestamp` (ns precision)."""
    out = df.copy()
    if "timestamp" in out.columns:
        out["timestamp"] = pd.to_datetime(out["timestamp"], utc=True).astype("datetime64[ns, UTC]")
    elif isinstance(out.index, pd.DatetimeIndex):
        out["timestamp"] = pd.to_datetime(out.index, utc=True).astype("datetime64[ns, UTC]")
        out = out.reset_index(drop=True)
    else:
        raise ValueError("OHLCV DataFrame must contain a 'timestamp' column or DatetimeIndex.")
    out = out.sort_values("timestamp").drop_duplicates(subset=["timestamp"]).reset_index(drop=True)
    for col in ("open", "high", "low", "close", "volume"):
        out[col] = pd.to_numeric(out[col], errors="coerce").astype(float)
    return out


def ema(series: pd.Series, length: int) -> pd.Series:
    return series.ewm(span=length, adjust=False, min_periods=length).mean()


def sma(series: pd.Series, length: int) -> pd.Series:
    return series.rolling(window=length, min_periods=length).mean()


def rsi(series: pd.Series, length: int = 14) -> pd.Series:
    """Wilder's smoothed RSI."""
    delta = series.diff()
    gain = delta.clip(lower=0.0)
    loss = -delta.clip(upper=0.0)
    avg_gain = gain.ewm(alpha=1.0 / length, adjust=False, min_periods=length).mean()
    avg_loss = loss.ewm(alpha=1.0 / length, adjust=False, min_periods=length).mean()
    rs = avg_gain / avg_loss.replace(0.0, np.nan)
    res = 100.0 - (100.0 / (1.0 + rs))
    # When avg_loss == 0 and avg_gain > 0 -> RSI = 100; both 0 -> RSI = 50
    res = res.where(~((avg_loss == 0.0) & (avg_gain > 0.0)), 100.0)
    res = res.where(~((avg_loss == 0.0) & (avg_gain == 0.0)), 50.0)
    return res


def atr(df: pd.DataFrame, length: int = 14) -> pd.Series:
    """Wilder's Average True Range."""
    high = df["high"]
    low = df["low"]
    prev_close = df["close"].shift(1)
    tr = pd.concat(
        [
            high - low,
            (high - prev_close).abs(),
            (low - prev_close).abs(),
        ],
        axis=1,
    ).max(axis=1)
    return tr.ewm(alpha=1.0 / length, adjust=False, min_periods=length).mean()


def bollinger_bands(
    series: pd.Series, length: int = 20, std_mult: float = 2.0
) -> Tuple[pd.Series, pd.Series, pd.Series]:
    mid = sma(series, length)
    std = series.rolling(window=length, min_periods=length).std(ddof=0)
    upper = mid + std_mult * std
    lower = mid - std_mult * std
    return lower, mid, upper


def donchian_channels(
    df: pd.DataFrame, length: int = 20
) -> Tuple[pd.Series, pd.Series]:
    """Prior-N-bar Donchian High/Low (shifted by 1 to avoid self-inclusion breakout bias)."""
    upper = df["high"].rolling(window=length, min_periods=length).max().shift(1)
    lower = df["low"].rolling(window=length, min_periods=length).min().shift(1)
    return lower, upper


def intraday_vwap(df: pd.DataFrame) -> pd.Series:
    """Session VWAP resetting daily at 00:00 UTC."""
    ts = pd.to_datetime(df["timestamp"], utc=True)
    day_key = ts.dt.floor("D")
    typical_price = (df["high"] + df["low"] + df["close"]) / 3.0
    pv = typical_price * df["volume"]
    cum_pv = pv.groupby(day_key).cumsum()
    cum_vol = df["volume"].groupby(day_key).cumsum().replace(0.0, np.nan)
    return cum_pv / cum_vol


def volume_ratio(df: pd.DataFrame, length: int = 20) -> pd.Series:
    vol_sma = sma(df["volume"], length).replace(0.0, np.nan)
    return df["volume"] / vol_sma


def resample_ohlcv(df_15m: pd.DataFrame, rule: str) -> pd.DataFrame:
    """Resample lower-timeframe OHLCV into higher-timeframe bars (e.g. '1h', '4h')."""
    base = ensure_datetime_index(df_15m).set_index("timestamp")
    resampled = (
        base.resample(rule, label="left", closed="left")
        .agg(
            {
                "open": "first",
                "high": "max",
                "low": "min",
                "close": "last",
                "volume": "sum",
            }
        )
        .dropna(subset=["open", "high", "low", "close"])
        .reset_index()
    )
    return resampled


def align_closed_htf(
    df_base: pd.DataFrame,
    df_htf: pd.DataFrame,
    htf_minutes: int,
    prefix: str,
    columns: Tuple[str, ...],
) -> pd.DataFrame:
    """
    Align higher-timeframe indicator columns onto base candles WITHOUT look-ahead bias.
    An HTF candle opening at T with duration `htf_minutes` is only visible to base
    candles whose timestamp >= T + htf_minutes (i.e., after the HTF candle closes).
    """
    base = df_base[["timestamp"]].copy()
    base["timestamp"] = pd.to_datetime(base["timestamp"], utc=True).astype("datetime64[ns, UTC]")
    htf = df_htf[["timestamp", *columns]].copy()
    htf["available_at"] = (
        pd.to_datetime(htf["timestamp"], utc=True).astype("datetime64[ns, UTC]")
        + pd.Timedelta(minutes=htf_minutes)
    )
    rename_map = {col: f"{prefix}_{col}" for col in columns}
    htf = htf.rename(columns=rename_map)
    merged = pd.merge_asof(
        base.sort_values("timestamp"),
        htf[["available_at", *rename_map.values()]].sort_values("available_at"),
        left_on="timestamp",
        right_on="available_at",
        direction="backward",
    )
    return merged[list(rename_map.values())].reset_index(drop=True)
