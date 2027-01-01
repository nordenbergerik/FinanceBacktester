import pandas as pd

from engine.strategy.base import Strategy
from engine.strategy.strategy_schema import (
    DEFAULT_PERIODS,
    Condition,
    IndicatorName,
    StrategySchema,
    parse_indicator_target,
)
from engine.strategy.strategy_validator import validate_strategy
from indicators.bollinger import calculate_bollinger_bands
from indicators.ema import calculate_ema
from indicators.sma import calculate_sma
from indicators.rsi import calculate_rsi
from indicators.macd import calculate_macd


class StrategyExecutor(Strategy):
    """Turns rule-based strategies, such as presets and AI-generated ones, into target positions."""

    def __init__(self, strategy: dict):
        """Validate and store a dictionary-based trading strategy."""
        validate_strategy(strategy)
        self.strategy = StrategySchema(**strategy)

    def generate_signals(self, df: pd.DataFrame):
        """Generate target positions, including configured risk exits.

        A position is entered at the close of the day its entry conditions are met.
        Stop loss and take profit are measured from that close. An exit takes
        priority over an entry on the same day. After a stop loss or take profit,
        the entry conditions must stop being met before a new position is opened.
        """
        entries = self._evaluate_entry_conditions(df)
        exits = self._evaluate_exit_conditions(df)
        risk = self.strategy.risk_management

        positions = []
        entry_price = None  # None while no position is open
        wait_for_reset = False  # True after a risk exit, until the entry rule is no longer met
        for price, entry_met, exit_met in zip(df["adj close"], entries, exits):
            wait_for_reset = wait_for_reset and entry_met
            if entry_price is not None:
                if self._risk_exit_triggered(price / entry_price - 1):
                    entry_price = None
                    wait_for_reset = entry_met
                elif exit_met:
                    entry_price = None
            elif entry_met and not exit_met and not wait_for_reset:
                entry_price = price
            positions.append(0.0 if entry_price is None else risk.position_size)

        return pd.Series(positions, index=df.index, dtype="float64")

    def _evaluate_entry_conditions(self, df: pd.DataFrame) -> pd.Series:
        """Combine all configured entry conditions into one boolean series."""
        entry_conditions = self.strategy.entry_rules.conditions
        entry_logic = self.strategy.entry_rules.logic
        entry_results = [self._evaluate_condition(df, cond) for cond in entry_conditions]
        return self._combine_conditions(entry_results, entry_logic, df.index)

    def _evaluate_exit_conditions(self, df: pd.DataFrame) -> pd.Series:
        """Combine all configured exit conditions into one boolean series."""
        exit_conditions = self.strategy.exit_rules.conditions
        exit_logic = self.strategy.exit_rules.logic
        exit_results = [self._evaluate_condition(df, cond) for cond in exit_conditions]
        return self._combine_conditions(exit_results, exit_logic, df.index)

    def _risk_exit_triggered(self, return_since_entry: float) -> bool:
        """Check whether the return since entry has reached the stop loss or take profit."""
        risk = self.strategy.risk_management
        if risk.stop_loss_pct is not None and return_since_entry <= -risk.stop_loss_pct:
            return True
        return risk.take_profit_pct is not None and return_since_entry >= risk.take_profit_pct

    def _combine_conditions(self, results: list[pd.Series], logic: str, index) -> pd.Series:
        """Combine condition results row by row using AND or OR logic."""
        if not results:
            return pd.Series(False, index=index, dtype=bool)

        combined = pd.concat(results, axis=1)
        if logic == "AND":
            return combined.all(axis=1)
        elif logic == "OR":
            return combined.any(axis=1)
        else:
            raise ValueError(f"Invalid logic operator: {logic}. Expected 'AND' or 'OR'.")

    def _evaluate_condition(self, df: pd.DataFrame, condition: Condition) -> pd.Series:
        """Evaluate one condition against prices or a calculated indicator."""
        params = condition.params.model_dump(exclude_none=True)
        values = self._calculate_indicator(df, condition.indicator, params)

        if condition.target_type == "value":
            target = condition.target_value
        else:
            target_name, target_params = parse_indicator_target(str(condition.target_value))
            # Share settings such as the MACD windows, but not the period or component,
            # which the target names itself.
            shared = {key: value for key, value in params.items() if key not in ("period", "component")}
            target = self._calculate_indicator(df, target_name, {**shared, **target_params})

        comparisons = {
            "<": values < target,
            ">": values > target,
            "==": values == target,
            "<=": values <= target,
            ">=": values >= target,
        }
        # Indicators are NaN until they have enough history, and those days never meet a condition.
        return comparisons[condition.operator].fillna(False).astype(bool)

    def _calculate_indicator(self, df: pd.DataFrame, indicator: IndicatorName, params: dict):
        """Dispatch an indicator name to its calculation function."""
        prices = df["adj close"]
        period = params.get("period", DEFAULT_PERIODS.get(indicator))
        match indicator:
            case "PRICE":
                return prices
            case "SMA":
                return calculate_sma(prices=prices, window=period)
            case "RSI":
                return calculate_rsi(prices=prices, window=period)
            case "MACD":
                macd = calculate_macd(prices=prices, fast=params.get("fast_period", 12), slow=params.get("slow_period", 26), signal=params.get("signal_period", 9))
                return macd[params.get("component", "macd")]
            case "EMA":
                return calculate_ema(prices=prices, window=period)
            case "BOLLINGER_UPPER" | "BOLLINGER_MIDDLE" | "BOLLINGER_LOWER":
                bands = calculate_bollinger_bands(prices=prices, window=period, num_std_dev=params.get("num_std_dev", 2))
                return bands[f"{indicator.removeprefix('BOLLINGER_').lower()}_band"]
            case _:
                raise ValueError(
                    f"Invalid indicator: '{indicator}'. Expected one of: ['PRICE', 'SMA', 'EMA', 'RSI', 'MACD', 'BOLLINGER_UPPER', 'BOLLINGER_MIDDLE', 'BOLLINGER_LOWER']"
                )
