from fastapi import APIRouter, HTTPException, Depends
from pydantic import BaseModel
from typing import List, Optional
from datetime import datetime, timedelta
import json

from services.market_data import get_usd_thb_rate, get_gold_price, get_stock_data
from services.sentiment import fetch_pantip_sinthorn_sentiment

router = APIRouter()

# In-memory mock database backup to ensure the app works 100% even before database migrations are fully set up
class MockDB:
    def __init__(self):
        self.users = {}
        self.watchlists = {}
        self.cache = {}
        self.sentiment = []

db = MockDB()

class UserCreate(BaseModel):
    email: str
    name: Optional[str] = None

class WatchlistAdd(BaseModel):
    userId: str
    symbol: str
    name: Optional[str] = None
    assetType: str # STOCK, GOLD, FOREX

# 1. User Authenticate/Create Route
@router.post("/users")
async def create_user(payload: UserCreate):
    email = payload.email.strip().lower()
    if email not in db.users:
        db.users[email] = {
            "id": f"u-{len(db.users) + 1}",
            "email": email,
            "name": payload.name or email.split("@")[0]
        }
    return db.users[email]

# 2. Watchlist Routes
@router.get("/watchlist/{userId}")
async def get_watchlist(userId: str):
    user_watchlist = db.watchlists.get(userId, [])
    return user_watchlist

@router.post("/watchlist")
async def add_watchlist(payload: WatchlistAdd):
    userId = payload.userId
    if userId not in db.watchlists:
        db.watchlists[userId] = []
        
    # Prevent duplicate
    for w in db.watchlists[userId]:
        if w["symbol"] == payload.symbol:
            return w
            
    item = {
        "id": f"w-{len(db.watchlists[userId]) + 1}",
        "userId": userId,
        "symbol": payload.symbol,
        "name": payload.name or payload.symbol,
        "assetType": payload.assetType,
        "createdAt": datetime.now().isoformat()
    }
    db.watchlists[userId].append(item)
    return item

@router.delete("/watchlist/{userId}/{symbol}")
async def delete_watchlist(userId: str, symbol: str):
    if userId in db.watchlists:
        db.watchlists[userId] = [w for w in db.watchlists[userId] if w["symbol"] != symbol]
    return {"ok": True}

# 3. Market Data Endpoint (with 15 mins caching)
@router.get("/market")
async def get_market_data():
    symbols_to_fetch = ["PTT.BK", "^SETD", "AAPL", "THB=X"]
    
    market_response = {}
    usd_thb = 35.5 # default
    
    # 1. Fetch USD/THB
    usd_thb = get_usd_thb_rate()
    market_response["USD_THB"] = {
        "symbol": "THB=X",
        "name": "USD/THB Exchange Rate",
        "price": round(usd_thb, 4),
        "change_percent": 0.0,
        "last_updated": datetime.now().isoformat()
    }
    
    # 2. Fetch Gold Prices
    gold_data = get_gold_price(usd_thb)
    market_response["GOLD"] = {
        "symbol": "XAU/THB",
        "name": "Thai Gold Price 96.5% (Baht)",
        "price": gold_data["thai_gold_baht"],
        "spot_usd": gold_data["gold_spot_usd"],
        "change_percent": gold_data["change_percent"],
        "last_updated": datetime.now().isoformat()
    }
    
    # 3. Fetch Stocks
    for symbol in ["PTT.BK", "^SETD", "AAPL"]:
        stock_info = get_stock_data(symbol)
        if stock_info:
            market_response[symbol] = stock_info
            
    return market_response

# 4. Social Sentiment Endpoint
@router.get("/sentiment")
async def get_sentiment(keyword: str = "หุ้น"):
    sentiment_data = fetch_pantip_sinthorn_sentiment(keyword)
    return sentiment_data
