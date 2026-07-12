from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from routes.api import router as api_router
import uvicorn

app = FastAPI(
    title="Financial Market Analytics & Social Listening API",
    description="Backend API serving real-time gold, forex, stock data and Pantip sentiment indicators.",
    version="1.0.0"
)

# Enable CORS for Next.js frontend calls
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"], # In production, lock down to specific domains
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Include API Router
app.include_router(api_router, prefix="/api")

@app.get("/")
async def root():
    return {
        "message": "Welcome to the Financial Analytics & Social Listening API",
        "endpoints": {
            "market_data": "/api/market",
            "social_sentiment": "/api/sentiment?keyword=หุ้น",
            "watchlist": "/api/watchlist/{userId}",
            "users": "/api/users"
        }
    }

if __name__ == "__main__":
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)
