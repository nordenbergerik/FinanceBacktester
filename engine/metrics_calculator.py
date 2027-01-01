from datetime import date, datetime

import numpy as np
import pandas as pd


TRADING_DAYS_PER_YEAR = 252


class MetricsCalculator:
    """Utility methods for portfolio performance and risk metric calculation.

    Returns, drawdown, and alpha are percentages (25.0 means 25%). Sharpe, Sortino,
    and alpha are annualized from daily returns.
    """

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
    def total_return(asset_returns: pd.Series) -> float:
        """
        Calculate the total compounded return from daily returns.

        Returns:
            Percentage return over the full period.
        """
        return float(((1 + asset_returns).prod() - 1) * 100)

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
            Annualized Sharpe ratio.
        """
        returns = np.asarray(asset_returns, dtype=float)
        if returns.size == 0:
            raise ValueError("asset_returns must contain at least one value")

        daily_risk_free = risk_free_rate / TRADING_DAYS_PER_YEAR
        excess_returns = returns - daily_risk_free
        mean_excess = np.mean(excess_returns)
        std_excess = np.std(excess_returns, ddof=1)

        if std_excess == 0:
            return 0.0

        return float(mean_excess / std_excess * np.sqrt(TRADING_DAYS_PER_YEAR))

    @staticmethod
    def max_drawdown(asset_returns):
        """
        Calculate Maximum Drawdown from a series of returns.

        Args:
            returns_series: Series of daily returns (e.g., 0.01 for 1%)

        Returns:
            Maximum drawdown as a percentage (e.g., 25.0 for 25%)
        """
        # Convert returns to cumulative product (price curve)
        cumulative_returns = (1 + asset_returns).cumprod()

        # Calculate running maximum, counting the starting value of 1.0 as the first peak
        running_max = cumulative_returns.cummax().clip(lower=1.0)

        # Calculate drawdown series
        drawdown = (cumulative_returns - running_max) / running_max

        # Find maximum drawdown
        max_drawdown = drawdown.min()

        return float(abs(max_drawdown)) * 100

    @staticmethod
    def alpha(asset_returns, market_returns, risk_free_rate=0.0):
        """
        Calculate Alpha of an asset.

        Args:
            asset_returns: Series of daily asset returns
            market_returns: Series of daily market returns
            risk_free_rate: Annualized risk-free rate (default: 0)

        Returns:
            Annualized alpha as a percentage
        """
        beta = MetricsCalculator.beta(asset_returns, market_returns)
        daily_risk_free = risk_free_rate / TRADING_DAYS_PER_YEAR
        excess_market_return = market_returns - daily_risk_free
        excess_asset_return = asset_returns - daily_risk_free

        # Alpha is the excess return that CAPM does not explain by market exposure
        daily_alpha = (excess_asset_return - beta * excess_market_return).mean()
        return float(daily_alpha * TRADING_DAYS_PER_YEAR * 100)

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
            Annualized Sortino ratio using downside deviation instead of total volatility,
            or 0.0 when there are no losing periods.
        """
        excess_returns = np.asarray(asset_returns, dtype=float) - risk_free_rate / TRADING_DAYS_PER_YEAR
        downside_deviation = np.sqrt(np.mean(np.minimum(excess_returns, 0) ** 2))
        if downside_deviation == 0:
            return 0.0
        return float(np.mean(excess_returns) / downside_deviation * np.sqrt(TRADING_DAYS_PER_YEAR))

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
        calmar_ratio = cagr / max_drawdown
        return calmar_ratio
