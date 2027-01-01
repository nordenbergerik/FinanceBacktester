from typing import Any

import numpy as np
import pandas as pd
import plotly.graph_objs as go

from pandas import DataFrame

from dataclasses import dataclass
from engine.backtest_config import BacktestConfig
from engine.strategy.base import Strategy
from engine.data.loader import DataLoader
from datetime import date, datetime
from engine.metrics_calculator import MetricsCalculator

# The S&P 500 Total Return index. It includes dividends, like the adjusted stock prices do.
BENCHMARK_SYMBOL = "^SP500TR"


@dataclass
class BacktestResult:
    """Stores backtest results including the effective date range, metrics, and raw data."""
    dates: pd.DatetimeIndex
    start_date: date
    end_date: date
    metrics: dict[str, Any]
    stock_df: DataFrame
    performance_chart: go.Figure

class Backtest:
    """Runs one strategy on one symbol and compares it with the S&P 500."""

    config: BacktestConfig
    strategy: Strategy
    symbol: str
    loader: DataLoader
    start_date: str | date | datetime 
    end_date: str | date | datetime
    cash: float
    portfolio_value: list[float] | pd.Series  # Value per day once run() has finished
    shares: int

    def __init__(self, config: BacktestConfig):
        """Initialize a backtest from its configuration.

        Args:
            config: Strategy, symbol, date range, starting cash, and trading cost to use.
        """
        self.config = config
        self.strategy = config.strategy
        self.symbol = config.symbol
        self.loader = config.loader
        self.start_date = config.start_date
        self.end_date = config.end_date
        self.cash = config.cash
        self.portfolio_value = [config.cash]
        self.shares = config.shares
        self.trading_cost_pct = config.trading_cost_pct
    
    def run(self) -> BacktestResult:
        """Run the backtest and produce a result object with performance data.

        This method loads benchmark data, applies the strategy signals, computes strategy returns,
        compares performance to the benchmark, and builds a plot for visualization.
        """

        # Load stock and benchmark prices for the same period.
        stock_df = self.loader.load(symbol=self.symbol, start=self.start_date, end=self.end_date)
        benchmark_df = self.loader.load(BENCHMARK_SYMBOL, start=self.start_date, end=self.end_date)

        # Keep only the trading days that both have valid prices for.
        stock_df, benchmark_df = self._align_trading_days(stock_df, benchmark_df)

        # The requested dates may fall on weekends or holidays, so report the actual ones.
        self.start_date = stock_df.index.min().date()
        self.end_date = stock_df.index.max().date()

        signals = self.strategy.generate_signals(stock_df)
        closing_prices = stock_df['adj close']

        # Signals are target positions: 0 means flat, NaN means keep the previous position.
        positions = signals.ffill().fillna(0).clip(-1, 1)

        # Compute daily asset returns from adjusted close prices.
        price_returns = closing_prices.pct_change().fillna(0)

        # The strategy return uses the prior day's position, because today's return is realized
        # only when the position was held at the start of the day.
        previous_positions = positions.shift(1).fillna(0)
        gross_returns = previous_positions * price_returns

        # Trades happen at the close, so each day's cost is taken from that day's closing value.
        # Turnover is the traded share of the portfolio: 1 to open or close, 2 to flip long/short.
        turnover = (positions - previous_positions).abs()
        strategy_returns = (1 + gross_returns) * (1 - self.trading_cost_pct * turnover) - 1

        # Cumulative returns show the growth of 1.0 invested at the start.
        strategy_cum_returns = (1 + strategy_returns).cumprod()

        # Turn the strategy returns into a daily portfolio value. Log returns can be added up over time.
        strategy_log_returns = np.log(1 + strategy_returns)
        self.portfolio_value = self.cash * np.exp(strategy_log_returns.cumsum())

        # Calculate the same returns for the benchmark.
        benchmark_closing_prices = benchmark_df['adj close']
        benchmark_returns = benchmark_closing_prices.pct_change().fillna(0)

        benchmark_cum_returns = (1 + benchmark_returns).cumprod()

        metrics = self.calculate_metrics(
            daily_returns=strategy_returns,
            benchmark_returns=benchmark_returns,
            start_date=self.start_date,
            end_date=self.end_date,
            closing_prices=closing_prices
        )

        # Build the chart comparing buy and hold, the benchmark, and the strategy.
        stock_cum_returns = (1 + price_returns).cumprod()
        performance_chart = self._create_performance_chart(
            stock_cum_returns=stock_cum_returns, 
            benchmark_cum_returns=benchmark_cum_returns,
            strategy_cum_returns=strategy_cum_returns,
        )
    
        return BacktestResult(
            dates=stock_df.index,
            start_date=self.start_date,
            end_date=self.end_date,
            metrics=metrics,
            stock_df=stock_df,
            performance_chart=performance_chart,
        )

    def _create_performance_chart(self, stock_cum_returns: pd.Series, benchmark_cum_returns: pd.Series, strategy_cum_returns: pd.Series) -> go.Figure:
        """Plot the cumulative returns of the stock, the benchmark, and the strategy."""
        performance_chart = go.Figure()
        performance_chart.add_trace(
            go.Scatter(
                x=stock_cum_returns.index, 
                y=stock_cum_returns,
                name="Stock (Buy & Hold)",
                line=dict(color="#6366F1")
            )
        )
        performance_chart.add_trace(
            go.Scatter(
                x=benchmark_cum_returns.index,
                y=benchmark_cum_returns,
                name="Benchmark (S&P 500)",
                line=dict(color="#64748B"),
            )
        )
        performance_chart.add_trace(
            go.Scatter(
                x=strategy_cum_returns.index,
                y=strategy_cum_returns,
                name="Strategy",
                line=dict(color="#10B981"),
            )
        )

        performance_chart.update_layout(
            title="Strategy vs Benchmark Performance",
            xaxis_title="Date",
            yaxis_title="Cumulative Return",
            hovermode="x unified",
            template="plotly_white",
        )
        return performance_chart

    def _align_trading_days(self, stock_df: pd.DataFrame, benchmark_df: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
        """Align the stock and benchmark dataframes on a shared date index and drop incomplete rows.

        This ensures the strategy and benchmark comparisons use the same trading days and
        prevents NaN values from skewing performance calculations.
        """
        stock_df, benchmark_df = stock_df.align(benchmark_df, join="inner", axis=0)
        combined = pd.concat(
            [stock_df["adj close"], benchmark_df["adj close"]],
            axis=1,
            keys=["stock_close", "benchmark_close"]
        )
        cleaned = combined.dropna(subset=["stock_close", "benchmark_close"])
        return stock_df.loc[cleaned.index], benchmark_df.loc[cleaned.index]

    def calculate_metrics(self, daily_returns,
                          benchmark_returns, 
                          start_date: str | date | datetime, 
                          end_date: str | date | datetime,
                          closing_prices: pd.Series) -> dict[str, Any]:
        """Compute standard performance metrics from strategy and benchmark returns."""
        metrics = {}
        metrics["strategy_return"] = MetricsCalculator.total_return(daily_returns)
        metrics["buy_and_hold_return"] = MetricsCalculator.buy_and_hold_return(
            closing_prices
        )
        metrics["benchmark_return"] = MetricsCalculator.total_return(benchmark_returns)
        metrics["cagr"] = MetricsCalculator.cagr(
            daily_returns,
            start_date,
            end_date,
        )
        metrics["sharpe"] = MetricsCalculator.sharpe(
            daily_returns,
            risk_free_rate=0.0
        )
        metrics["max_drawdown"] = MetricsCalculator.max_drawdown(daily_returns)
        metrics["alpha"] = MetricsCalculator.alpha(
            daily_returns,
            benchmark_returns,
            risk_free_rate=0.0
        )
        metrics["beta"] = MetricsCalculator.beta(
            daily_returns,
            benchmark_returns
        )
        metrics["sortino_ratio"] = MetricsCalculator.sortino_ratio(asset_returns=daily_returns)
        metrics["calmar_ratio"] = MetricsCalculator.calmar_ratio(asset_returns=daily_returns, start_date=start_date, end_date=end_date)
        return metrics

    def set_start_date(self, start_date: str | date | datetime):
        """Update the backtest start date, validating string input if needed."""
        if isinstance(start_date, str):
            if Backtest._validate_date_format(start_date):
                self.start_date = start_date
            else:
                raise ValueError("Date string must be in YYYY-MM-DD format")
        else:
            self.start_date = start_date

    def set_end_date(self, end_date: str | date | datetime):
        """Update the backtest end date, validating string input if needed."""
        if isinstance(end_date, str):
            if Backtest._validate_date_format(end_date):
                self.end_date = end_date
            else:
                raise ValueError("Date string must be in YYYY-MM-DD format")
        else:
            self.end_date = end_date

    @staticmethod
    def _validate_date_format(date: str) ->  bool:
        """Check whether a string is a valid YYYY-MM-DD date format."""
        try:
            datetime.strptime(date, "%Y-%m-%d")
            return True
        except Exception as e:
            print(f"Error parsing string to date: {e}")
            return False