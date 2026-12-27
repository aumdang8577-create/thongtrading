/** Typed client for the Unified Crypto Spot Day-Trading Backend API & WebSocket. */

export const API_BASE = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000';

export function getWsUrl(): string {
  const base = API_BASE.replace(/^http/, 'ws');
  return `${base}/ws/daytrade`;
}

export interface RiskConfig {
  max_risk_per_trade_pct: number;
  max_concurrent_positions: number;
  daily_loss_limit_pct: number;
  min_rr_ratio: number;
  fee_rate: number;
  slippage_rate: number;
  max_position_pct: number;
  min_notional_usdt: number;
  trailing_activation_r: number;
  trailing_atr_mult: number;
  require_btc_regime: boolean;
}

export interface WatchlistEntry {
  symbol: string;
  enabled: boolean;
  timeframe: string;
  created_at: string;
}

export interface TradeSignal {
  id: string;
  symbol: string;
  strategy_name: string;
  timeframe: string;
  side: string;
  entry_price: number;
  stop_loss: number;
  take_profit: number;
  atr: number;
  risk_reward_ratio: number;
  confidence: number;
  reasons: string[];
  btc_regime_ok: boolean;
  status: string;
  created_at: string;
  expires_at?: string;
  suggested_quantity: number;
  suggested_notional_usdt: number;
  estimated_risk_usdt: number;
}

export interface PositionItem {
  id: string;
  symbol: string;
  strategy_name: string;
  mode: string;
  entry_price: number;
  mark_price?: number;
  quantity: number;
  cost_usdt: number;
  entry_fee_usdt: number;
  stop_loss: number;
  take_profit: number;
  initial_stop_loss: number;
  highest_price: number;
  oco_order_id?: string;
  status: string;
  trailing_active: boolean;
  opened_at: string;
  closed_at?: string;
  exit_price?: number;
  exit_reason?: string;
  realized_pnl_usdt: number;
  realized_pnl_pct: number;
  unrealized_pnl_usdt?: number;
  unrealized_pnl_pct?: number;
}

export interface DailyStats {
  date_utc: string;
  starting_equity: number;
  current_equity: number;
  realized_pnl_usdt: number;
  daily_pnl_pct: number;
  trades_count: number;
  wins: number;
  losses: number;
  daily_loss_locked: boolean;
}

export interface StrategyMeta {
  name: string;
  display_name: string;
  description: string;
  default_params: Record<string, number>;
}

export interface DayTradeSnapshot {
  trading_mode: 'PAPER' | 'TESTNET' | 'LIVE';
  execution_mode: 'SEMI_AUTO' | 'FULL_AUTO';
  paused: boolean;
  btc_regime_ok: boolean;
  telegram_enabled?: boolean;
  last_scan_at?: string | null;
  balance: {
    free_usdt: number;
    total_equity_usdt: number;
    assets: Record<string, number>;
  };
  daily_stats: DailyStats;
  risk_config: RiskConfig;
  active_strategies: string[];
  full_auto_strategies: string[];
  open_positions: PositionItem[];
  pending_signals: TradeSignal[];
  watchlist: WatchlistEntry[];
  last_prices: Record<string, number>;
  available_strategies?: StrategyMeta[];
}

export interface CandlePoint {
  time: number;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
}

export interface LinePoint {
  time: number;
  value: number;
}

export interface CandlesResponse {
  symbol: string;
  timeframe: string;
  candles: CandlePoint[];
  ema20: LinePoint[];
  ema50: LinePoint[];
  vwap: LinePoint[];
}

export interface JournalEntry {
  id: number;
  timestamp: string;
  mode: string;
  symbol: string;
  strategy_name: string;
  action: string;
  price: number;
  quantity: number;
  notional_usdt: number;
  fee_usdt: number;
  pnl_usdt?: number | null;
  pnl_pct?: number | null;
  reason: string;
}

export interface BacktestMetrics {
  initial_capital: number;
  final_equity: number;
  net_profit_usdt: number;
  total_return_pct: number;
  total_trades: number;
  wins: number;
  losses: number;
  win_rate_pct: number;
  profit_factor: number;
  expectancy_usdt: number;
  avg_r_multiple: number;
  max_drawdown_pct: number;
  sharpe_ratio: number;
  total_fees_usdt: number;
  daily_loss_lock_days: number;
  live_ready: boolean;
  readiness_reasons: string[];
}

export interface BacktestResponse {
  id?: number;
  symbol: string;
  strategy_name: string;
  timeframe: string;
  start_time: string;
  end_time: string;
  metrics: BacktestMetrics;
  walk_forward?: {
    in_sample: BacktestMetrics;
    out_of_sample: BacktestMetrics;
    oos_passed: boolean;
    verdict_reasons: string[];
  } | null;
  equity_curve?: { timestamp: string; equity: number }[];
}

async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers: {
      'Content-Type': 'application/json',
      ...(init?.headers || {}),
    },
  });
  if (!res.ok) {
    let msg = `Request failed (${res.status})`;
    try {
      const body = await res.json();
      if (body?.detail) msg = String(body.detail);
    } catch {
      // ignore non-json error body
    }
    throw new Error(msg);
  }
  return res.json() as Promise<T>;
}

export const daytradeApi = {
  getStatus: () => apiFetch<DayTradeSnapshot>('/api/daytrade/status'),
  triggerScan: () => apiFetch<Record<string, unknown>>('/api/daytrade/scan', { method: 'POST' }),
  updateMode: (payload: {
    trading_mode?: 'PAPER' | 'TESTNET' | 'LIVE';
    execution_mode?: 'SEMI_AUTO' | 'FULL_AUTO';
    live_confirmed?: boolean;
    active_strategies?: string[];
    full_auto_strategies?: string[];
  }) => apiFetch<Record<string, unknown>>('/api/daytrade/mode', { method: 'POST', body: JSON.stringify(payload) }),
  setPaused: (paused: boolean) =>
    apiFetch<{ paused: boolean }>('/api/daytrade/pause', { method: 'POST', body: JSON.stringify({ paused }) }),
  killSwitch: () => apiFetch<Record<string, unknown>>('/api/daytrade/kill-switch', { method: 'POST' }),
  resetPaper: (initial_usdt: number) =>
    apiFetch<Record<string, unknown>>('/api/daytrade/paper/reset', {
      method: 'POST',
      body: JSON.stringify({ initial_usdt }),
    }),
  addWatchlist: (symbol: string) =>
    apiFetch<WatchlistEntry>('/api/daytrade/watchlist', {
      method: 'POST',
      body: JSON.stringify({ symbol, enabled: true, timeframe: '15m' }),
    }),
  removeWatchlist: (symbol: string) =>
    apiFetch<{ ok: boolean }>(`/api/daytrade/watchlist/${encodeURIComponent(symbol)}`, { method: 'DELETE' }),
  approveSignal: (id: string) =>
    apiFetch<PositionItem>(`/api/daytrade/signals/${id}/approve`, { method: 'POST' }),
  rejectSignal: (id: string) =>
    apiFetch<{ ok: boolean }>(`/api/daytrade/signals/${id}/reject`, { method: 'POST' }),
  closePosition: (id: string) =>
    apiFetch<PositionItem>(`/api/daytrade/positions/${id}/close`, { method: 'POST' }),
  getJournal: (limit = 50) => apiFetch<JournalEntry[]>(`/api/daytrade/journal?limit=${limit}`),
  updateRisk: (cfg: RiskConfig) =>
    apiFetch<RiskConfig>('/api/daytrade/risk', { method: 'PUT', body: JSON.stringify(cfg) }),
  getCandles: (symbol: string, timeframe = '15m', days = 3) =>
    apiFetch<CandlesResponse>(
      `/api/daytrade/candles?symbol=${encodeURIComponent(symbol)}&timeframe=${timeframe}&days=${days}`
    ),
  listBacktests: () => apiFetch<any[]>('/api/daytrade/backtests'),
  runBacktest: (payload: {
    symbol: string;
    strategy_name: string;
    days: number;
    initial_capital: number;
    walk_forward: boolean;
  }) =>
    apiFetch<BacktestResponse>('/api/daytrade/backtests/run', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
};
