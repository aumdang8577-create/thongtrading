'use client';

import { useState, useEffect } from 'react';
import { FlaskConical, Play, CheckCircle2, XCircle, Loader2 } from 'lucide-react';
import {
  AreaChart,
  Area,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  ResponsiveContainer,
} from 'recharts';
import clsx from 'clsx';
import {
  daytradeApi,
  type BacktestResponse,
  type StrategyMeta,
  type WatchlistEntry,
} from '@/lib/daytradeApi';

interface BacktestLabProps {
  watchlist: WatchlistEntry[];
  strategies: StrategyMeta[];
}

export function BacktestLab({ watchlist, strategies }: BacktestLabProps) {
  const [symbol, setSymbol] = useState(watchlist[0]?.symbol || 'BTC/USDT');
  const [strategyName, setStrategyName] = useState(
    strategies[0]?.name || 'mtf_trend_pullback'
  );
  const [days, setDays] = useState(30);
  const [capital, setCapital] = useState(1000);
  const [walkForward, setWalkForward] = useState(true);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<BacktestResponse | null>(null);
  const [history, setHistory] = useState<any[]>([]);

  const loadHistory = async () => {
    try {
      setHistory(await daytradeApi.listBacktests());
    } catch {
      // backend offline
    }
  };

  useEffect(() => {
    loadHistory();
  }, []);

  const handleRun = async () => {
    setRunning(true);
    setError(null);
    try {
      const res = await daytradeApi.runBacktest({
        symbol,
        strategy_name: strategyName,
        days,
        initial_capital: capital,
        walk_forward: walkForward,
      });
      setResult(res);
      await loadHistory();
    } catch (e: any) {
      setError(e?.message || 'Backtest failed');
    }
    setRunning(false);
  };

  return (
    <div className="space-y-6">
      {/* Controls */}
      <div className="bg-zinc-900 border border-zinc-800 rounded-3xl p-6">
        <div className="flex flex-wrap items-center justify-between gap-4 mb-5">
          <div>
            <h2 className="font-bold text-base text-zinc-100 flex items-center gap-2">
              <FlaskConical size={18} className="text-violet-400" /> Realistic Spot Backtest & Walk-Forward Lab
            </h2>
            <p className="text-xs text-zinc-400">
              Simulates next-bar Open fill, 0.10%/side Binance Spot fees, 0.05% slippage, conservative SL-first tie-breaker, and -3% daily loss lock.
            </p>
          </div>
          <button
            onClick={handleRun}
            disabled={running}
            className="bg-violet-600 hover:bg-violet-500 disabled:opacity-50 text-white px-5 py-2.5 rounded-xl text-xs font-semibold flex items-center gap-2 transition-colors"
          >
            {running ? <Loader2 size={14} className="animate-spin" /> : <Play size={14} />}
            {running ? 'Running Backtest...' : 'Run Realistic Backtest'}
          </button>
        </div>

        <div className="grid grid-cols-2 md:grid-cols-5 gap-4 text-xs">
          <div>
            <label className="block text-zinc-400 mb-1">Symbol</label>
            <select
              value={symbol}
              onChange={(e) => setSymbol(e.target.value)}
              className="w-full bg-zinc-950 border border-zinc-800 rounded-xl px-3 py-2 text-zinc-200"
            >
              {(watchlist.length ? watchlist.map((w) => w.symbol) : ['BTC/USDT', 'ETH/USDT', 'SOL/USDT']).map(
                (sym) => (
                  <option key={sym} value={sym}>
                    {sym}
                  </option>
                )
              )}
            </select>
          </div>
          <div>
            <label className="block text-zinc-400 mb-1">Strategy</label>
            <select
              value={strategyName}
              onChange={(e) => setStrategyName(e.target.value)}
              className="w-full bg-zinc-950 border border-zinc-800 rounded-xl px-3 py-2 text-zinc-200"
            >
              {(strategies.length
                ? strategies
                : [
                    { name: 'mtf_trend_pullback', display_name: 'MTF Trend Pullback' },
                    { name: 'volatility_breakout', display_name: 'Volatility Breakout' },
                    { name: 'mean_reversion_bounce', display_name: 'Mean Reversion Bounce' },
                  ]
              ).map((s) => (
                <option key={s.name} value={s.name}>
                  {s.display_name}
                </option>
              ))}
            </select>
          </div>
          <div>
            <label className="block text-zinc-400 mb-1">Lookback Days</label>
            <select
              value={days}
              onChange={(e) => setDays(Number(e.target.value))}
              className="w-full bg-zinc-950 border border-zinc-800 rounded-xl px-3 py-2 text-zinc-200"
            >
              {[14, 30, 60, 90].map((d) => (
                <option key={d} value={d}>
                  {d} days (15m)
                </option>
              ))}
            </select>
          </div>
          <div>
            <label className="block text-zinc-400 mb-1">Initial Capital (USDT)</label>
            <input
              type="number"
              value={capital}
              onChange={(e) => setCapital(Number(e.target.value))}
              className="w-full bg-zinc-950 border border-zinc-800 rounded-xl px-3 py-2 text-zinc-200"
            />
          </div>
          <div className="flex items-end pb-2">
            <label className="flex items-center gap-2 cursor-pointer text-zinc-300">
              <input
                type="checkbox"
                checked={walkForward}
                onChange={(e) => setWalkForward(e.target.checked)}
                className="accent-violet-500"
              />
              Walk-Forward 70/30 OOS
            </label>
          </div>
        </div>

        {error && (
          <div className="mt-4 p-3 rounded-xl bg-rose-500/10 border border-rose-500/30 text-rose-300 text-xs">
            {error}
          </div>
        )}
      </div>

      {/* Latest Result */}
      {result && (
        <div className="bg-zinc-900 border border-zinc-800 rounded-3xl p-6 space-y-6">
          <div className="flex flex-wrap items-center justify-between gap-4">
            <div>
              <h3 className="font-bold text-sm text-zinc-100">
                {result.symbol} — {result.strategy_name} ({result.timeframe})
              </h3>
              <p className="text-[11px] text-zinc-400">
                {result.metrics.readiness_reasons.join(' • ')}
              </p>
            </div>
            <div className="flex items-center gap-2">
              <span
                className={clsx(
                  'px-3 py-1 rounded-full text-xs font-bold flex items-center gap-1.5 border',
                  result.metrics.live_ready
                    ? 'bg-emerald-500/10 text-emerald-400 border-emerald-500/30'
                    : 'bg-rose-500/10 text-rose-400 border-rose-500/30'
                )}
              >
                {result.metrics.live_ready ? <CheckCircle2 size={14} /> : <XCircle size={14} />}
                Live Gate: {result.metrics.live_ready ? 'PASS' : 'FAIL'}
              </span>
              {result.walk_forward && (
                <span
                  className={clsx(
                    'px-3 py-1 rounded-full text-xs font-bold border',
                    result.walk_forward.oos_passed
                      ? 'bg-emerald-500/10 text-emerald-400 border-emerald-500/30'
                      : 'bg-amber-500/10 text-amber-400 border-amber-500/30'
                  )}
                >
                  OOS Walk-Forward: {result.walk_forward.oos_passed ? 'PASS' : 'FAIL'}
                </span>
              )}
            </div>
          </div>

          <div className="grid grid-cols-2 md:grid-cols-6 gap-3">
            {[
              {
                label: 'Net Profit',
                val: `${result.metrics.net_profit_usdt >= 0 ? '+' : ''}$${result.metrics.net_profit_usdt.toFixed(2)}`,
                sub: `${result.metrics.total_return_pct >= 0 ? '+' : ''}${result.metrics.total_return_pct.toFixed(2)}%`,
                tone: result.metrics.net_profit_usdt >= 0 ? 'text-emerald-400' : 'text-rose-400',
              },
              {
                label: 'Profit Factor',
                val: result.metrics.profit_factor.toFixed(2),
                sub: 'Gate >= 1.30',
                tone: result.metrics.profit_factor >= 1.3 ? 'text-emerald-400' : 'text-amber-400',
              },
              {
                label: 'Win Rate',
                val: `${result.metrics.win_rate_pct.toFixed(1)}%`,
                sub: `${result.metrics.wins}W / ${result.metrics.losses}L (${result.metrics.total_trades})`,
                tone: 'text-zinc-100',
              },
              {
                label: 'Max Drawdown',
                val: `-${result.metrics.max_drawdown_pct.toFixed(2)}%`,
                sub: 'Gate <= 15%',
                tone: result.metrics.max_drawdown_pct <= 15 ? 'text-zinc-100' : 'text-rose-400',
              },
              {
                label: 'Avg R / Sharpe',
                val: `${result.metrics.avg_r_multiple.toFixed(2)}R`,
                sub: `Sharpe ${result.metrics.sharpe_ratio.toFixed(2)}`,
                tone: 'text-violet-300',
              },
              {
                label: 'Total Fees Paid',
                val: `$${result.metrics.total_fees_usdt.toFixed(2)}`,
                sub: `Lock days: ${result.metrics.daily_loss_lock_days}`,
                tone: 'text-zinc-300',
              },
            ].map((card) => (
              <div key={card.label} className="bg-zinc-950 border border-zinc-800 rounded-2xl p-4">
                <span className="text-[10px] uppercase tracking-wider text-zinc-500">{card.label}</span>
                <p className={clsx('text-lg font-bold mt-1', card.tone)}>{card.val}</p>
                <span className="text-[10px] text-zinc-500">{card.sub}</span>
              </div>
            ))}
          </div>

          {result.equity_curve && result.equity_curve.length > 0 && (
            <div className="h-56">
              <ResponsiveContainer width="100%" height="100%">
                <AreaChart data={result.equity_curve}>
                  <defs>
                    <linearGradient id="eqGrad" x1="0" y1="0" x2="0" y2="1">
                      <stop offset="5%" stopColor="#10b981" stopOpacity={0.25} />
                      <stop offset="95%" stopColor="#10b981" stopOpacity={0} />
                    </linearGradient>
                  </defs>
                  <CartesianGrid strokeDasharray="3 3" stroke="#27272a" />
                  <XAxis dataKey="timestamp" hide />
                  <YAxis domain={['dataMin - 20', 'dataMax + 20']} stroke="#71717a" fontSize={10} />
                  <Tooltip
                    contentStyle={{ backgroundColor: '#18181b', borderColor: '#27272a', fontSize: 11 }}
                  />
                  <Area type="monotone" dataKey="equity" stroke="#10b981" strokeWidth={2} fill="url(#eqGrad)" />
                </AreaChart>
              </ResponsiveContainer>
            </div>
          )}
        </div>
      )}

      {/* Saved Runs Table */}
      <div className="bg-zinc-900 border border-zinc-800 rounded-3xl p-6">
        <h3 className="font-bold text-sm text-zinc-200 mb-4">Saved Backtest Runs</h3>
        {history.length === 0 ? (
          <p className="text-xs text-zinc-500 py-6 text-center">No backtest runs saved yet.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead>
                <tr className="border-b border-zinc-800 text-zinc-500">
                  <th className="py-2.5 px-3">Symbol</th>
                  <th className="py-2.5 px-3">Strategy</th>
                  <th className="py-2.5 px-3">Trades</th>
                  <th className="py-2.5 px-3">Win Rate</th>
                  <th className="py-2.5 px-3">Net Return</th>
                  <th className="py-2.5 px-3">PF</th>
                  <th className="py-2.5 px-3">Max DD</th>
                  <th className="py-2.5 px-3 text-right">Live Gate</th>
                </tr>
              </thead>
              <tbody>
                {history.map((run) => (
                  <tr key={run.id} className="border-b border-zinc-800/50 hover:bg-zinc-950/30">
                    <td className="py-2.5 px-3 font-bold text-zinc-200">{run.symbol}</td>
                    <td className="py-2.5 px-3 text-zinc-400">{run.strategy_name}</td>
                    <td className="py-2.5 px-3">{run.metrics?.total_trades ?? 0}</td>
                    <td className="py-2.5 px-3">{run.metrics?.win_rate_pct ?? 0}%</td>
                    <td
                      className={clsx(
                        'py-2.5 px-3 font-semibold',
                        (run.metrics?.total_return_pct ?? 0) >= 0 ? 'text-emerald-400' : 'text-rose-400'
                      )}
                    >
                      {(run.metrics?.total_return_pct ?? 0) >= 0 ? '+' : ''}
                      {run.metrics?.total_return_pct ?? 0}%
                    </td>
                    <td className="py-2.5 px-3">{run.metrics?.profit_factor ?? 0}</td>
                    <td className="py-2.5 px-3 text-rose-300">-{run.metrics?.max_drawdown_pct ?? 0}%</td>
                    <td className="py-2.5 px-3 text-right">
                      <span
                        className={clsx(
                          'px-2 py-0.5 rounded-md text-[10px] font-bold',
                          run.live_ready
                            ? 'bg-emerald-500/10 text-emerald-400'
                            : 'bg-rose-500/10 text-rose-400'
                        )}
                      >
                        {run.live_ready ? 'PASS' : 'FAIL'}
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
