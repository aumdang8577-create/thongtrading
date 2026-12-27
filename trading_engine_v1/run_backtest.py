"""CLI runner to backtest & walk-forward validate strategies across Binance Spot watchlist."""

from __future__ import annotations

import argparse
from typing import List

from core.backtester import RealisticBacktester
from core.database import TradingDatabase
from core.market_data import BinanceMarketData
from core.models import RiskConfig
from core.strategies import StrategyRegistry


def run_cli(symbols: List[str], strategies: List[str], days: int, capital: float, walk_forward: bool) -> None:
    db = TradingDatabase()
    risk_cfg = db.get_risk_config()
    fetcher = BinanceMarketData()
    backtester = RealisticBacktester(risk_config=risk_cfg)

    print(f"=== Crypto Spot Day-Trade Backtester (Binance Spot | Fee={risk_cfg.fee_rate*100:.2f}% | Slippage={risk_cfg.slippage_rate*100:.2f}%) ===")
    print(f"Fetching BTC/USDT 1h regime data ({days + 15} days)...")
    btc_1h = fetcher.fetch_ohlcv_history("BTC/USDT", "1h", days=max(days + 15, 45))

    for symbol in symbols:
        print(f"\n--- {symbol} ({days}d 15m + 1h/4h MTF) ---")
        bundle = fetcher.fetch_mtf_bundle(symbol, days=days)
        if bundle["15m"].empty:
            print(f"  [!] No data fetched for {symbol}, skipping.")
            continue

        for strat_name in strategies:
            strat = StrategyRegistry.get(strat_name)
            res = backtester.run(
                symbol=symbol,
                strategy=strat,
                df_15m=bundle["15m"],
                df_1h=bundle["1h"],
                df_4h=bundle["4h"],
                btc_df_1h=btc_1h,
                initial_capital=capital,
            )
            m = res.metrics
            db.save_backtest_run(
                symbol=symbol,
                strategy_name=strat_name,
                timeframe="15m",
                start_time=res.start_time,
                end_time=res.end_time,
                params=res.params,
                metrics=m.to_dict(),
                live_ready=m.live_ready,
            )
            badge = "PASS" if m.live_ready else "FAIL"
            print(
                f"  [{badge}] {strat_name:22s} | Trades: {m.total_trades:3d} | WinRate: {m.win_rate_pct:5.1f}% "
                f"| Net: {m.net_profit_usdt:+8.2f} USDT ({m.total_return_pct:+6.2f}%) "
                f"| PF: {m.profit_factor:5.2f} | MaxDD: {m.max_drawdown_pct:5.2f}% | Fees: ${m.total_fees_usdt:.2f}"
            )
            if walk_forward:
                wf = backtester.walk_forward_validate(
                    symbol=symbol,
                    strategy_name=strat_name,
                    df_15m=bundle["15m"],
                    df_1h=bundle["1h"],
                    df_4h=bundle["4h"],
                    btc_df_1h=btc_1h,
                    initial_capital=capital,
                )
                wf_badge = "OOS PASS" if wf.oos_passed else "OOS FAIL"
                print(
                    f"         -> Walk-Forward [{wf_badge}] OOS Trades: {wf.out_of_sample.total_trades}, "
                    f"OOS Return: {wf.out_of_sample.total_return_pct:+.2f}%, OOS PF: {wf.out_of_sample.profit_factor:.2f}"
                )


def main() -> None:
    parser = argparse.ArgumentParser(description="Run realistic Binance Spot Day-Trade Backtests.")
    parser.add_argument("--symbols", nargs="+", default=["BTC/USDT", "ETH/USDT", "SOL/USDT"])
    parser.add_argument(
        "--strategies",
        nargs="+",
        default=[s["name"] for s in StrategyRegistry.list_strategies()],
    )
    parser.add_argument("--days", type=int, default=30)
    parser.add_argument("--capital", type=float, default=1000.0)
    parser.add_argument("--walk-forward", action="store_true")
    args = parser.parse_args()
    run_cli(args.symbols, args.strategies, args.days, args.capital, args.walk_forward)


if __name__ == "__main__":
    main()
