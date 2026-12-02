"""Shared accounting for model attempts, cancellation and elapsed time."""

import math
from time import monotonic, sleep
from typing import Callable


class AgentError(Exception):
    """Carries a fixed diagnostic code, never a provider exception message."""


class RunBudget:
    def __init__(self, max_calls: int, timeout_s: float, *, clock=monotonic, sleeper=sleep):
        if (type(max_calls) is not int or max_calls < 1
                or type(timeout_s) not in (int, float)
                or not math.isfinite(timeout_s) or timeout_s <= 0):
            raise AgentError("invalid_budget")
        self.max_calls = max_calls
        self.attempts = 0
        self.clock = clock
        self.sleeper = sleeper
        self.started = clock()
        self.deadline = self.started + timeout_s

    def check(self, cancelled: Callable[[], bool]) -> float:
        try:
            requested = cancelled()
        except Exception:
            raise AgentError("cancellation_check_failed") from None
        if requested:
            raise AgentError("cancelled")
        remaining = self.deadline - self.clock()
        if remaining <= 0:
            raise AgentError("timeout")
        return remaining

    def reserve(self, cancelled: Callable[[], bool]) -> float:
        remaining = self.check(cancelled)
        if self.attempts >= self.max_calls:
            raise AgentError("max_calls_exceeded")
        self.attempts += 1
        return remaining

    def pause(self, duration: float, cancelled: Callable[[], bool]) -> None:
        until = self.clock() + duration
        while self.clock() < until:
            remaining = self.check(cancelled)
            self.sleeper(max(0.0, min(0.1, remaining, until - self.clock())))
        self.check(cancelled)

    def metrics(self) -> dict[str, float]:
        return {"model_attempts": float(self.attempts),
                "elapsed_s": max(0.0, self.clock() - self.started)}
