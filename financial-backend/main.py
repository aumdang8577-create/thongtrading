from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
import uvicorn

from routes.api import router as api_router
from routes.daytrade import router as daytrade_router, ws_router as daytrade_ws_router
from services.daytrade_runtime import get_runtime


@asynccontextmanager
async def lifespan(_app: FastAPI):
    rt = get_runtime()
    await rt.start_background_tasks()
    try:
        yield
    finally:
        await rt.stop_background_tasks()


app = FastAPI(
    title="Unified Crypto Spot Day-Trading & Financial Analytics API",
    description="Real-time Binance Spot Day-Trading Engine (Hybrid Semi/Full-Auto, OCO, Backtest Lab, Telegram) + Thai Market & Social Sentiment API.",
    version="2.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Legacy Thai Market / Gold / Pantip endpoints (kept for /th-market tab)
app.include_router(api_router, prefix="/api")

# Unified Crypto Spot Day-Trade Cockpit REST + WebSocket endpoints
app.include_router(daytrade_router, prefix="/api/daytrade", tags=["DayTrade"])
app.include_router(daytrade_ws_router)


@app.get("/")
async def root():
    return {
        "message": "Unified Crypto Spot Day-Trading & Financial Analytics API",
        "endpoints": {
            "daytrade_status": "/api/daytrade/status",
            "daytrade_candles": "/api/daytrade/candles?symbol=BTC/USDT&timeframe=15m",
            "daytrade_backtest": "/api/daytrade/backtests/run",
            "daytrade_ws": "/ws/daytrade",
            "th_market_data": "/api/market",
            "social_sentiment": "/api/sentiment?keyword=หุ้น",
        },
    }


if __name__ == "__main__":
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)
