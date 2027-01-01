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
from indicators import sma

@dataclass
class BacktestResult:
    """Stores backtest results including the effective date range, metrics, and raw data."""
    dates: date
    start_date: date
    end_date: date
    metrics: dict[str, Any]
    stock_df: DataFrame
    performance_chart: go.Figure

class Backtest:
    config: BacktestConfig
    strategy: Strategy
    symbol: str
    loader: DataLoader
    start_date: str | date | datetime 
    end_date: str | date | datetime
    cash: float
    portfolio_value: list[float]
    shares: int

    def __init__(self, config: BacktestConfig):
        """Initialize a backtest with a trading strategy, symbol, date range, and starting capital.

        Args:
            strategy: Trading strategy used to generate buy/sell signals.
            symbol: Security ticker to backtest.
            start_date: Start date of the backtest, either date-like or YYYY-MM-DD string.
            end_date: End date of the backtest, either date-like or YYYY-MM-DD string.
            cash: Initial cash amount at the start of the backtest.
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

        # Load stock and marrket dataframes
        stock_df = self.loader.load(symbol=self.symbol, start=self.start_date, end=self.end_date)
        benchmark_df = self.loader.load("^GSPC", start=self.start_date, end=self.end_date)

        # Remove NaN values for both stock and benchmark dataframes
        cleaned_dataframes = self.clean_df_index(stock_df=stock_df, benchmark_df=benchmark_df)
        stock_df = cleaned_dataframes.get("stock_df")
        benchmark_df = cleaned_dataframes.get("benchmark_df")

        actual_start_date = stock_df.index.min().date()
        actual_end_date = stock_df.index.max().date()
        self.start_date = actual_start_date
        self.end_date = actual_end_date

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

        # Calculate the cumulative return (starting at 1.0)
        strategy_cum_returns = (1 + strategy_returns).cumprod()

        # Reconstruct portfolio equity growth from the strategy returns.
        initial_value = self.cash
        portfolio_log_returns = np.log(1 + strategy_returns)
        self.portfolio_value = initial_value * np.exp(portfolio_log_returns.cumsum())
        

        # Convert daily strategy returns to percentage values for metric calculations.
        returns = strategy_returns.to_numpy() * 100

        # Compute benchmark return series from the already aligned benchmark data.
        benchmark_closing_prices = benchmark_df['adj close']
        benchmark_returns = benchmark_closing_prices.pct_change().fillna(0)

        # Calculate the cumulative return (starting at 1.0)
        benchmark_cum_returns = (1 + benchmark_returns).cumprod()

        metrics = self.calculate_metrics(
            daily_returns=strategy_returns,
            benchmark_returns=benchmark_returns,
            start_date=self.start_date,
            end_date=self.end_date,
            closing_prices=closing_prices
        )

#----------------------------------------------------------------
        # Cumulative returns (starts at 1.0)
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
                line=dict(color="#64748B"),  # Ex: Grå streckad
            )
        )
        performance_chart.add_trace(
            go.Scatter(
                x=strategy_cum_returns.index,
                y=strategy_cum_returns,
                name="Strategy",
                line=dict(color="#10B981"),  # Ex: Grön tjockare linje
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
#----------------------------------------------------------------------

    def clean_df_index(self, stock_df: pd.DataFrame, benchmark_df: pd.DataFrame) -> dict[str, pd.DataFrame]:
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
        stock_df = stock_df.loc[cleaned.index]
        benchmark_df = benchmark_df.loc[cleaned.index]

        dict = {}
        dict["stock_df"] = stock_df
        dict["benchmark_df"] = benchmark_df
        return dict

    def calculate_metrics(self, daily_returns,
                          benchmark_returns, 
                          start_date: str | date | datetime, 
                          end_date: str | date | datetime,
                          closing_prices: pd.Series) -> dict[str, Any]:
        """Compute standard performance metrics from strategy and benchmark returns."""
        metrics = {}
        metrics["buy_and_hold_return"] = MetricsCalculator.buy_and_hold_return(
            closing_prices
        )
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