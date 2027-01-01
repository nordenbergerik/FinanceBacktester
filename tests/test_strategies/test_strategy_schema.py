import pytest
from pydantic import ValidationError

from engine.strategy.strategy_schema import Condition, RuleGroup, StrategySchema


def test_strategy_schema_builds_nested_rule_models():
    strategy = StrategySchema(
        name="RSI strategy",
        description="Test strategy",
        entry_rules=RuleGroup(
            logic="AND",
            conditions=[
                Condition(
                    indicator="RSI",
                    params={"period": 14},
                    operator="<",
                    target_type="value",
                    target_value=30,
                )
            ],
        ),
        exit_rules=RuleGroup(
            conditions=[
                Condition(
                    indicator="PRICE",
                    operator=">",
                    target_type="indicator",
                    target_value="SMA_20",
                )
            ],
        ),
    )

    assert strategy.entry_rules.logic == "AND"
    assert strategy.exit_rules.logic == "AND"
    assert strategy.entry_rules.conditions[0].target_value == 30


def test_strategy_schema_rejects_invalid_condition_values():
    with pytest.raises(ValidationError):
        Condition(
            indicator="RSI",
            operator="!=",
            target_type="value",
            target_value=30,
        )

    with pytest.raises(ValidationError):
        Condition(
            indicator="RSI",
            operator="<",
            target_type="unsupported",
            target_value=30,
        )


def test_indicator_params_are_strict_and_reject_unknown_fields():
    with pytest.raises(ValidationError):
        Condition(
            indicator="RSI",
            params={"period": 14, "unsupported": True},
            operator="<",
            target_type="value",
            target_value=30,
        )


def test_strategy_schema_uses_strict_object_for_openai_params():
    from openai.lib._pydantic import to_strict_json_schema

    schema = to_strict_json_schema(StrategySchema)
    params_schema = schema["$defs"]["Condition"]["properties"]["params"]

    assert params_schema["additionalProperties"] is False


@pytest.mark.parametrize(
    "overrides, message",
    [
        ({"indicator": "SMA"}, "SMA needs a period"),
        ({"indicator": "EMA"}, "EMA needs a period"),
        ({"indicator": "RSI", "params": {"period": 0}}, "at least 1"),
        ({"target_type": "indicator", "target_value": "MACD_9"}, "Invalid indicator target"),
        ({"target_type": "indicator", "target_value": "SMA"}, "Invalid indicator target"),
        ({"target_type": "value", "target_value": "SMA_20"}, "is not a number"),
    ],
)
def test_rules_that_cannot_be_calculated_are_rejected(overrides, message):
    rule = {"indicator": "PRICE", "operator": ">", "target_type": "value", "target_value": 1}

    with pytest.raises(ValidationError, match=message):
        Condition(**{**rule, **overrides})


def test_numeric_text_target_is_converted():
    rule = Condition(indicator="RSI", operator="<", target_type="value", target_value="30")

    assert rule.target_value == 30.0
