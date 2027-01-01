import pandas as pd
from abc import ABC, abstractmethod

class Strategy(ABC):
    """Abstract base class for trading strategies that generate entry/exit signals."""

    @abstractmethod
    def generate_signals(self, df: pd.DataFrame) -> pd.Series:
        """Return the target position for each row of the provided market data.

        Values are fractions of capital from -1 (fully short) to 1 (fully long).
        0 means no position, and NaN means keep the previous position.
        """
        pass