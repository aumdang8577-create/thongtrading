FROM python:3.11-slim

WORKDIR /app

# Install dependencies
COPY financial-backend/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

# Copy shared trading core and FastAPI backend
COPY trading_engine_v1/core /app/trading_engine_v1/core
COPY financial-backend /app/financial-backend

WORKDIR /app/financial-backend

ENV PYTHONPATH=/app/trading_engine_v1:/app/financial-backend
ENV DAYTRADE_DB_PATH=/app/data/daytrade.db

EXPOSE 8000
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
