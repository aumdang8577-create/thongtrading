'use client';

import { useState, useEffect, useCallback } from 'react';
import Link from 'next/link';
import {
  Activity,
  AlertTriangle,
  BookOpen,
  Check,
  FlaskConical,
  Globe,
  Pause,
  Play,
  Plus,
  RefreshCw,
  Settings,
  Shield,
  Skull,
  Trash2,
  TrendingUp,
  Wifi,
  WifiOff,
  X,
  Zap,
} from 'lucide-react';
import clsx from 'clsx';
import {
  daytradeApi,
  getWsUrl,
  type CandlesResponse,
  type DayTradeSnapshot,
  type JournalEntry,
  type RiskConfig,
} from '@/lib/daytradeApi';
import { CandlestickChart } from '@/components/CandlestickChart';
import { BacktestLab } from '@/components/BacktestLab';

type ActiveTab = 'cockpit' | 'backtest' | 'journal' | 'settings';

export default function CryptoDayTradeCockpit() {
  const [tab, setTab] = useState<ActiveTab>('cockpit');
  const [snapshot, setSnapshot] = useState<DayTradeSnapshot | null>(null);
  const [wsConnected, setWsConnected] = useState(false);
  const [selectedSymbol, setSelectedSymbol] = useState('BTC/USDT');
  const [timeframe, setTimeframe] = useState('15m');
  const [candles, setCandles] = useState<CandlesResponse | null>(null);
  const [loadingCandles, setLoadingCandles] = useState(false);
  const [scanning, setScanning] = useState(false);
  const [newCoin, setNewCoin] = useState('');
  const [journal, setJournal] = useState<JournalEntry[]>([]);
  const [riskDraft, setRiskDraft] = useState<RiskConfig | null>(null);
  const [toast, setToast] = useState<{ kind: 'ok' | 'err'; text: string } | null>(null);

  const showToast = (kind: 'ok' | 'err', text: string) => {
    setToast({ kind, text });
    setTimeout(() => setToast(null), 4500);
  };

  const loadSnapshot = useCallback(async () => {
    try {
      const data = await daytradeApi.getStatus();
      setSnapshot(data);
      setRiskDraft((prev) => prev || data.risk_config);
    } catch (e: any) {
      showToast('err', `Backend offline (${e?.message || 'port 8000'})`);
    }
  }, []);

  const loadCandles = useCallback(async (sym: string, tf: string) => {
    setLoadingCandles(true);
    try {
      const res = await daytradeApi.getCandles(sym, tf, tf === '4h' ? 14 : tf === '1h' ? 7 : 3);
      setCandles(res);
    } catch {
      setCandles(null);
    }
    setLoadingCandles(false);
  }, []);

  const loadJournal = useCallback(async () => {
    try {
      setJournal(await daytradeApi.getJournal(100));
    } catch {
      // ignore offline
    }
  }, []);

  // Initial load + WebSocket live subscription
  useEffect(() => {
    loadSnapshot();
    loadJournal();

    let ws: WebSocket | null = null;
    let reconnectTimer: ReturnType<typeof setTimeout> | null = null;
    let unmounted = false;

    const connect = () => {
      try {
        ws = new WebSocket(getWsUrl());
        ws.onopen = () => setWsConnected(true);
        ws.onmessage = (evt) => {
          try {
            const msg = JSON.parse(evt.data);
            if (msg.type === 'status_snapshot' && msg.payload) {
              setSnapshot((prev) => ({
                ...prev,
                ...msg.payload,
                available_strategies: prev?.available_strategies || msg.payload.available_strategies,
              }));
            } else if (msg.type === 'engine_event') {
              showToast('ok', `Event: ${msg.event} (${msg.payload?.symbol || ''})`);
              loadSnapshot();
              loadJournal();
            }
          } catch {
            // ignore malformed ws frame
          }
        };
        ws.onclose = () => {
          setWsConnected(false);
          if (!unmounted) {
            reconnectTimer = setTimeout(connect, 5000);
          }
        };
        ws.onerror = () => {
          setWsConnected(false);
        };
      } catch {
        setWsConnected(false);
      }
    };

    connect();
    return () => {
      unmounted = true;
      if (reconnectTimer) clearTimeout(reconnectTimer);
      if (ws) ws.close();
    };
  }, [loadSnapshot, loadJournal]);

  useEffect(() => {
    loadCandles(selectedSymbol, timeframe);
  }, [selectedSymbol, timeframe, loadCandles]);

  // Actions
  const handleManualScan = async () => {
    setScanning(true);
    try {
      await daytradeApi.triggerScan();
      await loadSnapshot();
      await loadCandles(selectedSymbol, timeframe);
      showToast('ok', 'Multi-coin scan completed.');
    } catch (e: any) {
      showToast('err', e?.message || 'Scan failed');
    }
    setScanning(false);
  };

  const handleTogglePause = async () => {
    if (!snapshot) return;
    try {
      await daytradeApi.setPaused(!snapshot.paused);
      await loadSnapshot();
      showToast('ok', snapshot.paused ? 'Engine RESUMED.' : 'Engine PAUSED.');
    } catch (e: any) {
      showToast('err', e?.message || 'Failed to toggle pause');
    }
  };

  const handleKillSwitch = async () => {
    if (
      !window.confirm(
        'ACTIVATE KILL SWITCH?\n\nThis will immediately PAUSE the engine, REJECT all pending signals, and MARKET SELL all open positions.'
      )
    ) {
      return;
    }
    try {
      await daytradeApi.killSwitch();
      await loadSnapshot();
      await loadJournal();
      showToast('err', 'KILL SWITCH executed: all open positions flattened.');
    } catch (e: any) {
      showToast('err', e?.message || 'Kill switch failed');
    }
  };

  const handleApproveSignal = async (sigId: string) => {
    try {
      const pos = await daytradeApi.approveSignal(sigId);
      await loadSnapshot();
      await loadJournal();
      showToast('ok', `Opened ${pos.symbol} @ $${pos.entry_price} with OCO Hard SL/TP.`);
    } catch (e: any) {
      showToast('err', e?.message || 'Approval blocked by risk guardrails');
    }
  };

  const handleRejectSignal = async (sigId: string) => {
    try {
      await daytradeApi.rejectSignal(sigId);
      await loadSnapshot();
      showToast('ok', 'Signal rejected.');
    } catch (e: any) {
      showToast('err', e?.message || 'Reject failed');
    }
  };

  const handleClosePosition = async (posId: string, symbol: string) => {
    if (!window.confirm(`Close open position in ${symbol} at market price?`)) return;
    try {
      const closed = await daytradeApi.closePosition(posId);
      await loadSnapshot();
      await loadJournal();
      showToast(
        'ok',
        `Closed ${closed.symbol} | Net PnL: ${closed.realized_pnl_usdt >= 0 ? '+' : ''}$${closed.realized_pnl_usdt.toFixed(2)}`
      );
    } catch (e: any) {
      showToast('err', e?.message || 'Close position failed');
    }
  };

  const handleAddWatchlist = async () => {
    if (!newCoin.trim()) return;
    try {
      const added = await daytradeApi.addWatchlist(newCoin.trim());
      setNewCoin('');
      await loadSnapshot();
      setSelectedSymbol(added.symbol);
      showToast('ok', `Added ${added.symbol} to watchlist.`);
    } catch (e: any) {
      showToast('err', e?.message || 'Add failed');
    }
  };

  const handleRemoveWatchlist = async (sym: string) => {
    try {
      await daytradeApi.removeWatchlist(sym);
      await loadSnapshot();
      if (selectedSymbol === sym) setSelectedSymbol('BTC/USDT');
    } catch (e: any) {
      showToast('err', e?.message || 'Remove failed');
    }
  };

  const handleModeSwitch = async (
    trading_mode?: 'PAPER' | 'TESTNET' | 'LIVE',
    execution_mode?: 'SEMI_AUTO' | 'FULL_AUTO'
  ) => {
    let live_confirmed = false;
    if (trading_mode === 'LIVE') {
      const ok = window.confirm(
        'SWITCH TO REAL MONEY (BINANCE LIVE)?\n\nRequires LIVE_TRADING_ENABLED=true on backend. Real USDT will be traded.'
      );
      if (!ok) return;
      live_confirmed = true;
    }
    try {
      await daytradeApi.updateMode({ trading_mode, execution_mode, live_confirmed });
      await loadSnapshot();
      showToast('ok', 'Engine mode updated.');
    } catch (e: any) {
      showToast('err', e?.message || 'Mode switch blocked');
    }
  };

  const handleToggleStrategy = async (name: string, kind: 'active' | 'full_auto') => {
    if (!snapshot) return;
    const list =
      kind === 'active' ? [...snapshot.active_strategies] : [...snapshot.full_auto_strategies];
    const next = list.includes(name) ? list.filter((s) => s !== name) : [...list, name];
    try {
      await daytradeApi.updateMode(
        kind === 'active' ? { active_strategies: next } : { full_auto_strategies: next }
      );
      await loadSnapshot();
    } catch (e: any) {
      showToast('err', e?.message || 'Update strategy failed');
    }
  };

  const handleSaveRisk = async () => {
    if (!riskDraft) return;
    try {
      await daytradeApi.updateRisk(riskDraft);
      await loadSnapshot();
      showToast('ok', 'Risk guardrails updated.');
    } catch (e: any) {
      showToast('err', e?.message || 'Failed to save risk config');
    }
  };

  const activePosForChart =
    snapshot?.open_positions.find((p) => p.symbol === selectedSymbol) || null;
  const pendingSigForChart =
    snapshot?.pending_signals.find((s) => s.symbol === selectedSymbol) || null;

  const dailyPct = snapshot?.daily_stats.daily_pnl_pct ?? 0;
  const maxDailyLossPct = (snapshot?.risk_config.daily_loss_limit_pct ?? 0.03) * 100;
  const dailyLossUsage = Math.min(100, Math.max(0, (-dailyPct / maxDailyLossPct) * 100));

  return (
    <div className="min-h-screen bg-zinc-950 text-zinc-100 font-sans">
      {/* Top Command Bar */}
      <header className="border-b border-zinc-800 bg-zinc-900/70 backdrop-blur-md sticky top-0 z-50">
        <div className="max-w-[1440px] mx-auto px-5 py-3 flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-3">
            <div className="p-2 bg-violet-600/15 border border-violet-500/30 rounded-xl text-violet-400">
              <Zap size={20} />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <h1 className="text-base font-bold tracking-tight text-zinc-100">
                  Crypto Spot Day-Trade Cockpit
                </h1>
                <span
                  className={clsx(
                    'px-2 py-0.5 rounded-md text-[10px] font-bold border uppercase',
                    snapshot?.trading_mode === 'LIVE'
                      ? 'bg-rose-500/15 text-rose-400 border-rose-500/40'
                      : snapshot?.trading_mode === 'TESTNET'
                      ? 'bg-amber-500/15 text-amber-400 border-amber-500/40'
                      : 'bg-sky-500/15 text-sky-400 border-sky-500/40'
                  )}
                >
                  {snapshot?.trading_mode || 'PAPER'}
                </span>
                <span className="px-2 py-0.5 rounded-md text-[10px] font-bold bg-zinc-800 text-zinc-300 border border-zinc-700">
                  {snapshot?.execution_mode || 'SEMI_AUTO'}
                </span>
              </div>
              <p className="text-[11px] text-zinc-400 flex items-center gap-2">
                <span>Binance Global Spot (1x Long)</span>
                <span>•</span>
                <span
                  className={clsx(
                    'font-semibold',
                    snapshot?.btc_regime_ok === false ? 'text-rose-400' : 'text-emerald-400'
                  )}
                >
                  BTC Regime: {snapshot?.btc_regime_ok === false ? 'BEARISH / BLOCKED' : 'BULLISH'}
                </span>
                <span>•</span>
                <span className="inline-flex items-center gap-1">
                  {wsConnected ? (
                    <Wifi size={11} className="text-emerald-400" />
                  ) : (
                    <WifiOff size={11} className="text-zinc-500" />
                  )}
                  {wsConnected ? 'WS Live' : 'WS Offline'}
                </span>
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <Link
              href="/th-market"
              className="px-3 py-1.5 bg-zinc-900 hover:bg-zinc-800 border border-zinc-800 rounded-xl text-xs font-medium text-zinc-300 flex items-center gap-1.5"
            >
              <Globe size={13} /> TH Market
            </Link>
            <button
              onClick={handleManualScan}
              disabled={scanning}
              className="px-3 py-1.5 bg-violet-600 hover:bg-violet-500 disabled:opacity-50 text-white rounded-xl text-xs font-semibold flex items-center gap-1.5"
            >
              <RefreshCw size={13} className={scanning ? 'animate-spin' : ''} /> Scan Now
            </button>
            <button
              onClick={handleTogglePause}
              className={clsx(
                'px-3 py-1.5 rounded-xl text-xs font-semibold border flex items-center gap-1.5',
                snapshot?.paused
                  ? 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30 hover:bg-emerald-500/25'
                  : 'bg-amber-500/15 text-amber-300 border-amber-500/30 hover:bg-amber-500/25'
              )}
            >
              {snapshot?.paused ? <Play size={13} /> : <Pause size={13} />}
              {snapshot?.paused ? 'Resume' : 'Pause'}
            </button>
            <button
              onClick={handleKillSwitch}
              className="px-3 py-1.5 bg-rose-600 hover:bg-rose-500 text-white rounded-xl text-xs font-bold flex items-center gap-1.5 shadow-lg shadow-rose-900/30"
            >
              <Skull size={13} /> Kill Switch
            </button>
          </div>
        </div>
      </header>

      {/* Toast Notification */}
      {toast && (
        <div className="fixed bottom-5 right-5 z-50">
          <div
            className={clsx(
              'px-4 py-3 rounded-2xl text-xs font-semibold border shadow-xl backdrop-blur-md',
              toast.kind === 'ok'
                ? 'bg-emerald-950/90 border-emerald-500/40 text-emerald-200'
                : 'bg-rose-950/90 border-rose-500/40 text-rose-200'
            )}
          >
            {toast.text}
          </div>
        </div>
      )}

      <main className="max-w-[1440px] mx-auto px-5 py-6 space-y-6">
        {/* Daily Loss Lock Banner */}
        {snapshot?.daily_stats.daily_loss_locked && (
          <div className="p-4 rounded-2xl bg-rose-500/15 border border-rose-500/40 flex items-center justify-between text-xs text-rose-200">
            <div className="flex items-center gap-2.5 font-semibold">
              <AlertTriangle size={18} className="text-rose-400" />
              DAILY LOSS LIMIT TRIGGERED (-{maxDailyLossPct.toFixed(1)}%) — New entries are automatically locked until 00:00 UTC.
            </div>
            <span className="font-mono">{dailyPct.toFixed(2)}%</span>
          </div>
        )}

        {/* Row 1: KPI Cards */}
        <div className="grid grid-cols-2 lg:grid-cols-5 gap-4">
          <div className="bg-zinc-900 border border-zinc-800 rounded-2xl p-4">
            <span className="text-[10px] uppercase tracking-wider text-zinc-500">Total Equity</span>
            <p className="text-xl font-bold text-zinc-100 mt-1">
              ${(snapshot?.balance.total_equity_usdt ?? 1000).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}
            </p>
            <span className="text-[11px] text-zinc-400">
              Free Cash: ${(snapshot?.balance.free_usdt ?? 1000).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}
            </span>
          </div>

          <div className="bg-zinc-900 border border-zinc-800 rounded-2xl p-4">
            <span className="text-[10px] uppercase tracking-wider text-zinc-500">Daily PnL (UTC)</span>
            <p
              className={clsx(
                'text-xl font-bold mt-1',
                dailyPct >= 0 ? 'text-emerald-400' : 'text-rose-400'
              )}
            >
              {dailyPct >= 0 ? '+' : ''}
              {dailyPct.toFixed(2)}%
            </p>
            <span className="text-[11px] text-zinc-400">
              Realized: {(snapshot?.daily_stats.realized_pnl_usdt ?? 0) >= 0 ? '+' : ''}$
              {(snapshot?.daily_stats.realized_pnl_usdt ?? 0).toFixed(2)} ({snapshot?.daily_stats.wins ?? 0}W/
              {snapshot?.daily_stats.losses ?? 0}L)
            </span>
          </div>

          <div className="bg-zinc-900 border border-zinc-800 rounded-2xl p-4">
            <div className="flex justify-between items-center">
              <span className="text-[10px] uppercase tracking-wider text-zinc-500">Daily Loss Guard</span>
              <span className="text-[10px] font-mono text-zinc-400">Max -{maxDailyLossPct.toFixed(1)}%</span>
            </div>
            <div className="w-full bg-zinc-800 h-2 rounded-full mt-3 overflow-hidden">
              <div
                className={clsx(
                  'h-full rounded-full transition-all',
                  dailyLossUsage >= 80 ? 'bg-rose-500' : dailyLossUsage >= 40 ? 'bg-amber-500' : 'bg-emerald-500'
                )}
                style={{ width: `${Math.max(4, dailyLossUsage)}%` }}
              />
            </div>
            <span className="text-[11px] text-zinc-400 block mt-2">
              {snapshot?.daily_stats.daily_loss_locked ? 'LOCKED' : `Risk/Trade: ${((snapshot?.risk_config.max_risk_per_trade_pct ?? 0.01) * 100).toFixed(1)}%`}
            </span>
          </div>

          <div className="bg-zinc-900 border border-zinc-800 rounded-2xl p-4">
            <span className="text-[10px] uppercase tracking-wider text-zinc-500">Open Positions</span>
            <p className="text-xl font-bold text-zinc-100 mt-1">
              {snapshot?.open_positions.length ?? 0}{' '}
              <span className="text-sm font-normal text-zinc-500">
                / {snapshot?.risk_config.max_concurrent_positions ?? 3}
              </span>
            </p>
            <span className="text-[11px] text-zinc-400">OCO Hard SL/TP Protected</span>
          </div>

          <div className="bg-zinc-900 border border-zinc-800 rounded-2xl p-4">
            <span className="text-[10px] uppercase tracking-wider text-zinc-500">Pending Approvals</span>
            <p className="text-xl font-bold text-violet-400 mt-1">
              {snapshot?.pending_signals.length ?? 0}
            </p>
            <span className="text-[11px] text-zinc-400">
              Telegram: {snapshot?.telegram_enabled ? 'Connected' : 'Log-only'}
            </span>
          </div>
        </div>

        {/* Section Tabs */}
        <div className="flex flex-wrap gap-2 border-b border-zinc-800 pb-3">
          {[
            { id: 'cockpit', label: 'Live Cockpit', icon: TrendingUp },
            { id: 'backtest', label: 'Backtest Lab', icon: FlaskConical },
            { id: 'journal', label: 'Trade Journal', icon: BookOpen },
            { id: 'settings', label: 'Risk & Mode Settings', icon: Settings },
          ].map(({ id, label, icon: Icon }) => (
            <button
              key={id}
              onClick={() => {
                setTab(id as ActiveTab);
                if (id === 'journal') loadJournal();
              }}
              className={clsx(
                'px-4 py-2 rounded-xl text-xs font-semibold flex items-center gap-2 transition-colors',
                tab === id
                  ? 'bg-violet-600 text-white'
                  : 'bg-zinc-900 text-zinc-400 hover:text-zinc-200 border border-zinc-800'
              )}
            >
              <Icon size={14} /> {label}
            </button>
          ))}
        </div>

        {/* TAB 1: LIVE COCKPIT */}
        {tab === 'cockpit' && (
          <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
            {/* Left 8 cols: Chart + Open Positions */}
            <div className="lg:col-span-8 space-y-6">
              <div className="bg-zinc-900 border border-zinc-800 rounded-3xl p-5 space-y-4">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div className="flex flex-wrap items-center gap-1.5">
                    {(snapshot?.watchlist || [{ symbol: 'BTC/USDT' }, { symbol: 'ETH/USDT' }, { symbol: 'SOL/USDT' }]).map(
                      (item) => (
                        <div key={item.symbol} className="inline-flex items-center">
                          <button
                            onClick={() => setSelectedSymbol(item.symbol)}
                            className={clsx(
                              'px-3 py-1.5 rounded-l-xl text-xs font-bold transition-colors border',
                              selectedSymbol === item.symbol
                                ? 'bg-violet-600/20 text-violet-300 border-violet-500/50'
                                : 'bg-zinc-950 text-zinc-400 border-zinc-800 hover:text-zinc-200'
                            )}
                          >
                            {item.symbol.replace('/USDT', '')}
                            {snapshot?.last_prices?.[item.symbol] ? (
                              <span className="ml-1.5 font-mono text-[10px] text-zinc-400">
                                ${snapshot.last_prices[item.symbol]}
                              </span>
                            ) : null}
                          </button>
                          <button
                            onClick={() => handleRemoveWatchlist(item.symbol)}
                            title={`Remove ${item.symbol}`}
                            className="px-1.5 py-1.5 rounded-r-xl bg-zinc-950 border-y border-r border-zinc-800 text-zinc-600 hover:text-rose-400 text-xs"
                          >
                            <X size={11} />
                          </button>
                        </div>
                      )
                    )}
                    <div className="inline-flex items-center gap-1 ml-1">
                      <input
                        value={newCoin}
                        onChange={(e) => setNewCoin(e.target.value)}
                        onKeyDown={(e) => e.key === 'Enter' && handleAddWatchlist()}
                        placeholder="+ AVAX"
                        className="w-20 bg-zinc-950 border border-zinc-800 rounded-xl px-2.5 py-1.5 text-xs uppercase text-zinc-200 focus:outline-none focus:border-violet-500"
                      />
                      <button
                        onClick={handleAddWatchlist}
                        className="p-1.5 bg-zinc-800 hover:bg-zinc-700 rounded-xl text-zinc-200"
                      >
                        <Plus size={13} />
                      </button>
                    </div>
                  </div>

                  <div className="flex items-center gap-1.5">
                    {['15m', '1h', '4h'].map((tf) => (
                      <button
                        key={tf}
                        onClick={() => setTimeframe(tf)}
                        className={clsx(
                          'px-2.5 py-1 rounded-lg text-xs font-semibold',
                          timeframe === tf
                            ? 'bg-zinc-100 text-zinc-950'
                            : 'bg-zinc-950 text-zinc-400 border border-zinc-800'
                        )}
                      >
                        {tf}
                      </button>
                    ))}
                  </div>
                </div>

                <div className="flex items-center gap-4 text-[11px] text-zinc-400">
                  <span className="font-bold text-zinc-200">{selectedSymbol}</span>
                  <span className="text-violet-400">━ EMA20</span>
                  <span className="text-amber-400">━ EMA50</span>
                  <span className="text-cyan-400">┈ Intraday VWAP</span>
                  {(activePosForChart || pendingSigForChart) && (
                    <span className="text-emerald-400">• Entry / Hard SL / TP overlay active</span>
                  )}
                </div>

                <CandlestickChart
                  data={candles}
                  loading={loadingCandles}
                  activePosition={activePosForChart}
                  pendingSignal={pendingSigForChart}
                />
              </div>

              {/* Active Positions */}
              <div className="bg-zinc-900 border border-zinc-800 rounded-3xl p-5">
                <div className="flex items-center justify-between mb-4">
                  <h3 className="font-bold text-sm text-zinc-200 flex items-center gap-2">
                    <Shield size={16} className="text-emerald-400" /> Active Positions (Exchange OCO Protected)
                  </h3>
                </div>
                {!snapshot || snapshot.open_positions.length === 0 ? (
                  <p className="text-xs text-zinc-500 py-8 text-center">
                    No open positions. Waiting for a validated signal approval or Full-Auto trigger.
                  </p>
                ) : (
                  <div className="overflow-x-auto">
                    <table className="w-full text-left text-xs">
                      <thead>
                        <tr className="border-b border-zinc-800 text-zinc-500">
                          <th className="py-2.5 px-3">Symbol</th>
                          <th className="py-2.5 px-3">Strategy</th>
                          <th className="py-2.5 px-3">Entry / Mark</th>
                          <th className="py-2.5 px-3">uPnL</th>
                          <th className="py-2.5 px-3">Hard SL / TP</th>
                          <th className="py-2.5 px-3 text-right">Action</th>
                        </tr>
                      </thead>
                      <tbody>
                        {snapshot.open_positions.map((pos) => {
                          const upnl = pos.unrealized_pnl_usdt ?? 0;
                          const upnlPct = pos.unrealized_pnl_pct ?? 0;
                          return (
                            <tr key={pos.id} className="border-b border-zinc-800/50 hover:bg-zinc-950/30">
                              <td className="py-3 px-3">
                                <button
                                  onClick={() => setSelectedSymbol(pos.symbol)}
                                  className="font-bold text-zinc-100 hover:text-violet-400"
                                >
                                  {pos.symbol}
                                </button>
                                <span className="block text-[10px] text-zinc-500">
                                  Qty: {pos.quantity} (${pos.cost_usdt.toFixed(0)})
                                </span>
                              </td>
                              <td className="py-3 px-3 text-zinc-400">
                                {pos.strategy_name}
                                {pos.trailing_active && (
                                  <span className="ml-1.5 px-1.5 py-0.5 rounded bg-emerald-500/15 text-emerald-400 text-[10px] font-bold">
                                    TRAILING
                                  </span>
                                )}
                              </td>
                              <td className="py-3 px-3 font-mono">
                                <div>${pos.entry_price}</div>
                                <div className="text-[10px] text-zinc-400">Mark: ${pos.mark_price ?? pos.entry_price}</div>
                              </td>
                              <td
                                className={clsx(
                                  'py-3 px-3 font-mono font-bold',
                                  upnl >= 0 ? 'text-emerald-400' : 'text-rose-400'
                                )}
                              >
                                {upnl >= 0 ? '+' : ''}${upnl.toFixed(2)}
                                <span className="block text-[10px]">
                                  ({upnlPct >= 0 ? '+' : ''}
                                  {upnlPct.toFixed(2)}%)
                                </span>
                              </td>
                              <td className="py-3 px-3 font-mono text-[11px]">
                                <div className="text-rose-400">SL: ${pos.stop_loss}</div>
                                <div className="text-emerald-400">TP: ${pos.take_profit}</div>
                              </td>
                              <td className="py-3 px-3 text-right">
                                <button
                                  onClick={() => handleClosePosition(pos.id, pos.symbol)}
                                  className="px-3 py-1.5 bg-rose-500/15 hover:bg-rose-500/30 text-rose-300 border border-rose-500/30 rounded-lg text-[11px] font-semibold"
                                >
                                  Close
                                </button>
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>
            </div>

            {/* Right 4 cols: Hybrid Signal Approval Queue */}
            <div className="lg:col-span-4 space-y-6">
              <div className="bg-zinc-900 border border-zinc-800 rounded-3xl p-5 flex flex-col min-h-[540px]">
                <div className="flex items-center justify-between pb-3 mb-4 border-b border-zinc-800">
                  <div>
                    <h3 className="font-bold text-sm text-zinc-100 flex items-center gap-2">
                      <Activity size={16} className="text-violet-400" /> Signal Approval Queue
                    </h3>
                    <p className="text-[11px] text-zinc-400">
                      Pre-validated for 1% Risk, Net R:R ≥ 2.0 & BTC Regime
                    </p>
                  </div>
                </div>

                {!snapshot || snapshot.pending_signals.length === 0 ? (
                  <div className="flex-1 flex flex-col items-center justify-center text-center text-xs text-zinc-500 p-6 gap-2">
                    <Shield size={28} className="text-zinc-700" />
                    <p className="font-semibold text-zinc-400">No pending trade setups</p>
                    <p className="max-w-xs">
                      When a 15m MTF Pullback or Breakout passes all risk guardrails, it will appear here and ping your Telegram with 1-click Approve/Reject buttons.
                    </p>
                  </div>
                ) : (
                  <div className="space-y-4 overflow-y-auto">
                    {snapshot.pending_signals.map((sig) => (
                      <div
                        key={sig.id}
                        className="p-4 rounded-2xl bg-zinc-950 border border-zinc-800 hover:border-violet-500/40 transition-colors space-y-3"
                      >
                        <div className="flex items-center justify-between">
                          <button
                            onClick={() => setSelectedSymbol(sig.symbol)}
                            className="font-bold text-sm text-zinc-100 hover:text-violet-400"
                          >
                            {sig.symbol}
                          </button>
                          <span className="px-2 py-0.5 rounded-md bg-emerald-500/15 text-emerald-400 text-[10px] font-bold">
                            BUY • R:R {sig.risk_reward_ratio}:1
                          </span>
                        </div>

                        <div className="text-[11px] text-zinc-400">
                          Strategy: <span className="text-zinc-200 font-semibold">{sig.strategy_name}</span>
                        </div>

                        <div className="grid grid-cols-3 gap-2 text-center font-mono text-[11px]">
                          <div className="p-2 rounded-xl bg-zinc-900 border border-zinc-800">
                            <span className="block text-[9px] text-zinc-500">ENTRY</span>
                            <span className="text-sky-300 font-bold">${sig.entry_price}</span>
                          </div>
                          <div className="p-2 rounded-xl bg-zinc-900 border border-zinc-800">
                            <span className="block text-[9px] text-zinc-500">HARD SL</span>
                            <span className="text-rose-400 font-bold">${sig.stop_loss}</span>
                          </div>
                          <div className="p-2 rounded-xl bg-zinc-900 border border-zinc-800">
                            <span className="block text-[9px] text-zinc-500">TARGET TP</span>
                            <span className="text-emerald-400 font-bold">${sig.take_profit}</span>
                          </div>
                        </div>

                        <div className="flex justify-between text-[11px] text-zinc-400 bg-zinc-900/60 px-3 py-2 rounded-xl">
                          <span>Size: ${sig.suggested_notional_usdt.toFixed(0)}</span>
                          <span>Est. Risk: ${sig.estimated_risk_usdt.toFixed(2)}</span>
                        </div>

                        {sig.reasons.length > 0 && (
                          <ul className="text-[10px] text-zinc-400 space-y-0.5 list-disc list-inside">
                            {sig.reasons.map((r, i) => (
                              <li key={i}>{r}</li>
                            ))}
                          </ul>
                        )}

                        <div className="grid grid-cols-2 gap-2 pt-1">
                          <button
                            onClick={() => handleApproveSignal(sig.id)}
                            className="py-2 rounded-xl bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-bold flex items-center justify-center gap-1"
                          >
                            <Check size={14} /> Approve & Buy
                          </button>
                          <button
                            onClick={() => handleRejectSignal(sig.id)}
                            className="py-2 rounded-xl bg-zinc-900 hover:bg-rose-500/20 text-zinc-300 hover:text-rose-300 border border-zinc-800 text-xs font-semibold flex items-center justify-center gap-1"
                          >
                            <X size={14} /> Reject
                          </button>
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </div>
          </div>
        )}

        {/* TAB 2: BACKTEST LAB */}
        {tab === 'backtest' && (
          <BacktestLab
            watchlist={snapshot?.watchlist || []}
            strategies={snapshot?.available_strategies || []}
          />
        )}

        {/* TAB 3: TRADE JOURNAL */}
        {tab === 'journal' && (
          <div className="bg-zinc-900 border border-zinc-800 rounded-3xl p-6">
            <div className="flex items-center justify-between mb-4">
              <h2 className="font-bold text-sm text-zinc-100">Execution & Audit Trade Journal</h2>
              <button
                onClick={loadJournal}
                className="px-3 py-1.5 bg-zinc-950 border border-zinc-800 rounded-xl text-xs text-zinc-300 flex items-center gap-1.5"
              >
                <RefreshCw size={12} /> Refresh
              </button>
            </div>
            {journal.length === 0 ? (
              <p className="text-xs text-zinc-500 py-10 text-center">No executed trades yet.</p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead>
                    <tr className="border-b border-zinc-800 text-zinc-500">
                      <th className="py-2.5 px-3">Time (UTC)</th>
                      <th className="py-2.5 px-3">Mode</th>
                      <th className="py-2.5 px-3">Action</th>
                      <th className="py-2.5 px-3">Symbol</th>
                      <th className="py-2.5 px-3">Price</th>
                      <th className="py-2.5 px-3">Notional</th>
                      <th className="py-2.5 px-3">Fee</th>
                      <th className="py-2.5 px-3">Net PnL</th>
                      <th className="py-2.5 px-3">Reason</th>
                    </tr>
                  </thead>
                  <tbody>
                    {journal.map((j) => (
                      <tr key={j.id} className="border-b border-zinc-800/50 hover:bg-zinc-950/30">
                        <td className="py-2.5 px-3 font-mono text-[11px] text-zinc-400">
                          {j.timestamp.replace('T', ' ').slice(0, 19)}
                        </td>
                        <td className="py-2.5 px-3 text-[10px] font-bold">{j.mode}</td>
                        <td className="py-2.5 px-3">
                          <span
                            className={clsx(
                              'px-2 py-0.5 rounded text-[10px] font-bold',
                              j.action === 'BUY'
                                ? 'bg-emerald-500/15 text-emerald-400'
                                : 'bg-rose-500/15 text-rose-400'
                            )}
                          >
                            {j.action}
                          </span>
                        </td>
                        <td className="py-2.5 px-3 font-bold text-zinc-200">{j.symbol}</td>
                        <td className="py-2.5 px-3 font-mono">${j.price}</td>
                        <td className="py-2.5 px-3 font-mono">${j.notional_usdt.toFixed(2)}</td>
                        <td className="py-2.5 px-3 font-mono text-zinc-400">${j.fee_usdt.toFixed(3)}</td>
                        <td
                          className={clsx(
                            'py-2.5 px-3 font-mono font-bold',
                            j.pnl_usdt == null
                              ? 'text-zinc-500'
                              : j.pnl_usdt >= 0
                              ? 'text-emerald-400'
                              : 'text-rose-400'
                          )}
                        >
                          {j.pnl_usdt == null
                            ? '-'
                            : `${j.pnl_usdt >= 0 ? '+' : ''}$${j.pnl_usdt.toFixed(2)} (${j.pnl_pct?.toFixed(2)}%)`}
                        </td>
                        <td className="py-2.5 px-3 text-zinc-400">{j.reason}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        )}

        {/* TAB 4: RISK & MODE SETTINGS */}
        {tab === 'settings' && snapshot && riskDraft && (
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
            {/* Execution & Broker Mode */}
            <div className="bg-zinc-900 border border-zinc-800 rounded-3xl p-6 space-y-6">
              <div>
                <h3 className="font-bold text-sm text-zinc-100 mb-1">Trading Mode (Rollout Gate)</h3>
                <p className="text-xs text-zinc-400 mb-3">
                  Validate on Paper & Testnet first. LIVE requires explicit env unlock (`LIVE_TRADING_ENABLED=true`).
                </p>
                <div className="grid grid-cols-3 gap-2">
                  {(['PAPER', 'TESTNET', 'LIVE'] as const).map((m) => (
                    <button
                      key={m}
                      onClick={() => handleModeSwitch(m, undefined)}
                      className={clsx(
                        'py-2.5 rounded-xl text-xs font-bold border transition-colors',
                        snapshot.trading_mode === m
                          ? m === 'LIVE'
                            ? 'bg-rose-600 text-white border-rose-500'
                            : 'bg-violet-600 text-white border-violet-500'
                          : 'bg-zinc-950 text-zinc-400 border-zinc-800 hover:text-zinc-200'
                      )}
                    >
                      {m}
                    </button>
                  ))}
                </div>
              </div>

              <div>
                <h3 className="font-bold text-sm text-zinc-100 mb-1">Hybrid Execution Mode</h3>
                <div className="grid grid-cols-2 gap-2">
                  {(['SEMI_AUTO', 'FULL_AUTO'] as const).map((em) => (
                    <button
                      key={em}
                      onClick={() => handleModeSwitch(undefined, em)}
                      className={clsx(
                        'py-2.5 rounded-xl text-xs font-bold border transition-colors',
                        snapshot.execution_mode === em
                          ? 'bg-emerald-600 text-white border-emerald-500'
                          : 'bg-zinc-950 text-zinc-400 border-zinc-800 hover:text-zinc-200'
                      )}
                    >
                      {em === 'SEMI_AUTO' ? 'Semi-Auto (Approval)' : 'Full-Auto (Whitelisted)'}
                    </button>
                  ))}
                </div>
              </div>

              <div>
                <h3 className="font-bold text-sm text-zinc-100 mb-3">Modular Strategies</h3>
                <div className="space-y-2.5">
                  {(snapshot.available_strategies || []).map((s) => {
                    const isActive = snapshot.active_strategies.includes(s.name);
                    const isAuto = snapshot.full_auto_strategies.includes(s.name);
                    return (
                      <div
                        key={s.name}
                        className="p-3.5 rounded-2xl bg-zinc-950 border border-zinc-800 flex items-center justify-between gap-3"
                      >
                        <div>
                          <p className="text-xs font-bold text-zinc-200">{s.display_name}</p>
                          <p className="text-[11px] text-zinc-500">{s.description}</p>
                        </div>
                        <div className="flex items-center gap-3 text-[11px] shrink-0">
                          <label className="flex items-center gap-1.5 cursor-pointer text-zinc-300">
                            <input
                              type="checkbox"
                              checked={isActive}
                              onChange={() => handleToggleStrategy(s.name, 'active')}
                              className="accent-violet-500"
                            />
                            Scan
                          </label>
                          <label className="flex items-center gap-1.5 cursor-pointer text-emerald-400">
                            <input
                              type="checkbox"
                              checked={isAuto}
                              onChange={() => handleToggleStrategy(s.name, 'full_auto')}
                              className="accent-emerald-500"
                            />
                            Auto
                          </label>
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>

              {snapshot.trading_mode === 'PAPER' && (
                <div className="pt-2 border-t border-zinc-800 flex items-center justify-between">
                  <span className="text-xs text-zinc-400">Reset Paper Account to $1,000 USDT</span>
                  <button
                    onClick={async () => {
                      await daytradeApi.resetPaper(1000);
                      await loadSnapshot();
                      showToast('ok', 'Paper balance reset to $1,000 USDT.');
                    }}
                    className="px-3 py-1.5 rounded-xl bg-zinc-800 hover:bg-zinc-700 text-xs font-semibold text-zinc-200 flex items-center gap-1.5"
                  >
                    <Trash2 size={12} /> Reset Paper
                  </button>
                </div>
              )}
            </div>

            {/* Conservative Pro Risk Guardrails */}
            <div className="bg-zinc-900 border border-zinc-800 rounded-3xl p-6 space-y-4">
              <h3 className="font-bold text-sm text-zinc-100">Conservative Pro Risk Guardrails</h3>
              <div className="grid grid-cols-2 gap-4 text-xs">
                <div>
                  <label className="block text-zinc-400 mb-1">Max Risk / Trade (%)</label>
                  <input
                    type="number"
                    step="0.1"
                    value={Number((riskDraft.max_risk_per_trade_pct * 100).toFixed(2))}
                    onChange={(e) =>
                      setRiskDraft({ ...riskDraft, max_risk_per_trade_pct: Number(e.target.value) / 100 })
                    }
                    className="w-full bg-zinc-950 border border-zinc-800 rounded-xl px-3 py-2 text-zinc-200"
                  />
                </div>
                <div>
                  <label className="block text-zinc-400 mb-1">Max Concurrent Positions</label>
                  <input
                    type="number"
                    value={riskDraft.max_concurrent_positions}
                    onChange={(e) =>
                      setRiskDraft({ ...riskDraft, max_concurrent_positions: Number(e.target.value) })
                    }
                    className="w-full bg-zinc-950 border border-zinc-800 rounded-xl px-3 py-2 text-zinc-200"
                  />
                </div>
                <div>
                  <label className="block text-zinc-400 mb-1">Daily Loss Limit (%)</label>
                  <input
                    type="number"
                    step="0.5"
                    value={Number((riskDraft.daily_loss_limit_pct * 100).toFixed(2))}
                    onChange={(e) =>
                      setRiskDraft({ ...riskDraft, daily_loss_limit_pct: Number(e.target.value) / 100 })
                    }
                    className="w-full bg-zinc-950 border border-zinc-800 rounded-xl px-3 py-2 text-zinc-200"
                  />
                </div>
                <div>
                  <label className="block text-zinc-400 mb-1">Min Net R:R (after fees)</label>
                  <input
                    type="number"
                    step="0.1"
                    value={riskDraft.min_rr_ratio}
                    onChange={(e) => setRiskDraft({ ...riskDraft, min_rr_ratio: Number(e.target.value) })}
                    className="w-full bg-zinc-950 border border-zinc-800 rounded-xl px-3 py-2 text-zinc-200"
                  />
                </div>
                <div>
                  <label className="block text-zinc-400 mb-1">Trailing Activation (R)</label>
                  <input
                    type="number"
                    step="0.25"
                    value={riskDraft.trailing_activation_r}
                    onChange={(e) =>
                      setRiskDraft({ ...riskDraft, trailing_activation_r: Number(e.target.value) })
                    }
                    className="w-full bg-zinc-950 border border-zinc-800 rounded-xl px-3 py-2 text-zinc-200"
                  />
                </div>
                <div>
                  <label className="block text-zinc-400 mb-1">Trailing ATR Multiplier</label>
                  <input
                    type="number"
                    step="0.25"
                    value={riskDraft.trailing_atr_mult}
                    onChange={(e) =>
                      setRiskDraft({ ...riskDraft, trailing_atr_mult: Number(e.target.value) })
                    }
                    className="w-full bg-zinc-950 border border-zinc-800 rounded-xl px-3 py-2 text-zinc-200"
                  />
                </div>
              </div>

              <label className="flex items-center gap-2 text-xs text-zinc-300 cursor-pointer pt-1">
                <input
                  type="checkbox"
                  checked={riskDraft.require_btc_regime}
                  onChange={(e) => setRiskDraft({ ...riskDraft, require_btc_regime: e.target.checked })}
                  className="accent-violet-500"
                />
                Require BTC Regime Filter (Block altcoin longs when BTC dumps)
              </label>

              <button
                onClick={handleSaveRisk}
                className="w-full py-2.5 bg-violet-600 hover:bg-violet-500 text-white rounded-xl text-xs font-bold"
              >
                Save Risk Guardrails
              </button>
            </div>
          </div>
        )}
      </main>
    </div>
  );
}
