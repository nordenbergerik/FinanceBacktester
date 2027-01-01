from engine.strategy.base import Strategy
import pandas as pd

class MockStrategy(Strategy):
    """A simple example strategy that generates signals from adjusted-close momentum."""

    def __init__(self):
        super().__init__() 
            
    def generate_signals(self, df: pd.DataFrame) -> pd.Series:
        """Generate long/short signals using a price momentum threshold.

        Positions are set to 1 when the adjusted close is significantly above the previous adjusted close,
        and -1 when price has dropped sharply. A position is held until the opposite signal occurs.
        """
        prices = df["adj close"]
        previous_prices = prices.shift(1)
        threshold = 0.02
        signals = pd.Series(float("nan"), index=df.index)
        signals[prices > previous_prices * (1 + threshold)] = 1
        signals[prices < previous_prices * (1 - threshold)] = -1
        return signals.ffill().fillna(0)
