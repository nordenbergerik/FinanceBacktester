from pydantic import BaseModel, ConfigDict, Field, model_validator
from typing import Literal, Union, List, Optional

OperatorType = Literal["<", ">", "==", "<=", ">="]
IndicatorName = Literal["PRICE", "SMA", "EMA", "RSI", "MACD", "BOLLINGER_UPPER", "BOLLINGER_MIDDLE", "BOLLINGER_LOWER"]

# Conventional periods used when a rule leaves the period out. SMA and EMA have none.
DEFAULT_PERIODS = {"RSI": 14, "BOLLINGER_UPPER": 20, "BOLLINGER_MIDDLE": 20, "BOLLINGER_LOWER": 20}
PERIOD_INDICATORS = {"SMA", "EMA", *DEFAULT_PERIODS}
MACD_TARGETS = {"MACD": "macd", "MACD_SIGNAL": "signal", "MACD_HISTOGRAM": "histogram"}


def parse_indicator_target(target: str) -> tuple[str, dict]:
    """Split an indicator target such as 'SMA_200' into an indicator name and its parameters."""
    if target == "PRICE":
        return "PRICE", {}
    if target in MACD_TARGETS:
        return "MACD", {"component": MACD_TARGETS[target]}
    if target in DEFAULT_PERIODS:
        return target, {"period": DEFAULT_PERIODS[target]}

    name, _, period = target.rpartition("_")
    if name in PERIOD_INDICATORS and period.isdecimal() and int(period) > 0:
        return name, {"period": int(period)}
    raise ValueError(
        f"Invalid indicator target '{target}'. Use PRICE, MACD, MACD_SIGNAL, MACD_HISTOGRAM, "
        "or an indicator with a period such as SMA_200, EMA_20, RSI_14 or BOLLINGER_LOWER_20"
    )


class IndicatorParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    period: Optional[int] = Field(default=None, description="Window size. Required for SMA and EMA")
    fast_period: Optional[int] = Field(default=None, description="Fast MACD EMA window")
    slow_period: Optional[int] = Field(default=None, description="Slow MACD EMA window")
    signal_period: Optional[int] = Field(default=None, description="MACD signal EMA window")
    num_std_dev: Optional[float] = Field(default=None, description="Bollinger band standard deviation multiplier")
    component: Optional[Literal["macd", "signal", "histogram"]] = Field(
        default=None,
        description="MACD series to compare",
    )

# Model for a single condition (e.g., RSI < 30)
class Condition(BaseModel):
    indicator: IndicatorName = Field(description="Indicator to be evaluated")
    params: IndicatorParams = Field(default_factory=IndicatorParams, description="Parameters for the indicator")
    operator: OperatorType = Field(description="Comparison operator")
    target_type: Literal["value", "indicator"] = Field(description="Whether comparison is against a fixed value or another indicator")
    target_value: Union[float, str] = Field(description="Numeric threshold (e.g., 30), or another indicator: PRICE, MACD, MACD_SIGNAL, MACD_HISTOGRAM, or a name with a period (e.g., 'SMA_200', 'BOLLINGER_LOWER_20')")

    @model_validator(mode="after")
    def check_rule_can_be_evaluated(self):
        """Reject rules the executor cannot calculate, before a backtest starts."""
        period = self.params.period
        if self.indicator in PERIOD_INDICATORS:
            if period is None and self.indicator not in DEFAULT_PERIODS:
                raise ValueError(f"{self.indicator} needs a period, e.g. {{'period': 20}}")
            if period is not None and period < 1:
                raise ValueError(f"{self.indicator} period must be at least 1")

        if self.target_type == "indicator":
            parse_indicator_target(str(self.target_value))
        else:
            try:
                self.target_value = float(self.target_value)
            except ValueError:
                raise ValueError(f"'{self.target_value}' is not a number, but target_type is 'value'") from None
        return self

# Rule set for entry or exit
class RuleGroup(BaseModel):
    logic: Literal["AND", "OR"] = Field(default="AND", description="How conditions should be combined")
    conditions: List[Condition]

# Risk management rules
class RiskRules(BaseModel):
    stop_loss_pct: Optional[float] = Field(None, description="Stop loss percentage, e.g. 0.02 for 2%")
    take_profit_pct: Optional[float] = Field(None, description="Take profit percentage, e.g. 0.05 for 5%")
    position_size: float = Field(default=1.0, description="Portion of capital to invest (0.0 - 1.0). Use 1.0 unless the user asks for less")

# Main model for the entire strategy
class StrategySchema(BaseModel):
    name: str = Field(description="Name of the strategy")
    description: str = Field(description="Short description of the logic")
    entry_rules: RuleGroup = Field(description="Conditions for entering a position (Buy)")
    exit_rules: RuleGroup = Field(description="Conditions for exiting a position (Sell)")
    risk_management: RiskRules = Field(default_factory=RiskRules)

# EXAMPLE JSON
# {
#   "name": "RSI Mean Reversion",
#   "description": "Buy when oversold during a long-term uptrend",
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