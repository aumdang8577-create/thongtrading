'use client';

import { useEffect, useRef } from 'react';
import {
  CandlestickSeries,
  ColorType,
  createChart,
  LineSeries,
  LineStyle,
  type UTCTimestamp,
} from 'lightweight-charts';
import type { CandlesResponse, PositionItem, TradeSignal } from '@/lib/daytradeApi';

interface CandlestickChartProps {
  data: CandlesResponse | null;
  loading?: boolean;
  activePosition?: PositionItem | null;
  pendingSignal?: TradeSignal | null;
}

export function CandlestickChart({
  data,
  loading,
  activePosition,
  pendingSignal,
}: CandlestickChartProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const container = containerRef.current;
    if (!container || !data || data.candles.length === 0) return;

    const chart = createChart(container, {
      layout: {
        background: { type: ColorType.Solid, color: '#09090b' },
        textColor: '#a1a1aa',
        fontSize: 11,
      },
      grid: {
        vertLines: { color: '#18181b' },
        horzLines: { color: '#18181b' },
      },
      rightPriceScale: {
        borderColor: '#27272a',
      },
      timeScale: {
        borderColor: '#27272a',
        timeVisible: true,
        secondsVisible: false,
      },
      crosshair: {
        vertLine: { color: '#6366f1', width: 1, style: LineStyle.Dashed },
        horzLine: { color: '#6366f1', width: 1, style: LineStyle.Dashed },
      },
      width: container.clientWidth,
      height: 360,
    });

    const candleSeries = chart.addSeries(CandlestickSeries, {
      upColor: '#10b981',
      downColor: '#f43f5e',
      borderVisible: false,
      wickUpColor: '#10b981',
      wickDownColor: '#f43f5e',
    });

    candleSeries.setData(
      data.candles.map((c) => ({
        time: c.time as UTCTimestamp,
        open: c.open,
        high: c.high,
        low: c.low,
        close: c.close,
      }))
    );

    if (data.ema20.length > 0) {
      const ema20Series = chart.addSeries(LineSeries, {
        color: '#8b5cf6',
        lineWidth: 2,
        priceLineVisible: false,
        title: 'EMA20',
      });
      ema20Series.setData(
        data.ema20.map((p) => ({ time: p.time as UTCTimestamp, value: p.value }))
      );
    }

    if (data.ema50.length > 0) {
      const ema50Series = chart.addSeries(LineSeries, {
        color: '#f59e0b',
        lineWidth: 2,
        priceLineVisible: false,
        title: 'EMA50',
      });
      ema50Series.setData(
        data.ema50.map((p) => ({ time: p.time as UTCTimestamp, value: p.value }))
      );
    }

    if (data.vwap.length > 0) {
      const vwapSeries = chart.addSeries(LineSeries, {
        color: '#06b6d4',
        lineWidth: 1,
        lineStyle: LineStyle.Dotted,
        priceLineVisible: false,
        title: 'VWAP',
      });
      vwapSeries.setData(
        data.vwap.map((p) => ({ time: p.time as UTCTimestamp, value: p.value }))
      );
    }

    // Overlay Entry / Stop Loss / Take Profit lines for active position or pending signal
    const refTrade = activePosition || pendingSignal;
    if (refTrade) {
      const labelPrefix = activePosition ? 'POS' : 'SIG';
      candleSeries.createPriceLine({
        price: refTrade.entry_price,
        color: '#38bdf8',
        lineWidth: 2,
        lineStyle: LineStyle.Dashed,
        axisLabelVisible: true,
        title: `${labelPrefix} ENTRY`,
      });
      candleSeries.createPriceLine({
        price: refTrade.stop_loss,
        color: '#f43f5e',
        lineWidth: 2,
        lineStyle: LineStyle.Solid,
        axisLabelVisible: true,
        title: activePosition?.trailing_active ? 'TRAIL SL' : 'HARD SL',
      });
      candleSeries.createPriceLine({
        price: refTrade.take_profit,
        color: '#10b981',
        lineWidth: 2,
        lineStyle: LineStyle.Solid,
        axisLabelVisible: true,
        title: 'TAKE PROFIT',
      });
    }

    chart.timeScale().fitContent();

    const observer = new ResizeObserver((entries) => {
      for (const entry of entries) {
        chart.applyOptions({ width: Math.floor(entry.contentRect.width) });
      }
    });
    observer.observe(container);

    return () => {
      observer.disconnect();
      chart.remove();
    };
  }, [data, activePosition, pendingSignal]);

  return (
    <div className="relative w-full h-[360px] rounded-2xl overflow-hidden border border-zinc-800 bg-zinc-950">
      {loading && (
        <div className="absolute inset-0 z-10 bg-zinc-950/70 backdrop-blur-[1px] flex items-center justify-center text-xs text-zinc-400">
          Loading Binance candles...
        </div>
      )}
      {!loading && (!data || data.candles.length === 0) ? (
        <div className="w-full h-full flex flex-col items-center justify-center text-xs text-zinc-500 gap-1">
          <p className="font-semibold text-zinc-400">No chart candles loaded yet</p>
          <p>Start the backend on port 8000 or click Refresh to stream live Binance Spot OHLCV.</p>
        </div>
      ) : (
        <div ref={containerRef} className="w-full h-full" />
      )}
    </div>
  );
}
