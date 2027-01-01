import pandas as pd

from engine.strategy.base import Strategy
from engine.strategy.strategy_schema import IndicatorName, StrategySchema, Condition
from engine.strategy.strategy_validator import validate_strategy
from indicators.bollinger import calculate_bollinger_bands
from indicators.ema import calculate_ema
from indicators.sma import calculate_sma
from indicators.rsi import calculate_rsi
from indicators.macd import calculate_macd


class StrategyExecutor(Strategy):
    def __init__(self, strategy: dict):
        """Validate and store a dictionary-based trading strategy."""
        validate_strategy(strategy)
        self.strategy = StrategySchema(**strategy)

    def generate_signals(self, df: pd.DataFrame):
        """Generate target positions, including configured risk exits.

        A position is entered at the close of the day its entry conditions are met.
        Stop loss and take profit are measured from that close. An exit takes
        priority over an entry on the same day.
        """
        entries = self._evaluate_entry_conditions(df)
        exits = self._evaluate_exit_conditions(df)
        risk = self.strategy.risk_management

        positions = []
        entry_price = None
        for price, enter, leave in zip(df["adj close"], entries, exits):
            if entry_price is not None:
                if leave or self._risk_exit_triggered(price / entry_price - 1):
                    entry_price = None
            elif enter and not leave:
                entry_price = price
            positions.append(0.0 if entry_price is None else risk.position_size)

        return pd.Series(positions, index=df.index, dtype="float64")

    def _evaluate_strategy(self, df: pd.DataFrame) -> pd.Series:
        """Evaluate the strategy's entry conditions for the supplied prices."""
        return self._evaluate_entry_conditions(df)

    def _evaluate_entry_conditions(self, df: pd.DataFrame) -> pd.Series:
        """Combine all configured entry conditions into one boolean series."""
        entry_conditions = self.strategy.entry_rules.conditions
        entry_logic_operator = self.strategy.entry_rules.logic
        entry_results = [self._evaluate_condition(df, cond) for cond in entry_conditions]
        return self._logic_operator(entry_results, entry_logic_operator, df.index)

    def _evaluate_exit_conditions(self, df: pd.DataFrame) -> pd.Series:
        """Combine all configured exit conditions into one boolean series."""
        exit_conditions = self.strategy.exit_rules.conditions
        exit_logic_operator = self.strategy.exit_rules.logic
        exit_results = [self._evaluate_condition(df, cond) for cond in exit_conditions]
        return self._logic_operator(exit_results, exit_logic_operator, df.index)

    def _risk_exit_triggered(self, return_since_entry: float) -> bool:
        """Check whether the return since entry has reached the stop loss or take profit."""
        risk = self.strategy.risk_management
        if risk.stop_loss_pct is not None and return_since_entry <= -risk.stop_loss_pct:
            return True
        return risk.take_profit_pct is not None and return_since_entry >= risk.take_profit_pct

    def _logic_operator(self, results: list[pd.Series], operator: str, index) -> pd.Series:
        """Combine condition results row by row using AND or OR logic."""
        if not results:
            return pd.Series(False, index=index, dtype=bool)

        combined = pd.concat(results, axis=1)
        if operator == "AND":
            return combined.all(axis=1)
        elif operator == "OR":
            return combined.any(axis=1)
        else:
            raise ValueError(f"Invalid logic operator: {operator}. Expected 'AND' or 'OR'.")

    def _evaluate_condition(self, df: pd.DataFrame, condition: Condition) -> pd.Series:
        """Evaluate one condition against prices or a calculated indicator."""
        params = condition.params.model_dump(exclude_none=True)
        if condition.indicator == "PRICE":
            values = df["adj close"]
        else:
            values = self._calculate_indicator(df, condition.indicator, params)
            if isinstance(values, pd.DataFrame):
                component = params.get("component", "macd")
                if component not in values:
                    raise ValueError(f"Invalid MACD component: '{component}'")
                values = values[component]

        if condition.target_type == "value":
            target = condition.target_value
        else:
            target_name, separator, target_period = str(condition.target_value).rpartition("_")
            if not separator or not target_period.isdigit():
                raise ValueError("Indicator targets must use the format 'INDICATOR_PERIOD'")
            target = self._calculate_indicator(
                df,
                target_name,
                {"period": int(target_period)},
            )

        comparisons = {
            "<": values < target,
            ">": values > target,
            "==": values == target,
            "<=": values <= target,
            ">=": values >= target,
        }
        return comparisons[condition.operator].fillna(False).astype(bool)

    def _calculate_indicator(self, df: pd.DataFrame, indicator: IndicatorName, params: dict):
        """Dispatch an indicator name to its calculation function."""
        match indicator:
            case "SMA":
                return calculate_sma(prices=df["adj close"], window=params.get("period"))
            case "RSI":
                return calculate_rsi(prices=df["adj close"], window=params.get("period"))
            case "MACD":
                return calculate_macd(prices=df["adj close"], fast=params.get("fast_period", 12), slow=params.get("slow_period", 26), signal=params.get("signal_period", 9))
            case "EMA":
                return calculate_ema(prices=df["adj close"], window=params.get("period"))
            case "BOLLINGER_UPPER":
                return calculate_bollinger_bands(prices=df["adj close"], window=params.get("period", 20), num_std_dev=params.get("num_std_dev", 2))["upper_band"]
            case "BOLLINGER_MIDDLE":
                return calculate_bollinger_bands(prices=df["adj close"], window=params.get("period", 20), num_std_dev=params.get("num_std_dev", 2))["middle_band"]
            case "BOLLINGER_LOWER":
                return calculate_bollinger_bands(prices=df["adj close"], window=params.get("period", 20), num_std_dev=params.get("num_std_dev", 2))["lower_band"]
            case _:
                raise ValueError(
                    f"Invalid indicator: '{indicator}'. Expected one of: ['SMA', 'EMA', 'RSI', 'MACD', 'BOLLINGER_UPPER', 'BOLLINGER_MIDDLE', 'BOLLINGER_LOWER']"
                )

# EXAMPLE JSON
# {
#   "name": "RSI Mean Reversion",
#   "description": "Köp vid översålt läge över långsiktig trend",
#   "entry_rules": {
#     "logic": "AND",
#     "conditions": [
#       {
#         "indicator": "RSI",
#         "params": {"period": 14},
#         "operator": "<",
#         "target_type": "value",
#         "target_value": 30
#       },
#       {
#         "indicator": "PRICE",
#         "params": {},
#         "operator": ">",
#         "target_type": "indicator",
#         "target_value": "SMA_200"
#       }
#     ]
#   },
#   "exit_rules": {
#     "logic": "OR",
#     "conditions": [
#       {
#         "indicator": "RSI",
#         "params": {"period": 14},
#         "operator": ">",
#         "target_type": "value",
#         "target_value": 70
#       }
#     ]
#   },
#   "risk_management": {
#     "stop_loss_pct": 0.03,
#     "take_profit_pct": 0.08,
#     "position_size": 1.0
#   }
# }