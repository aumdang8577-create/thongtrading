import { useState } from 'react'
import { TrendingUp, Activity, Shield, Percent, Play, Square, Settings, RefreshCw, BarChart2, DollarSign } from 'lucide-react'

// Mock data matching the trading engine configuration
const mockConfig = {
  exchange: "binance",
  trading: {
    symbol: "BTC/USDT",
    timeframe: "1h",
    limit: 500
  },
  strategy: {
    ema_window: 200,
    rsi_window: 14,
    rsi_oversold: 30,
    rsi_overbought: 70
  }
}

const mockStats = {
  totalReturn: 24.50,
  maxDrawdown: 8.20,
  winRate: 68.2,
  sharpeRatio: 1.85,
  totalTrades: 42
}

const mockRecentTrades = [
  { id: 1, type: "BUY", price: 62450.00, time: "2026-07-12 09:30", symbol: "BTC/USDT" },
  { id: 2, type: "SELL", price: 63100.50, time: "2026-07-12 05:15", symbol: "BTC/USDT" },
  { id: 3, type: "BUY", price: 61890.00, time: "2026-07-11 22:00", symbol: "BTC/USDT" },
  { id: 4, type: "SELL", price: 62200.00, time: "2026-07-11 18:45", symbol: "BTC/USDT" }
]

function App() {
  const [isRunning, setIsRunning] = useState(false)
  const [status, setStatus] = useState("Idle")

  const handleStart = () => {
    setIsRunning(true)
    setStatus("Running Paper Trading...")
  }

  const handleStop = () => {
    setIsRunning(false)
    setStatus("Idle")
  }

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100 font-sans antialiased">
      {/* Header */}
      <header className="border-b border-slate-800 bg-slate-900/50 backdrop-blur-md sticky top-0 z-50">
        <div className="max-w-7xl mx-auto px-6 py-4 flex items-center justify-between">
          <div className="flex items-center gap-3">
            <div className="p-2.5 bg-violet-600/10 border border-violet-500/30 rounded-xl text-violet-400">
              <TrendingUp size={24} className="animate-pulse" />
            </div>
            <div>
              <h1 className="text-xl font-bold bg-clip-text text-transparent bg-gradient-to-r from-violet-400 via-pink-400 to-indigo-400">
                Sian Trading App
              </h1>
              <p className="text-xs text-slate-400">Algorithmic Trading Dashboard</p>
            </div>
          </div>
          <div className="flex items-center gap-3">
            <div className={`px-3 py-1.5 rounded-full text-xs font-semibold flex items-center gap-2 border ${
              isRunning 
                ? "bg-emerald-500/10 border-emerald-500/30 text-emerald-400" 
                : "bg-slate-800 border-slate-700 text-slate-400"
            }`}>
              <span className={`w-2 h-2 rounded-full ${isRunning ? "bg-emerald-500 animate-ping" : "bg-slate-500"}`}></span>
              Status: {status}
            </div>
            {isRunning ? (
              <button 
                onClick={handleStop}
                className="flex items-center gap-2 bg-red-600 hover:bg-red-500 active:bg-red-700 text-white px-4 py-2 rounded-xl text-sm font-medium transition-all shadow-lg shadow-red-600/20"
              >
                <Square size={16} /> Stop Engine
              </button>
            ) : (
              <button 
                onClick={handleStart}
                className="flex items-center gap-2 bg-violet-600 hover:bg-violet-500 active:bg-violet-700 text-white px-4 py-2 rounded-xl text-sm font-medium transition-all shadow-lg shadow-violet-600/20 hover:scale-[1.02]"
              >
                <Play size={16} /> Run Paper Trade
              </button>
            )}
          </div>
        </div>
      </header>

      {/* Main Content */}
      <main className="max-w-7xl mx-auto px-6 py-8 grid grid-cols-1 lg:grid-cols-3 gap-8">
        
        {/* Left Side: Stats Grid & Settings */}
        <div className="lg:col-span-2 space-y-8">
          
          {/* Key Metrics Cards */}
          <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
            <div className="bg-slate-900 border border-slate-800 rounded-2xl p-5 hover:border-violet-500/30 transition-all group">
              <div className="flex justify-between items-start text-violet-400 mb-3">
                <BarChart2 size={20} />
                <span className="text-[10px] uppercase font-bold text-slate-500 tracking-wider">Total Return</span>
              </div>
              <p className="text-2xl font-bold text-emerald-400">+{mockStats.totalReturn}%</p>
              <span className="text-[10px] text-slate-400 group-hover:text-violet-400 transition-colors">Cumulative Net Profit</span>
            </div>

            <div className="bg-slate-900 border border-slate-800 rounded-2xl p-5 hover:border-violet-500/30 transition-all group">
              <div className="flex justify-between items-start text-pink-400 mb-3">
                <Percent size={20} />
                <span className="text-[10px] uppercase font-bold text-slate-500 tracking-wider">Win Rate</span>
              </div>
              <p className="text-2xl font-bold text-slate-100">{mockStats.winRate}%</p>
              <span className="text-[10px] text-slate-400 group-hover:text-pink-400 transition-colors">From {mockStats.totalTrades} Trades</span>
            </div>

            <div className="bg-slate-900 border border-slate-800 rounded-2xl p-5 hover:border-violet-500/30 transition-all group">
              <div className="flex justify-between items-start text-amber-400 mb-3">
                <Shield size={20} />
                <span className="text-[10px] uppercase font-bold text-slate-500 tracking-wider">Max Drawdown</span>
              </div>
              <p className="text-2xl font-bold text-rose-400">-{mockStats.maxDrawdown}%</p>
              <span className="text-[10px] text-slate-400 group-hover:text-amber-400 transition-colors">Peak-to-Trough Decline</span>
            </div>

            <div className="bg-slate-900 border border-slate-800 rounded-2xl p-5 hover:border-violet-500/30 transition-all group">
              <div className="flex justify-between items-start text-indigo-400 mb-3">
                <DollarSign size={20} />
                <span className="text-[10px] uppercase font-bold text-slate-500 tracking-wider">Sharpe Ratio</span>
              </div>
              <p className="text-2xl font-bold text-slate-100">{mockStats.sharpeRatio}</p>
              <span className="text-[10px] text-slate-400 group-hover:text-indigo-400 transition-colors">Risk-Adjusted Return</span>
            </div>
          </div>

          {/* Chart Section Placeholder */}
          <div className="bg-slate-900 border border-slate-800 rounded-3xl p-6 relative overflow-hidden">
            <div className="absolute inset-0 bg-gradient-to-b from-violet-600/5 to-transparent pointer-events-none"></div>
            <div className="flex justify-between items-center mb-6">
              <div>
                <h3 className="font-bold text-lg text-slate-200">Active Signals & Price Activity</h3>
                <p className="text-xs text-slate-400">Backtesting simulation visualizing entry/exit indicators</p>
              </div>
              <span className="text-xs bg-slate-800 border border-slate-700 px-3 py-1 rounded-full text-slate-300 flex items-center gap-1.5">
                <Activity size={12} className="text-emerald-400" /> Real-time
              </span>
            </div>
            
            {/* Mock Chart Area */}
            <div className="h-64 rounded-2xl border border-dashed border-slate-800 bg-slate-950/50 flex flex-col items-center justify-center p-8 text-center gap-3">
              <div className="p-4 bg-slate-900 rounded-full border border-slate-800 text-slate-400">
                <BarChart2 size={32} />
              </div>
              <div>
                <p className="text-sm font-semibold text-slate-300">Strategy Chart Visualizer</p>
                <p className="text-xs text-slate-500 max-w-sm mt-1">Connect the trading engine locally or launch paper trading to generate real-time metrics.</p>
              </div>
            </div>
          </div>
        </div>

        {/* Right Side: Configuration & Trade Logs */}
        <div className="space-y-8">
          
          {/* Active Settings */}
          <div className="bg-slate-900 border border-slate-800 rounded-3xl p-6">
            <div className="flex items-center justify-between pb-4 mb-4 border-b border-slate-800">
              <h3 className="font-bold flex items-center gap-2 text-slate-200">
                <Settings size={18} className="text-violet-400" /> Active Strategy config
              </h3>
              <button className="text-slate-400 hover:text-white transition-colors">
                <RefreshCw size={14} />
              </button>
            </div>

            <div className="space-y-4">
              <div>
                <span className="text-[10px] text-slate-500 uppercase tracking-wider block mb-1">Target Pair & Exchange</span>
                <div className="flex justify-between text-sm">
                  <span className="text-slate-200 font-semibold">{mockConfig.trading.symbol}</span>
                  <span className="text-slate-400 capitalize">{mockConfig.exchange} ({mockConfig.trading.timeframe})</span>
                </div>
              </div>
              <div>
                <span className="text-[10px] text-slate-500 uppercase tracking-wider block mb-1">Indicators</span>
                <ul className="space-y-2 text-xs text-slate-300">
                  <li className="flex justify-between p-2 bg-slate-950/40 rounded-lg">
                    <span>EMA Trend Filter</span>
                    <span className="font-semibold text-slate-200">{mockConfig.strategy.ema_window} Period</span>
                  </li>
                  <li className="flex justify-between p-2 bg-slate-950/40 rounded-lg">
                    <span>RSI Oscillator</span>
                    <span className="font-semibold text-slate-200">{mockConfig.strategy.rsi_window} Period</span>
                  </li>
                  <li className="flex justify-between p-2 bg-slate-950/40 rounded-lg">
                    <span>Oversold / Overbought</span>
                    <span className="font-semibold text-slate-200">{mockConfig.strategy.rsi_oversold} / {mockConfig.strategy.rsi_overbought}</span>
                  </li>
                </ul>
              </div>
            </div>
          </div>

          {/* Trade logs */}
          <div className="bg-slate-900 border border-slate-800 rounded-3xl p-6">
            <h3 className="font-bold text-slate-200 mb-4 flex items-center gap-2">
              <Activity size={18} className="text-pink-400" /> Recent Activity Log
            </h3>
            
            <div className="space-y-3">
              {mockRecentTrades.map(trade => (
                <div key={trade.id} className="p-3.5 bg-slate-950/40 border border-slate-800/80 rounded-2xl flex items-center justify-between hover:border-slate-800 transition-colors">
                  <div className="flex items-center gap-3">
                    <span className={`px-2.5 py-1 rounded-lg text-[10px] font-bold ${
                      trade.type === "BUY" 
                        ? "bg-emerald-500/10 text-emerald-400 border border-emerald-500/20" 
                        : "bg-rose-500/10 text-rose-400 border border-rose-500/20"
                    }`}>
                      {trade.type}
                    </span>
                    <div>
                      <p className="text-xs font-semibold text-slate-200">${trade.price.toLocaleString()}</p>
                      <p className="text-[10px] text-slate-500">{trade.time}</p>
                    </div>
                  </div>
                  <span className="text-[10px] text-slate-400 font-medium">{trade.symbol}</span>
                </div>
              ))}
            </div>
          </div>

        </div>

      </main>

      {/* Footer */}
      <footer className="border-t border-slate-900 bg-slate-950/80 mt-16">
        <div className="max-w-7xl mx-auto px-6 py-6 text-center text-xs text-slate-500 flex justify-between items-center">
          <p>© 2026 Sian Trading App. All rights reserved.</p>
          <div className="flex gap-4">
            <a href="#" className="hover:text-slate-300">Privacy Policy</a>
            <a href="#" className="hover:text-slate-300">Terms of Service</a>
          </div>
        </div>
      </footer>
    </div>
  )
}

export default App
