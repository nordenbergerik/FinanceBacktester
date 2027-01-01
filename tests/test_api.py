from datetime import date

import pandas as pd
import plotly.graph_objs as go
import pytest
from fastapi import HTTPException
from openai import OpenAIError
from pydantic import ValidationError

import api.routes.backtests as backtests_module
from api.routes.backtests import generate_strategy, list_strategies, run_backtest
from api.schemas import BacktestRequest, PromptRequest
from engine.strategy.examples.presets import get_strategy_preset
from engine.strategy.strategy_schema import StrategySchema
from engine.strategy.strategy_executor import StrategyExecutor


@pytest.mark.parametrize("strategy_id", ["rsi_mean_reversion", "sma_trend", "ema_momentum"])
def test_strategy_presets_build_valid_executors(strategy_id):
    preset = get_strategy_preset(strategy_id)

    executor = StrategyExecutor(preset["strategy"])

    assert executor.strategy.name == preset["strategy"]["name"]


def test_strategy_list_matches_registered_presets():
    strategies = list_strategies()

    assert [strategy.id for strategy in strategies] == [
        "mock",
        "rsi_mean_reversion",
        "sma_trend",
        "ema_momentum",
    ]
    assert all(strategy.description for strategy in strategies)


@pytest.mark.parametrize(
    "payload",
    [
        {"symbol": "", "start_date": "2024-01-01", "end_date": "2024-01-02", "cash": 1000},
        {"symbol": "AAPL", "start_date": "2024-01-01", "end_date": "2024-01-02", "cash": 0},
        {"symbol": "AAPL", "start_date": "2024-01-01", "end_date": "2024-01-02", "cash": 1000, "strategy": "unknown"},
        {"symbol": "AAPL", "start_date": "2024-01-01", "end_date": "2024-01-02", "cash": 1000, "trading_cost_pct": -0.01},
    ],
)
def test_backtest_request_rejects_invalid_values(payload):
    with pytest.raises(ValidationError):
        BacktestRequest(**payload)


def test_backtest_request_accepts_generated_strategy():
    request = BacktestRequest(
        symbol="AAPL",
        start_date="2024-01-01",
        end_date="2024-01-02",
        cash=1000,
        strategy={
            "name": "Generated RSI strategy",
            "description": "Enter and exit using RSI.",
            "entry_rules": {
                "logic": "AND",
                "conditions": [
                    {
                        "indicator": "RSI",
                        "params": {"period": 14},
                        "operator": "<",
                        "target_type": "value",
                        "target_value": 30,
                    }
                ],
            },
            "exit_rules": {
                "logic": "OR",
                "conditions": [
                    {
                        "indicator": "RSI",
                        "params": {"period": 14},
                        "operator": ">",
                        "target_type": "value",
                        "target_value": 70,
                    }
                ],
            },
        },
    )

    assert isinstance(request.strategy, StrategySchema)
    assert request.strategy.name == "Generated RSI strategy"


def test_run_backtest_rejects_reversed_dates():
    request = BacktestRequest(
        symbol="AAPL",
        start_date="2024-01-02",
        end_date="2024-01-01",
        cash=1000,
    )

    with pytest.raises(HTTPException) as error:
        run_backtest(request)

    assert error.value.status_code == 422


def test_run_backtest_serializes_engine_result(monkeypatch):
    index = pd.to_datetime(["2024-01-01", "2024-01-02"])

    class FakeBacktest:
        def __init__(self, config):
            self.portfolio_value = [1000.0, 1015.0]

        def run(self):
            return type(
                "FakeResult",
                (),
                {
                    "metrics": {"sharpe": 1.25},
                    "dates": index,
                    "start_date": index.min().date(),
                    "end_date": index.max().date(),
                    "stock_df": pd.DataFrame({"adj close": [100.0, 101.5]}, index=index),
                    "performance_chart": go.Figure(
                        data=[go.Scatter(x=index, y=[1.0, 1.015], name="Strategy")]
                    ),
                },
            )()

    monkeypatch.setattr(backtests_module, "Backtest", FakeBacktest)

    result = run_backtest(
        BacktestRequest(
            symbol="aapl",
            start_date="2024-01-01",
            end_date="2024-01-02",
            cash=1000,
            strategy="sma_trend",
        )
    )

    assert result.symbol == "AAPL"
    assert result.strategy == "sma_trend"
    assert result.metrics == {"sharpe": 1.25}
    assert result.dates == [date(2024, 1, 1), date(2024, 1, 2)]
    assert result.prices == [100.0, 101.5]
    assert result.portfolio_values == [1000.0, 1015.0]
    assert result.performance_chart["data"][0]["name"] == "Strategy"


def test_run_backtest_executes_generated_strategy(monkeypatch):
    index = pd.to_datetime(["2024-01-01", "2024-01-02"])
    captured_configs = []
    custom_strategy = {
        "name": "Generated RSI strategy",
        "description": "Enter and exit using RSI.",
        "entry_rules": {
            "logic": "AND",
            "conditions": [
                {
                    "indicator": "RSI",
                    "params": {"period": 14},
                    "operator": "<",
                    "target_type": "value",
                    "target_value": 30,
                }
            ],
        },
        "exit_rules": {
            "logic": "OR",
            "conditions": [
                {
                    "indicator": "RSI",
                    "params": {"period": 14},
                    "operator": ">",
                    "target_type": "value",
                    "target_value": 70,
                }
            ],
        },
    }

    class FakeBacktest:
        def __init__(self, config):
            captured_configs.append(config)
            self.portfolio_value = [1000.0, 1015.0]

        def run(self):
            return type(
                "FakeResult",
                (),
                {
                    "metrics": {"sharpe": 1.25},
                    "dates": index,
                    "start_date": index.min().date(),
                    "end_date": index.max().date(),
                    "stock_df": pd.DataFrame({"adj close": [100.0, 101.5]}, index=index),
                    "performance_chart": go.Figure(
                        data=[go.Scatter(x=index, y=[1.0, 1.015], name="Strategy")]
                    ),
                },
            )()

    monkeypatch.setattr(backtests_module, "Backtest", FakeBacktest)

    result = run_backtest(
        BacktestRequest(
            symbol="AAPL",
            start_date="2024-01-01",
            end_date="2024-01-02",
            cash=1000,
            trading_cost_pct=0.001,
            strategy=custom_strategy,
        )
    )

    assert result.strategy == "Generated RSI strategy"
    assert len(captured_configs) == 1
    assert captured_configs[0].trading_cost_pct == 0.001
    assert isinstance(captured_configs[0].strategy, StrategyExecutor)
    assert captured_configs[0].strategy.strategy.name == "Generated RSI strategy"


def test_generate_strategy_without_api_key_returns_clear_error(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    with pytest.raises(HTTPException) as error:
        generate_strategy(PromptRequest(prompt="Buy low"))

    assert error.value.status_code == 503
    assert "OPENAI_API_KEY" in error.value.detail


def test_generate_strategy_reports_openai_failures(monkeypatch):
    def fail(prompt):
        raise OpenAIError("rate limited")

    monkeypatch.setattr(backtests_module.strategy_generator, "generate_strategy", fail)

    with pytest.raises(HTTPException) as error:
        generate_strategy(PromptRequest(prompt="Buy low"))

    assert error.value.status_code == 502
    assert "rate limited" in error.value.detail


def test_generate_strategy_reports_unusable_rules(monkeypatch):
    def unusable(prompt):
        StrategySchema.model_validate({})

    monkeypatch.setattr(backtests_module.strategy_generator, "generate_strategy", unusable)

    with pytest.raises(HTTPException) as error:
        generate_strategy(PromptRequest(prompt="Buy low"))

    assert error.value.status_code == 502
    assert "try rephrasing" in error.value.detail
