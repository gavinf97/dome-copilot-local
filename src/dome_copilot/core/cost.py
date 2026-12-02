"""Prices, estimates and the spending limit of one run."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from .config_file import MODELS
from .errors import RunError


@dataclass(frozen=True)
class Rate:
    input_miss: float
    input_hit: float
    output: float

    def cost(self, miss: int, hit: int, output: int) -> float:
        return (miss * self.input_miss + hit * self.input_hit + output * self.output) / 1_000_000


def _is_peak(price: dict, at: datetime) -> bool:
    hour = at.hour + at.minute / 60
    return at.weekday() < 5 and any(a <= hour < b for a, b in price["peakHoursUtc"])


def _rate(values: dict) -> Rate:
    return Rate(values["inputMiss"], values["inputHit"], values["output"])


def rate_for(model: str, at: datetime) -> Rate | None:
    """The price now, or the peak price when a peak period starts within the next 10 minutes."""
    price = MODELS["prices"].get(model)
    if price is None:
        return None
    peak = any(_is_peak(price, at + timedelta(minutes=m)) for m in (0, 10))
    return _rate(price["peak"] if peak else price["offPeak"])


def estimate_tokens(text: str) -> int:
    """A cautious count. English text is about 4 bytes a token and this assumes 3."""
    return len(text.encode("utf-8", "replace")) // 3 + 50


def now_utc() -> datetime:
    return datetime.now(UTC)


class Ledger:
    """Holds back the worst cost of each call before it is made, and corrects it after.

    Without a known price or a spending limit, cost is None and nothing is held back.
    """

    def __init__(
        self, model: str, limit_usd: float, priced: bool, clock: Callable[[], datetime] = now_utc
    ) -> None:
        self._model = model
        self._limit = limit_usd
        self._priced = priced
        self._clock = clock
        self._held = 0.0
        self._calls = 0
        self.spent = 0.0
        self.input_tokens = 0
        self.output_tokens = 0

    @property
    def priced(self) -> bool:
        return self._priced

    @property
    def cost_usd(self) -> float | None:
        return round(self.spent, 6) if self._priced else None

    @property
    def waiting(self) -> bool:
        return self._calls > 0

    def _now(self) -> Rate:
        rate = rate_for(self._model, self._clock())
        if rate is None:
            raise RunError("cost_cap", "The cost of this model is not known, so it was not used.")
        return rate

    def hold(self, input_tokens: int, wanted: int, least: int) -> tuple[int, float]:
        """Returns (output token limit, amount held). Lowers the limit to fit, or refuses."""
        if not self._priced:
            return wanted, 0.0
        rate = self._now()
        left = self._limit - self.spent - self._held
        afford = int((left - rate.cost(input_tokens, 0, 0)) * 1_000_000 / rate.output)
        if afford < least:
            raise RunError("cost_cap", "This run reached its cost limit, so it stopped early.")
        tokens = min(wanted, afford)
        amount = rate.cost(input_tokens, 0, tokens)
        self._held += amount
        self._calls += 1
        return tokens, amount

    def _give_back(self, amount: float) -> None:
        if self._priced:
            self._held -= amount
            self._calls -= 1

    def settle(self, amount: float, miss: int, hit: int, output: int) -> None:
        self._give_back(amount)
        self.input_tokens += miss + hit
        self.output_tokens += output
        if self._priced:
            self.spent += self._now().cost(miss, hit, output)

    def release(self, amount: float) -> None:
        self._give_back(amount)

    def lost(self, amount: float) -> None:
        """The call may have been billed and no count came back. Count all of it."""
        self._give_back(amount)
        if self._priced:
            self.spent += amount
