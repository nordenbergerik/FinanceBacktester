from datetime import date, datetime
from typing import TypeVar

import numpy as np
import pandas as pd



class MetricsCalculator:
    """Utility methods for portfolio performance and risk metric calculation."""

    @staticmethod
    def buy_and_hold_return(closing_prices: pd.Series) -> float:
        """
        Calculate the total return from the first price to the last price in a series.

        Returns:
            Percentage return over the full holding period.
        """
        starting_price = closing_prices.iloc[0]
        final_price = closing_prices.iloc[-1]
        return ((final_price / starting_price) - 1) * 100

    @staticmethod
    def cagr(asset_returns, start_date: str | date | datetime, end_date: str | date | datetime) -> float:
        """
        Calculate Compound Annual Growth Rate (CAGR) from daily returns.

        Args:
            asset_returns: Series of daily returns (e.g., 0.01 for 1%).
            start_date: Beginning of the return period.
            end_date: End of the return period.

        Returns:
            CAGR as a percentage value.
        """
        # Calculate cumulative return
        cumulative_return = np.exp(np.log(1 + asset_returns).cumsum())

        # Parse/normalize start and end dates
        if isinstance(start_date, str):
            if MetricsCalculator._is_valid_date(start_date):
                start = datetime.strptime(start_date, "%Y-%m-%d")
            else:
                raise ValueError("Date string must be in YYYY-MM-DD format")
        elif isinstance(start_date, datetime):
            start = start_date
        elif isinstance(start_date, date):
            start = datetime.combine(start_date, datetime.min.time())
        else:
            raise ValueError("start_date must be a string, date, or datetime")

        if isinstance(end_date, str):
            if MetricsCalculator._is_valid_date(end_date):
                end = datetime.strptime(end_date, "%Y-%m-%d")
            else:
                raise ValueError("Date string must be in YYYY-MM-DD format")
        elif isinstance(end_date, datetime):
            end = end_date
        elif isinstance(end_date, date):
            end = datetime.combine(end_date, datetime.min.time())
        else:
            raise ValueError("end_date must be a string, date, or datetime")

        total_days = (end - start).days
        num_years = total_days / 365.25  # 365.25 accounts for leap years

        # CAGR formula: (Ending Value / Beginning Value)^(1/n) - 1
        # Growth is measured from 1.0, so a cost on the first day is included.
        cagr = (cumulative_return.iloc[-1] ** (1 / num_years) - 1) * 100
        return float(cagr)  # Convert to Python float

    @staticmethod
    def _is_valid_date(date_str: str | date | datetime) -> bool:
        """Return True if the input is a valid date or valid YYYY-MM-DD string."""
        if isinstance(date_str, (date, datetime)):
            return True

        try:
            datetime.strptime(date_str, "%Y-%m-%d")
            return True
        except Exception:
            return False
        
    @staticmethod
    def sharpe(asset_returns, risk_free_rate: float = 0.0) -> float:
        """
        Calculate the Sharpe ratio from daily returns.

        Args:
            asset_returns: Series-like daily returns as decimals (e.g. 0.01 for 1%).
            risk_free_rate: Annual risk-free rate as a decimal.

        Returns:
            Sharpe ratio (annualized if daily returns are daily).
        """
        returns = np.asarray(asset_returns, dtype=float)
        if returns.size == 0:
            raise ValueError("asset_returns must contain at least one value")

        daily_risk_free = risk_free_rate / 252
        excess_returns = returns - daily_risk_free
        mean_excess = np.mean(excess_returns)
        std_excess = np.std(excess_returns, ddof=1)

        if std_excess == 0:
            return 0.0

        return float(mean_excess / std_excess)

    @staticmethod
    def max_drawdown(asset_returns):
        """
        Calculate Maximum Drawdown from a series of returns.

        Args:
            returns_series: Series of daily returns (e.g., 0.01 for 1%)

        Returns:
            Maximum drawdown as a decimal (e.g., 0.25 for 25%)
        """
        # Convert returns to cumulative product (price curve)
        cumulative_returns = (1 + asset_returns).cumprod()

        # Calculate running maximum, counting the starting value of 1.0 as the first peak
        running_max = cumulative_returns.cummax().clip(lower=1.0)

        # Calculate drawdown series
        drawdown = (cumulative_returns - running_max) / running_max

        # Find maximum drawdown
        max_drawdown = drawdown.min()

        return float(abs(max_drawdown))

    @staticmethod
    def alpha(asset_returns, market_returns, risk_free_rate=0.0):
        """
        Calculate Alpha of an asset.

        Args:
            asset_returns: Series of asset returns
            market_returns: Series of market returns
            risk_free_rate: Annualized risk-free rate (default: 0)

        Returns:
            Alpha coefficient
        """
        beta = MetricsCalculator.beta(asset_returns, market_returns)
        excess_market_return = market_returns - risk_free_rate
        excess_asset_return = asset_returns - risk_free_rate

        # Calculate predicted return based on CAPM
        predicted_return = risk_free_rate + beta * excess_market_return

        # Alpha is the difference between actual and predicted return
        alpha = (excess_asset_return - predicted_return).mean()
        return alpha

    @staticmethod
    def beta(asset_returns, market_returns):
        """
        Calculate Beta of an asset relative to a market benchmark.

        Args:
            asset_returns: Series of asset returns
            market_returns: Series of market returns

        Returns:
            Beta coefficient
        """
        # Calculate covariance and variance
        covariance = np.cov(asset_returns, market_returns)[0, 1]
        market_variance = np.var(market_returns, ddof=1)  # Sample variance

        beta = covariance / market_variance
        return beta

    @staticmethod
    def sortino_ratio(asset_returns, risk_free_rate=0.0):
        """
        Calculate the Sortino ratio for downside-risk-adjusted performance.

        Args:
            asset_returns: Series-like periodic returns as decimals.
            risk_free_rate: Annual risk-free rate as a decimal.

        Returns:
            Daily Sortino ratio using downside deviation instead of total volatility,
            or 0.0 when there are no losing periods.
        """
        excess_returns = np.asarray(asset_returns, dtype=float) - risk_free_rate / 252
        downside_deviation = np.sqrt(np.mean(np.minimum(excess_returns, 0) ** 2))
        if downside_deviation == 0:
            return 0.0
        return float(np.mean(excess_returns) / downside_deviation)

    @staticmethod
    def calmar_ratio(asset_returns, start_date: str | date | datetime, end_date: str | date | datetime):
        """
        Calculate the Calmar ratio by comparing CAGR to maximum drawdown.

        Args:
            asset_returns: Series-like periodic returns as decimals.
            start_date: Beginning of the return period.
            end_date: End of the return period.

        Returns:
            Calmar ratio, which is the ratio of annualized return to maximum drawdown,
            or 0.0 when there is no drawdown.
        """
        max_drawdown = MetricsCalculator.max_drawdown(asset_returns=asset_returns)
        cagr = MetricsCalculator.cagr(asset_returns=asset_returns, start_date=start_date, end_date=end_date)
        if max_drawdown == 0:
            return 0.0
        # CAGR is a percentage while drawdown is a decimal.
        calmar_ratio = cagr / 100 / max_drawdown
        return calmar_ratio
