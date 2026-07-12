import yfinance as yf
import requests
import json
import urllib.request
from datetime import datetime

# Helper to fetch exchange rate USD/THB
def get_usd_thb_rate():
    try:
        # Try fetching from yfinance first
        ticker = yf.Ticker("THB=X")
        history = ticker.history(period="1d")
        if not history.empty:
            return float(history['Close'].iloc[-1])
    except Exception as e:
        print("Error fetching USD/THB from yfinance, using fallback:", e)
    
    # Fallback to public free exchangerate api
    try:
        url = "https://open.er-api.com/v6/latest/USD"
        req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
        with urllib.request.urlopen(req) as response:
            data = json.loads(response.read().decode())
            return float(data['rates']['THB'])
    except Exception as e:
        print("Error fetching fallback USD/THB:", e)
        return 35.5 # Static fallback

# Fetch Gold Spot (XAU/USD) and calculate Thai Gold Price (96.5%)
# Thai Gold Bar 1 Baht weight = 15.244 grams
# 1 Troy Ounce = 31.1034768 grams
# Purity = 96.5%
def get_gold_price(usd_thb_rate: float):
    gold_spot = 2350.0 # Default fallback
    change_pct = 0.0
    try:
        ticker = yf.Ticker("GC=F") # Gold futures as XAU/USD proxy
        history = ticker.history(period="2d")
        if not history.empty and len(history) >= 2:
            gold_spot = float(history['Close'].iloc[-1])
            prev_close = float(history['Close'].iloc[-2])
            change_pct = ((gold_spot - prev_close) / prev_close) * 100
        elif not history.empty:
            gold_spot = float(history['Close'].iloc[-1])
    except Exception as e:
        print("Error fetching Gold Spot from yfinance:", e)

    # Calculate Thai Gold Bar price (Baht)
    # Formula: ((Spot Price * 15.244 * 0.965) / 31.1034768) * USD_THB_Rate
    thai_gold_price = ((gold_spot * 15.244 * 0.965) / 31.1034768) * usd_thb_rate
    
    # Add standard premium block (typically 100-300 THB)
    thai_gold_price += 150.0

    return {
        "gold_spot_usd": round(gold_spot, 2),
        "thai_gold_baht": round(thai_gold_price, -1), # Round to nearest 10 for standard gold quotation
        "change_percent": round(change_pct, 2)
    }

# Fetch Stock Info using yfinance
def get_stock_data(symbol: str):
    try:
        ticker = yf.Ticker(symbol)
        history = ticker.history(period="2d")
        if history.empty:
            return None
        
        current_price = float(history['Close'].iloc[-1])
        if len(history) >= 2:
            prev_close = float(history['Close'].iloc[-2])
            change_pct = ((current_price - prev_close) / prev_close) * 100
        else:
            change_pct = 0.0
            
        # Get info block safely
        name = ticker.info.get('longName', symbol)
        high = float(history['High'].iloc[-1])
        low = float(history['Low'].iloc[-1])
        volume = int(history['Volume'].iloc[-1])

        return {
            "symbol": symbol,
            "name": name,
            "price": round(current_price, 2),
            "change_percent": round(change_pct, 2),
            "high": round(high, 2),
            "low": round(low, 2),
            "volume": volume,
            "last_updated": datetime.now().isoformat()
        }
    except Exception as e:
        print(f"Error fetching stock data for {symbol}:", e)
        return None
