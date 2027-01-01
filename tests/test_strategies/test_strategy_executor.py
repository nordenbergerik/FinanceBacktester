import pandas as pd
import pytest

from engine.strategy.strategy_executor import StrategyExecutor
from indicators.bollinger import calculate_bollinger_bands
from indicators.macd import calculate_macd
from indicators.rsi import calculate_rsi


def make_strategy(entry_conditions, exit_conditions, entry_logic="AND", exit_logic="OR", risk_management=None):
    return {
        "name": "Test strategy",
        "description": "Strategy used by unit tests",
        "entry_rules": {"logic": entry_logic, "conditions": entry_conditions},
        "exit_rules": {"logic": exit_logic, "conditions": exit_conditions},
        "risk_management": risk_management or {},
    }


def price_condition(operator, target_value, target_type="value"):
    return {
        "indicator": "PRICE",
        "params": {},
        "operator": operator,
        "target_type": target_type,
        "target_value": target_value,
    }


def test_entry_conditions_return_index_aligned_boolean_series():
    index = pd.date_range("2024-01-01", periods=3)
    prices = pd.DataFrame({"adj close": [99.0, 101.0, 100.0]}, index=index)
    executor = StrategyExecutor(
        make_strategy(
            [price_condition(">", 100), price_condition("<", 102)],
            [price_condition(">", 200)],
        )
    )

    result = executor._evaluate_entry_conditions(prices)

    pd.testing.assert_series_equal(result, pd.Series([False, True, False], index=index))
    assert result.dtype == bool


def test_or_logic_combines_conditions_row_by_row():
    prices = pd.DataFrame({"adj close": [99.0, 101.0, 103.0]})
    executor = StrategyExecutor(
        make_strategy(
            [price_condition("<", 100), price_condition(">", 102)],
            [price_condition(">", 200)],
            entry_logic="OR",
        )
    )

    assert executor._evaluate_entry_conditions(prices).tolist() == [True, False, True]


def test_indicator_target_and_sma_condition_are_evaluated():
    prices = pd.DataFrame({"adj close": [10.0, 12.0, 14.0]})
    executor = StrategyExecutor(
        make_strategy(
            [
                {
                    "indicator": "SMA",
                    "params": {"period": 2},
                    "operator": ">",
                    "target_type": "indicator",
                    "target_value": "EMA_2",
                }
            ],
            [price_condition(">", 100)],
        )
    )

    result = executor._evaluate_entry_conditions(prices)

    assert result.tolist() == [False, False, False]


def test_generate_signals_holds_position_until_exit():
    prices = pd.DataFrame({"adj close": [99.0, 101.0, 102.0, 104.0]})
    executor = StrategyExecutor(
        make_strategy(
            [price_condition(">", 100)],
            [price_condition(">", 103)],
        )
    )

    result = executor.generate_signals(prices)

    assert result.tolist() == [0.0, 1.0, 1.0, 0.0]
    assert result.index.equals(prices.index)


@pytest.mark.parametrize(
    "prices, risk_management, expected",
    [
        # No single day moves 5%, but the loss or gain since entry does.
        ([100.0, 98.0, 96.0, 94.0], {"stop_loss_pct": 0.05}, [1.0, 1.0, 1.0, 0.0]),
        ([100.0, 102.0, 104.0, 106.0], {"take_profit_pct": 0.05}, [1.0, 1.0, 1.0, 0.0]),
        # A 6% daily drop that is still above the entry price is not a stop.
        ([100.0, 104.0, 108.0, 101.5], {"stop_loss_pct": 0.05}, [1.0, 1.0, 1.0, 1.0]),
        ([100.0, 101.0], {"position_size": 0.5}, [0.5, 0.5]),
    ],
)
def test_risk_management_is_applied_from_entry_price(prices, risk_management, expected):
    executor = StrategyExecutor(
        make_strategy(
            [price_condition(">", 0)],
            [price_condition(">", 200)],
            risk_management=risk_management,
        )
    )

    assert executor.generate_signals(pd.DataFrame({"adj close": prices})).tolist() == expected


@pytest.mark.parametrize(
    "prices, risk_management, expected",
    [
        # Still above the entry level of 50 after the exit, so it stays out.
        ([100.0, 94.0, 96.0, 98.0], {"stop_loss_pct": 0.05}, [1.0, 0.0, 0.0, 0.0]),
        ([100.0, 106.0, 108.0, 110.0], {"take_profit_pct": 0.05}, [1.0, 0.0, 0.0, 0.0]),
        # Dropping below 50 resets the entry rule, so the next rise above it buys again.
        ([100.0, 94.0, 40.0, 60.0], {"stop_loss_pct": 0.05}, [1.0, 0.0, 0.0, 1.0]),
        # If the rule is already unmet when the stop triggers, no further wait is needed.
        ([100.0, 40.0, 60.0], {"stop_loss_pct": 0.05}, [1.0, 0.0, 1.0]),
    ],
)
def test_reentry_after_risk_exit_waits_for_entry_rule_to_reset(prices, risk_management, expected):
    executor = StrategyExecutor(
        make_strategy(
            [price_condition(">", 50)],
            [price_condition(">", 200)],
            risk_management=risk_management,
        )
    )

    assert executor.generate_signals(pd.DataFrame({"adj close": prices})).tolist() == expected


@pytest.mark.parametrize("band", ["BOLLINGER_UPPER", "BOLLINGER_MIDDLE", "BOLLINGER_LOWER"])
def test_bollinger_bands_work_as_indicator_and_target(band):
    prices = pd.DataFrame({"adj close": [10.0, 12.0, 20.0, 5.0]})
    column = band.removeprefix("BOLLINGER_").lower() + "_band"
    values = calculate_bollinger_bands(prices["adj close"], window=2)[column]
    as_indicator = {**price_condition(">", 11), "indicator": band, "params": {"period": 2}}
    as_target = price_condition("<", f"{band}_2", target_type="indicator")
    executor = StrategyExecutor(make_strategy([as_indicator], [as_target]))

    assert executor._evaluate_entry_conditions(prices).tolist() == (values > 11).tolist()
    assert executor._evaluate_exit_conditions(prices).tolist() == (prices["adj close"] < values).tolist()


def test_invalid_logic_operator_is_rejected():
    executor = StrategyExecutor(
        make_strategy([price_condition(">", 100)], [price_condition(">", 200)])
    )

    with pytest.raises(ValueError, match="Invalid logic operator"):
        executor._combine_conditions([pd.Series([True])], "XOR", pd.RangeIndex(1))


def test_macd_can_be_compared_with_its_signal_line():
    prices = pd.DataFrame({"adj close": [10.0, 11.0, 13.0, 12.0, 9.0, 8.0, 10.0, 14.0]})
    windows = {"fast_period": 2, "slow_period": 3, "signal_period": 2}
    macd = calculate_macd(prices["adj close"], fast=2, slow=3, signal=2)
    above_signal = {**price_condition(">", "MACD_SIGNAL", "indicator"), "indicator": "MACD", "params": windows}
    executor = StrategyExecutor(make_strategy([above_signal], [price_condition(">", 100)]))

    result = executor._evaluate_entry_conditions(prices)

    assert result.tolist() == (macd["macd"] > macd["signal"]).tolist()
    assert result.any() and not result.all()


def test_rsi_without_period_uses_14_days():
    prices = pd.DataFrame({"adj close": [100.0 + (i * 7) % 11 for i in range(40)]})
    rsi_rule = {**price_condition("<", 50), "indicator": "RSI"}
    executor = StrategyExecutor(make_strategy([rsi_rule], [price_condition(">", 1000)]))

    expected = calculate_rsi(prices["adj close"], window=14) < 50
    assert executor._evaluate_entry_conditions(prices).tolist() == expected.tolist()


def test_indicator_can_be_compared_with_price():
    prices = pd.DataFrame({"adj close": [10.0, 12.0, 8.0]})
    rule = {**price_condition("<", "PRICE", "indicator"), "indicator": "SMA", "params": {"period": 2}}
    executor = StrategyExecutor(make_strategy([rule], [price_condition(">", 100)]))

    assert executor._evaluate_entry_conditions(prices).tolist() == [False, True, False]
