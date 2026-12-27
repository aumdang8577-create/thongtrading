"""Paginated Binance Spot Multi-Timeframe OHLCV Fetcher with local CSV cache."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import logging
import os
import time
from typing import Dict, Optional
try:
    import ccxt
except ImportError:  # pragma: no cover
    ccxt = None  # type: ignore[assignment]
import pandas as pd

from .indicators import ensure_datetime_index

TIMEFRAME_MS = {
    "1m": 60_000,
    "5m": 300_000,
    "15m": 900_000,
    "1h": 3_600_000,
    "4h": 14_400_000,
    "1d": 86_400_000,
}


class BinanceMarketData:
    """Fetches public Binance Spot OHLCV & ticker data with pagination and CSV caching."""

    def __init__(
        self,
        exchange: Optional[ccxt.Exchange] = None,
        cache_dir: Optional[str] = None,
        testnet: bool = False,
    ):
        self.logger = logging.getLogger("daytrade.market_data")
        if exchange is not None:
            self.exchange = exchange
        else:
            self.exchange = ccxt.binance(
                {
                    "enableRateLimit": True,
                    "options": {"defaultType": "spot"},
                }
            )
            if testnet:
                self.exchange.set_sandbox_mode(True)

        if cache_dir is None:
            base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
            cache_dir = os.path.join(base_dir, "data", "cache")
        os.makedirs(cache_dir, exist_ok=True)
        self.cache_dir = cache_dir

    def _cache_path(self, symbol: str, timeframe: str, days: int) -> str:
        safe = symbol.replace("/", "_").upper()
        return os.path.join(self.cache_dir, f"{safe}_{timeframe}_{days}d.csv")

    def fetch_ohlcv_history(
        self,
        symbol: str,
        timeframe: str = "15m",
        days: int = 30,
        use_cache: bool = True,
        cache_ttl_minutes: int = 60,
    ) -> pd.DataFrame:
        """Fetch `days` of historical candles via paginated ccxt calls (up to 1000/req)."""
        cache_file = self._cache_path(symbol, timeframe, days)
        if use_cache and os.path.exists(cache_file):
            age_min = (time.time() - os.path.getmtime(cache_file)) / 60.0
            if age_min <= cache_ttl_minutes:
                df = pd.read_csv(cache_file)
                if not df.empty:
                    return ensure_datetime_index(df)

        step_ms = TIMEFRAME_MS.get(timeframe, 900_000)
        now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
        since_ms = int((datetime.now(timezone.utc) - timedelta(days=days)).timestamp() * 1000)

        all_rows = []
        cursor = since_ms
        max_loops = 50
        loops = 0

        while cursor < now_ms - step_ms and loops < max_loops:
            loops += 1
            batch = self.exchange.fetch_ohlcv(symbol, timeframe=timeframe, since=cursor, limit=1000)
            if not batch:
                break
            all_rows.extend(batch)
            last_ts = int(batch[-1][0])
            if last_ts <= cursor:
                break
            cursor = last_ts + step_ms
            if len(batch) < 1000:
                break

        if not all_rows:
            return pd.DataFrame(columns=["timestamp", "open", "high", "low", "close", "volume"])

        df = pd.DataFrame(all_rows, columns=["timestamp", "open", "high", "low", "close", "volume"])
        df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms", utc=True)
        df = ensure_datetime_index(df)

        if use_cache and not df.empty:
            df.to_csv(cache_file, index=False)

        return df

    def fetch_mtf_bundle(
        self,
        symbol: str,
        days: int = 30,
        use_cache: bool = True,
    ) -> Dict[str, pd.DataFrame]:
        """Fetch 15m, 1h, and 4h datasets (with extra lookback on 1h/4h for EMA warmup)."""
        df_15m = self.fetch_ohlcv_history(symbol, "15m", days=days, use_cache=use_cache)
        df_1h = self.fetch_ohlcv_history(symbol, "1h", days=max(days + 15, 45), use_cache=use_cache)
        df_4h = self.fetch_ohlcv_history(symbol, "4h", days=max(days + 45, 90), use_cache=use_cache)
        return {"15m": df_15m, "1h": df_1h, "4h": df_4h}

    def fetch_latest_price(self, symbol: str) -> float:
        ticker = self.exchange.fetch_ticker(symbol)
        return float(ticker["last"])
