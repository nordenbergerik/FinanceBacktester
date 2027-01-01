import json

from fastapi import APIRouter, HTTPException
from openai import OpenAIError
from pydantic import ValidationError

from api.schemas import BacktestRequest, BacktestResponse, PromptRequest, StrategySummary
from engine.backtest import Backtest
from engine.backtest_config import BacktestConfig
from engine.data.loader import DataLoader
from engine.strategy.examples.mock_strategy import MockStrategy
from engine.strategy.examples.presets import get_strategy_preset, list_strategy_presets
from engine.strategy.strategy_executor import StrategyExecutor
from engine.strategy.strategy_schema import StrategySchema
from services import strategy_generator


router = APIRouter(prefix="/api/backtests", tags=["backtests"])


@router.get("/strategies", response_model=list[StrategySummary])
def list_strategies() -> list[StrategySummary]:
	"""List the built-in strategies that the frontend can offer."""
	return [StrategySummary(**strategy) for strategy in list_strategy_presets()]


@router.post("", response_model=BacktestResponse)
def run_backtest(request: BacktestRequest) -> BacktestResponse:
	"""Run a registered strategy for the requested asset and dates."""
	if request.start_date >= request.end_date:
		raise HTTPException(status_code=422, detail="start_date must be before end_date")

	try:
		if isinstance(request.strategy, StrategySchema):
			strategy = StrategyExecutor(request.strategy.model_dump())
			strategy_name = request.strategy.name
		else:
			preset = get_strategy_preset(request.strategy)
			strategy = MockStrategy() if preset["kind"] == "mock" else StrategyExecutor(preset["strategy"])
			strategy_name = request.strategy

		config = BacktestConfig(
			strategy=strategy,
			symbol=request.symbol.upper(),
			loader=DataLoader(),
			start_date=request.start_date,
			end_date=request.end_date,
			cash=request.cash,
			trading_cost_pct=request.trading_cost_pct,
		)
		backtest = Backtest(config)
		result = backtest.run()
	# Loading data or running the strategy can fail in many ways, so show the reason to the user.
	except Exception as error:
		raise HTTPException(status_code=502, detail=str(error)) from error

	# Convert pandas and NumPy values to plain types that can be sent as JSON.
	metrics = {name: float(value) for name, value in result.metrics.items()}
	dates = [timestamp.date() for timestamp in result.dates]
	prices = [float(value) for value in result.stock_df["adj close"].tolist()]
	performance_chart = json.loads(result.performance_chart.to_json())

	return BacktestResponse(
		symbol=config.symbol,
		strategy=strategy_name,
		start_date=result.start_date,
		end_date=result.end_date,
		metrics=metrics,
		dates=dates,
		prices=prices,
		portfolio_values=[float(value) for value in backtest.portfolio_value],
		performance_chart=performance_chart,
	)

@router.post("/generate_strategy", response_model=StrategySchema)
def generate_strategy(prompt_request: PromptRequest) -> StrategySchema:
	"""Turn a plain-language prompt into a strategy that can be backtested."""
	try:
		return strategy_generator.generate_strategy(prompt=prompt_request.prompt)
	except strategy_generator.MissingApiKeyError as error:
		raise HTTPException(status_code=503, detail=str(error)) from error
	except OpenAIError as error:
		raise HTTPException(status_code=502, detail=f"OpenAI request failed: {error}") from error
	except ValidationError as error:
		reasons = "; ".join(issue["msg"] for issue in error.errors())
		raise HTTPException(
			status_code=502,
			detail=f"The generated strategy was not usable, try rephrasing it. {reasons}",
		) from error
