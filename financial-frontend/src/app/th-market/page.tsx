'use client';

import { useState, useEffect } from 'react';
import Link from 'next/link';
import {
  TrendingUp,
  TrendingDown,
  Activity,
  RefreshCw,
  Search,
  Plus,
  Trash2,
  Heart,
  Smile,
  ArrowLeft,
} from 'lucide-react';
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

const API_BASE = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000';

interface SentimentPost {
  title: string;
  url: string;
  score: number;
  created: string;
}

interface SentimentData {
  keyword: string;
  sentiment_score: number;
  fear_greed_index: number;
  status: string;
  posts: SentimentPost[];
}

interface WatchlistItem {
  id: string;
  symbol: string;
  name: string;
  assetType: string;
}

const mockChartData = [
  { name: '09:00', price: 62000 },
  { name: '10:00', price: 62250 },
  { name: '11:00', price: 61950 },
  { name: '12:00', price: 62400 },
  { name: '13:00', price: 62800 },
  { name: '14:00', price: 62600 },
  { name: '15:00', price: 63100 },
];

export default function ThMarketPage() {
  const [marketData, setMarketData] = useState<Record<string, any>>({});
  const [sentimentData, setSentimentData] = useState<SentimentData | null>(null);
  const [watchlist, setWatchlist] = useState<WatchlistItem[]>([]);
  const [searchSymbol, setSearchSymbol] = useState('');
  const [searchKeyword, setSearchKeyword] = useState('หุ้น');
  const [loading, setLoading] = useState(true);
  const userId = 'u-1';

  const fetchAllData = async () => {
    setLoading(true);
    try {
      const marketRes = await fetch(`${API_BASE}/api/market`);
      if (marketRes.ok) {
        setMarketData(await marketRes.json());
      }

      const sentimentRes = await fetch(
        `${API_BASE}/api/sentiment?keyword=${encodeURIComponent(searchKeyword)}`
      );
      if (sentimentRes.ok) {
        setSentimentData(await sentimentRes.json());
      }

      const watchlistRes = await fetch(`${API_BASE}/api/watchlist/${userId}`);
      if (watchlistRes.ok) {
        setWatchlist(await watchlistRes.json());
      }
    } catch {
      setMarketData({
        USD_THB: { symbol: 'THB=X', name: 'USD/THB Exchange Rate', price: 35.542, change_percent: 0.12 },
        GOLD: { symbol: 'XAU/THB', name: 'Thai Gold Price 96.5% (Baht)', price: 40550, spot_usd: 2365.4, change_percent: 0.45 },
        'PTT.BK': { symbol: 'PTT.BK', name: 'PTT Public Company Limited', price: 32.75, change_percent: 0.77 },
        '^SETD': { symbol: '^SETD', name: 'SET Index', price: 1320.5, change_percent: -0.22 },
        AAPL: { symbol: 'AAPL', name: 'Apple Inc.', price: 210.5, change_percent: 1.45 },
      });
      setSentimentData({
        keyword: 'หุ้น',
        sentiment_score: 0.25,
        fear_greed_index: 62.5,
        status: 'Greed',
        posts: [
          { title: 'หุ้นไทยบวกแรง ดัชนีเป้าหมาย 1500 จุด ลุยซื้อตัวไหนดี?', url: '#', score: 0.8, created: '10 mins ago' },
          { title: 'ติดดอยหุ้นพลังงานมานาน วันนี้เด้งแล้ว ควรขายหรือถือต่อ?', url: '#', score: 0.2, created: '1 hour ago' },
          { title: 'ทำไมตลาดแดงเถือกทั่วโลกแบบนี้ ขาดทุนหนักมากครับ เจ๊งเลย', url: '#', score: -0.9, created: '2 hours ago' },
          { title: 'ทองคำขึ้นเรื่อยๆ ทะลุแนวต้านใหม่ กำไรมหาศาลเลยช่วงนี้', url: '#', score: 0.9, created: '3 hours ago' },
        ],
      });
      setWatchlist([
        { id: 'w-1', symbol: 'KBANK.BK', name: 'Kasikornbank PCL', assetType: 'STOCK' },
        { id: 'w-2', symbol: 'BDMS.BK', name: 'Bangkok Dusit Medical', assetType: 'STOCK' },
      ]);
    }
    setLoading(false);
  };

  useEffect(() => {
    fetchAllData();
  }, []);

  const handleAddWatchlist = async () => {
    if (!searchSymbol) return;
    try {
      const res = await fetch(`${API_BASE}/api/watchlist`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          userId,
          symbol: searchSymbol.toUpperCase(),
          assetType: 'STOCK',
        }),
      });
      if (res.ok) {
        const item = await res.json();
        setWatchlist((prev) => [...prev, item]);
        setSearchSymbol('');
      }
    } catch {
      setWatchlist((prev) => [
        ...prev,
        { id: `w-${prev.length + 1}`, symbol: searchSymbol.toUpperCase(), name: searchSymbol.toUpperCase(), assetType: 'STOCK' },
      ]);
      setSearchSymbol('');
    }
  };

  const handleRemoveWatchlist = async (symbol: string) => {
    try {
      const res = await fetch(`${API_BASE}/api/watchlist/${userId}/${symbol}`, { method: 'DELETE' });
      if (res.ok) {
        setWatchlist((prev) => prev.filter((w) => w.symbol !== symbol));
      }
    } catch {
      setWatchlist((prev) => prev.filter((w) => w.symbol !== symbol));
    }
  };

  const handleSentimentSearch = async () => {
    setLoading(true);
    try {
      const res = await fetch(
        `${API_BASE}/api/sentiment?keyword=${encodeURIComponent(searchKeyword)}`
      );
      if (res.ok) {
        setSentimentData(await res.json());
      }
    } catch (e) {
      console.error(e);
    }
    setLoading(false);
  };

  return (
    <div className="min-h-screen bg-zinc-950 text-zinc-100 font-sans selection:bg-violet-600/30">
      <nav className="border-b border-zinc-800 bg-zinc-900/50 backdrop-blur-md sticky top-0 z-50">
        <div className="max-w-7xl mx-auto px-6 py-4 flex items-center justify-between">
          <div className="flex items-center gap-4">
            <Link
              href="/"
              className="px-3 py-1.5 bg-zinc-900 hover:bg-zinc-800 border border-zinc-800 rounded-xl text-xs font-semibold text-zinc-300 flex items-center gap-1.5 transition-colors"
            >
              <ArrowLeft size={14} /> Crypto Day-Trade Cockpit
            </Link>
            <div className="flex items-center gap-3">
              <div className="p-2 bg-violet-600/10 border border-violet-500/30 rounded-xl text-violet-400">
                <Activity size={20} />
              </div>
              <div>
                <h1 className="text-base font-bold bg-clip-text text-transparent bg-gradient-to-r from-violet-400 to-indigo-400">
                  TH Market & Social Listening
                </h1>
                <p className="text-[10px] text-zinc-400">Thai Stocks, Gold 96.5%, USD/THB & Pantip Index</p>
              </div>
            </div>
          </div>
          <button
            onClick={fetchAllData}
            className="p-2.5 bg-zinc-900 hover:bg-zinc-800 text-zinc-300 rounded-xl border border-zinc-800 transition-colors flex items-center gap-2 text-xs font-semibold"
          >
            <RefreshCw size={14} className={loading ? 'animate-spin' : ''} /> Refresh Data
          </button>
        </div>
      </nav>

      <main className="max-w-7xl mx-auto px-6 py-8 space-y-8">
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-5 gap-4">
          {Object.entries(marketData).map(([key, item]: [string, any]) => {
            const isNegative = item.change_percent < 0;
            return (
              <div key={key} className="bg-zinc-900 border border-zinc-800/80 rounded-2xl p-5 hover:border-violet-500/30 transition-all">
                <div className="flex justify-between items-start text-zinc-500 mb-3">
                  <span className="text-[10px] uppercase font-bold tracking-wider">{item.symbol}</span>
                  {isNegative ? (
                    <TrendingDown size={18} className="text-rose-400" />
                  ) : (
                    <TrendingUp size={18} className="text-emerald-400" />
                  )}
                </div>
                <h3 className="text-xs text-zinc-400 truncate mb-1" title={item.name}>{item.name}</h3>
                <div className="flex items-baseline gap-2">
                  <p className="text-xl font-bold text-zinc-100">
                    {key === 'USD_THB'
                      ? `฿${item.price.toFixed(3)}`
                      : key === 'GOLD'
                      ? `฿${item.price.toLocaleString()}`
                      : `$${item.price}`}
                  </p>
                  <span className={clsx('text-xs font-semibold', isNegative ? 'text-rose-400' : 'text-emerald-400')}>
                    {isNegative ? '' : '+'}{item.change_percent.toFixed(2)}%
                  </span>
                </div>
              </div>
            );
          })}
        </div>

        <div className="grid grid-cols-1 lg:grid-cols-3 gap-8">
          <div className="lg:col-span-2 bg-zinc-900 border border-zinc-800 rounded-3xl p-6 relative overflow-hidden">
            <div className="mb-6">
              <h3 className="font-bold text-base text-zinc-200">Gold Price Trend</h3>
              <p className="text-xs text-zinc-400">Visualization of recent pricing dynamics</p>
            </div>
            <div className="h-64">
              <ResponsiveContainer width="100%" height="100%">
                <AreaChart data={mockChartData}>
                  <defs>
                    <linearGradient id="colorPrice" x1="0" y1="0" x2="0" y2="1">
                      <stop offset="5%" stopColor="#8b5cf6" stopOpacity={0.2} />
                      <stop offset="95%" stopColor="#8b5cf6" stopOpacity={0} />
                    </linearGradient>
                  </defs>
                  <CartesianGrid strokeDasharray="3 3" stroke="#27272a" />
                  <XAxis dataKey="name" stroke="#71717a" fontSize={10} />
                  <YAxis domain={['dataMin - 100', 'dataMax + 100']} stroke="#71717a" fontSize={10} />
                  <Tooltip
                    contentStyle={{ backgroundColor: '#18181b', borderColor: '#27272a', color: '#f4f4f5' }}
                    labelStyle={{ color: '#a1a1aa' }}
                  />
                  <Area type="monotone" dataKey="price" stroke="#8b5cf6" strokeWidth={2} fillOpacity={1} fill="url(#colorPrice)" />
                </AreaChart>
              </ResponsiveContainer>
            </div>
          </div>

          <div className="bg-zinc-900 border border-zinc-800 rounded-3xl p-6">
            <div className="flex items-center justify-between pb-4 mb-4 border-b border-zinc-800">
              <h3 className="font-bold flex items-center gap-2 text-zinc-200">
                <Smile size={18} className="text-violet-400" /> Social Listening Sentiment
              </h3>
            </div>
            <div className="flex gap-2 mb-6">
              <input
                type="text"
                value={searchKeyword}
                onChange={(e) => setSearchKeyword(e.target.value)}
                placeholder="ค้นหาคีย์เวิร์ด..."
                className="bg-zinc-950 border border-zinc-800 rounded-xl px-3 py-1.5 text-xs text-zinc-200 focus:outline-none focus:border-violet-500 flex-1"
              />
              <button
                onClick={handleSentimentSearch}
                className="bg-violet-600 hover:bg-violet-500 text-white px-3 py-1.5 rounded-xl text-xs font-semibold flex items-center gap-1.5"
              >
                <Search size={12} /> Search
              </button>
            </div>
            {sentimentData && (
              <div className="space-y-4">
                <div>
                  <div className="flex justify-between items-baseline mb-1">
                    <span className="text-xs text-zinc-400">Fear & Greed Index</span>
                    <span
                      className={clsx(
                        'text-sm font-bold',
                        sentimentData.status === 'Greed'
                          ? 'text-emerald-400'
                          : sentimentData.status === 'Fear'
                          ? 'text-rose-400'
                          : 'text-zinc-400'
                      )}
                    >
                      {sentimentData.status} ({sentimentData.fear_greed_index.toFixed(1)})
                    </span>
                  </div>
                  <div className="w-full bg-zinc-800 h-2.5 rounded-full overflow-hidden">
                    <div
                      className={clsx(
                        'h-full rounded-full transition-all duration-500',
                        sentimentData.status === 'Greed'
                          ? 'bg-emerald-500'
                          : sentimentData.status === 'Fear'
                          ? 'bg-rose-500'
                          : 'bg-zinc-500'
                      )}
                      style={{ width: `${sentimentData.fear_greed_index}%` }}
                    />
                  </div>
                </div>
                <div className="space-y-2 pt-2">
                  <span className="text-[10px] text-zinc-500 uppercase tracking-wider font-bold">Recent Pantip Posts</span>
                  {sentimentData.posts.map((post, idx) => (
                    <a
                      key={idx}
                      href={post.url}
                      target="_blank"
                      rel="noreferrer"
                      className="block p-2 bg-zinc-950/40 border border-zinc-800/80 rounded-xl hover:border-zinc-700 transition-colors text-xs text-zinc-300"
                    >
                      <p className="truncate font-medium text-zinc-200">{post.title}</p>
                      <div className="flex justify-between text-[10px] text-zinc-500 mt-1">
                        <span>{post.created}</span>
                        <span className={post.score >= 0 ? 'text-emerald-400' : 'text-rose-400'}>
                          Score: {post.score}
                        </span>
                      </div>
                    </a>
                  ))}
                </div>
              </div>
            )}
          </div>
        </div>

        <div className="bg-zinc-900 border border-zinc-800 rounded-3xl p-6">
          <div className="flex items-center justify-between pb-4 mb-4 border-b border-zinc-800">
            <h3 className="font-bold flex items-center gap-2 text-zinc-200">
              <Heart size={18} className="text-pink-400" /> My Stock Watchlist
            </h3>
            <div className="flex gap-2">
              <input
                type="text"
                value={searchSymbol}
                onChange={(e) => setSearchSymbol(e.target.value)}
                placeholder="e.g. KBANK.BK"
                className="bg-zinc-950 border border-zinc-800 rounded-xl px-4 py-1.5 text-xs text-zinc-200 focus:outline-none focus:border-violet-500 w-36 uppercase"
              />
              <button
                onClick={handleAddWatchlist}
                className="bg-violet-600 hover:bg-violet-500 text-white px-3 py-1.5 rounded-xl text-xs font-semibold flex items-center gap-1"
              >
                <Plus size={14} /> Add
              </button>
            </div>
          </div>
          {watchlist.length > 0 ? (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs border-collapse">
                <thead>
                  <tr className="border-b border-zinc-800 text-zinc-500">
                    <th className="py-3 px-4">Symbol</th>
                    <th className="py-3 px-4">Asset Type</th>
                    <th className="py-3 px-4 text-right">Action</th>
                  </tr>
                </thead>
                <tbody>
                  {watchlist.map((item) => (
                    <tr key={item.id} className="border-b border-zinc-800/50 hover:bg-zinc-950/20">
                      <td className="py-3.5 px-4 font-bold text-zinc-200">{item.symbol}</td>
                      <td className="py-3.5 px-4 text-zinc-400">{item.assetType}</td>
                      <td className="py-3.5 px-4 text-right">
                        <button
                          onClick={() => handleRemoveWatchlist(item.symbol)}
                          className="p-1.5 bg-zinc-950 hover:bg-rose-500/10 border border-zinc-800 hover:border-rose-500/30 text-zinc-400 hover:text-rose-400 rounded-lg transition-all"
                        >
                          <Trash2 size={12} />
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <div className="py-8 text-center text-zinc-500 text-xs">
              No items in your watchlist. Add a stock symbol above to get started!
            </div>
          )}
        </div>
      </main>
    </div>
  );
}
