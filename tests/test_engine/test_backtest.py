import numpy as np
import pandas as pd
import plotly.graph_objs as go
import pytest

import engine.backtest as backtest_module
from engine.backtest import BENCHMARK_SYMBOL, Backtest
from engine.backtest_config import BacktestConfig
from engine.data.loader import DataLoader
from engine.strategy.base import Strategy
from engine.strategy.examples.mock_strategy import MockStrategy


class FakeStrategy(Strategy):
    def __init__(self, signals):
        self.signals = signals

    def generate_signals(self, df: pd.DataFrame) -> pd.Series:
        return pd.Series(self.signals, index=df.index)


class FakeLoader(DataLoader):
    def __init__(self, data_by_symbol):
        self.data_by_symbol = data_by_symbol

    def load(self, symbol, start, end):
        if symbol not in self.data_by_symbol:
            raise AssertionError(f"Unexpected symbol: {symbol}")
        return self.data_by_symbol[symbol]


def test_backtest_run_builds_expected_portfolio_and_buy_and_hold(monkeypatch):
    prices = pd.DataFrame(
        {"adj close": [100.0, 110.0, 121.0]},
        index=pd.to_datetime(["2024-01-01", "2024-01-02", "2024-01-03"]),
    )
    market_prices = pd.DataFrame(
        {"adj close": [200.0, 198.0, 202.0]},
        index=pd.to_datetime(["2024-01-01", "2024-01-02", "2024-01-03"]),
    )

    metrics_called = {}

    def fake_calculate_metrics(self, daily_returns, benchmark_returns, start_date, end_date, closing_prices):
        metrics_called["daily_returns"] = daily_returns.tolist()
        metrics_called["benchmark_returns"] = benchmark_returns.tolist()
        metrics_called["start_date"] = start_date
        metrics_called["end_date"] = end_date
        metrics_called["closing_prices"] = closing_prices.tolist()
        return {"buy_and_hold_return": 21.0, "cagr": 10.0}

    monkeypatch.setattr(backtest_module.Backtest, "calculate_metrics", fake_calculate_metrics)

    strategy = FakeStrategy([1, 1, 1])
    config = BacktestConfig(
        strategy=strategy,
        symbol="TEST",
        loader=FakeLoader({"TEST": prices, BENCHMARK_SYMBOL: market_prices}),
        start_date="2024-01-01",
        end_date="2024-01-03",
        cash=100.0,
    )
    backtest = Backtest(config)
    result = backtest.run()

    np.testing.assert_allclose(backtest.portfolio_value, [100.0, 110.0, 121.0])
    assert list(result.dates) == list(prices.index)
    assert result.metrics == {"buy_and_hold_return": 21.0, "cagr": 10.0}
    assert [trace.name for trace in result.performance_chart.data] == [
        "Stock (Buy & Hold)",
        "Benchmark (S&P 500)",
        "Strategy",
    ]
    np.testing.assert_allclose(result.performance_chart.data[0].y, [1.0, 1.1, 1.21])
    np.testing.assert_allclose(result.performance_chart.data[1].y, [1.0, 0.99, 1.01])
    np.testing.assert_allclose(result.performance_chart.data[2].y, [1.0, 1.1, 1.21])
    assert result.performance_chart.layout.title.text == "Strategy vs Benchmark Performance"
    assert metrics_called["start_date"] == pd.to_datetime("2024-01-01").date()
    assert metrics_called["end_date"] == pd.to_datetime("2024-01-03").date()
    assert metrics_called["closing_prices"] == [100.0, 110.0, 121.0]


def run_with_strategy(strategy, prices, **config):
    index = pd.date_range("2024-01-01", periods=len(prices))
    stock = pd.DataFrame({"adj close": prices}, index=index)
    market = pd.DataFrame({"adj close": np.linspace(200.0, 210.0, len(prices)) ** 1.1}, index=index)
    backtest = Backtest(
        BacktestConfig(
            strategy=strategy,
            symbol="TEST",
            loader=FakeLoader({"TEST": stock, BENCHMARK_SYMBOL: market}),
            start_date="2024-01-01",
            end_date="2024-12-31",
            cash=100.0,
            **config,
        )
    )
    return backtest, backtest.run()


@pytest.mark.parametrize(
    "signals, expected",
    [
        ([1, 0, 0], [100.0, 110.0, 110.0]),  # 0 closes the position
        ([1, np.nan, np.nan], [100.0, 110.0, 121.0]),  # NaN keeps it
        ([0.5, 0.5, 0.5], [100.0, 105.0, 110.25]),  # fractions scale it
    ],
)
def test_signals_are_target_positions(signals, expected):
    backtest, _ = run_with_strategy(FakeStrategy(signals), [100.0, 110.0, 121.0])

    np.testing.assert_allclose(backtest.portfolio_value, expected)


@pytest.mark.parametrize(
    "signals, prices, expected",
    [
        # Open on day 1, hold, then close on day 3: 1% of the traded value each time.
        ([1, 1, 0, 0], [100.0, 110.0, 110.0, 120.0], [99.0, 108.9, 107.811, 107.811]),
        # Half a position costs half as much.
        ([0.5, 0.5], [100.0, 100.0], [99.5, 99.5]),
        # Flipping from long to short trades twice the position.
        ([1, -1], [100.0, 100.0], [99.0, 97.02]),
        ([0, 0], [100.0, 110.0], [100.0, 100.0]),
    ],
)
def test_trading_costs_are_charged_on_position_changes(signals, prices, expected):
    backtest, _ = run_with_strategy(FakeStrategy(signals), prices, trading_cost_pct=0.01)

    np.testing.assert_allclose(backtest.portfolio_value, expected)


def test_strategy_return_matches_final_portfolio_value():
    backtest, result = run_with_strategy(FakeStrategy([1, 1, 0]), [100.0, 110.0, 99.0], trading_cost_pct=0.01)

    final_return = (backtest.portfolio_value.iloc[-1] / 100.0 - 1) * 100
    assert result.metrics["strategy_return"] == pytest.approx(final_return)


def test_benchmark_return_covers_the_whole_period():
    _, result = run_with_strategy(FakeStrategy([0, 0, 0]), [100.0, 110.0, 121.0])

    # run_with_strategy uses a benchmark that goes from 200 ** 1.1 to 210 ** 1.1.
    assert result.metrics["benchmark_return"] == pytest.approx(((210 / 200) ** 1.1 - 1) * 100)


def test_strategy_return_equals_buy_and_hold_when_always_invested():
    _, result = run_with_strategy(FakeStrategy([1, 1, 1]), [100.0, 110.0, 121.0])

    assert result.metrics["strategy_return"] == pytest.approx(21.0)
    assert result.metrics["buy_and_hold_return"] == pytest.approx(21.0)


def test_first_day_trading_cost_is_included_in_metrics():
    _, result = run_with_strategy(FakeStrategy([1, 1, 1]), [100.0, 100.0, 100.0], trading_cost_pct=0.01)

    assert result.metrics["max_drawdown"] == pytest.approx(1.0)
    assert result.metrics["cagr"] < 0


@pytest.mark.parametrize("cost", [-0.01, 0.2])
def test_trading_cost_outside_allowed_range_is_rejected(cost):
    with pytest.raises(ValueError, match="trading_cost_pct"):
        run_with_strategy(FakeStrategy([1]), [100.0], trading_cost_pct=cost)


def test_strategy_that_never_trades_keeps_cash_and_has_finite_metrics():
    backtest, result = run_with_strategy(FakeStrategy([0, 0, 0]), [100.0, 110.0, 90.0])

    assert backtest.portfolio_value.tolist() == [100.0, 100.0, 100.0]
    assert all(np.isfinite(value) for value in result.metrics.values())


def test_mock_strategy_holds_until_opposite_signal():
    prices = pd.DataFrame({"adj close": [100.0, 110.0, 110.0, 110.0, 90.0, 90.0, 90.0]})

    signals = MockStrategy().generate_signals(prices)

    assert signals.tolist() == [0, 1, 1, 1, -1, -1, -1]
    assert list(prices.columns) == ["adj close"]


def test_calculate_metrics_uses_metrics_calculator(monkeypatch):
    monkeypatch.setattr(backtest_module.MetricsCalculator, "total_return", lambda asset_returns: asset_returns.sum())
    monkeypatch.setattr(backtest_module.MetricsCalculator, "buy_and_hold_return", lambda closing_prices: 12.34)
    monkeypatch.setattr(backtest_module.MetricsCalculator, "cagr", lambda asset_returns, start_date, end_date: 11.11)
    monkeypatch.setattr(backtest_module.MetricsCalculator, "sharpe", lambda daily_returns, risk_free_rate: 2.22)
    monkeypatch.setattr(backtest_module.MetricsCalculator, "max_drawdown", lambda asset_returns: 0.33)
    monkeypatch.setattr(backtest_module.MetricsCalculator, "alpha", lambda asset_returns, market_returns, risk_free_rate: 0.44)
    monkeypatch.setattr(backtest_module.MetricsCalculator, "beta", lambda asset_returns, market_returns: 0.55)
    monkeypatch.setattr(backtest_module.MetricsCalculator, "sortino_ratio", lambda asset_returns: 0.66)
    monkeypatch.setattr(backtest_module.MetricsCalculator, "calmar_ratio", lambda asset_returns, start_date, end_date: 0.77)

    config = BacktestConfig(
        strategy=FakeStrategy([0]),
        symbol="TEST",
        start_date="2024-01-01",
        end_date="2024-01-03",
        cash=100.0,
    )
    backtest = Backtest(config)
    metrics = backtest.calculate_metrics(
        daily_returns=pd.Series([0.0, 0.01, 0.02]),
        benchmark_returns=pd.Series([0.0, 0.005, 0.01]),
        start_date="2024-01-01",
        end_date="2024-01-03",
        closing_prices=pd.Series([100.0, 110.0, 121.0]),
    )

    assert metrics == {
        "strategy_return": pytest.approx(0.03),
        "buy_and_hold_return": 12.34,
        "benchmark_return": pytest.approx(0.015),
        "cagr": 11.11,
        "sharpe": 2.22,
        "max_drawdown": 0.33,
        "alpha": 0.44,
        "beta": 0.55,
        "sortino_ratio": 0.66,
        "calmar_ratio": 0.77,
    }


def test_cagr_accepts_date_objects():
    from engine.metrics_calculator import MetricsCalculator

    returns = pd.Series([0.0, 0.01, 0.02])
    start = pd.to_datetime("2024-01-01").date()
    end = pd.to_datetime("2024-01-03").date()

    cagr_value = MetricsCalculator.cagr(returns, start, end)

    assert isinstance(cagr_value, float)


def test_set_start_date_and_end_date_accepts_valid_strings():
    config = BacktestConfig(
        strategy=FakeStrategy([0]),
        symbol="TEST",
        start_date="2024-01-01",
        end_date="2024-01-02",
        cash=100.0,
    )
    backtest = Backtest(config)
    backtest.set_start_date("2024-02-01")
    backtest.set_end_date("2024-02-28")

    assert backtest.start_date == "2024-02-01"
    assert backtest.end_date == "2024-02-28"


@pytest.mark.parametrize("invalid_date", ["2024-02-30", "not-a-date", "2024/02/01"])
def test_set_start_date_rejects_invalid_string(invalid_date):
    config = BacktestConfig(
        strategy=FakeStrategy([0]),
        symbol="TEST",
        start_date="2024-01-01",
        end_date="2024-01-02",
        cash=100.0,
    )
    backtest = Backtest(config)

    with pytest.raises(ValueError, match="Date string must be in YYYY-MM-DD format"):
        backtest.set_start_date(invalid_date)


def test_backtest_result_stores_completed_backtest_outputs():
    from engine.backtest import BacktestResult

    result = BacktestResult(
        dates=pd.Index([pd.Timestamp("2024-01-01")]),
        start_date=pd.Timestamp("2024-01-01").date(),
        end_date=pd.Timestamp("2024-01-01").date(),
        metrics={"sharpe": 1.2},
        stock_df=pd.DataFrame({"adj close": [100.0]}),
        performance_chart=go.Figure(),
    )

    assert result.metrics == {"sharpe": 1.2}
    assert result.stock_df.loc[0, "adj close"] == 100.0
