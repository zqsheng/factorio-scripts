"""Deterministic bridge simulator for offline graph and context tests."""

from __future__ import annotations

from collections import deque

from .models import WorldObservation


class FakeFactorioBridge:
    """Return queued observations and advance simulated game ticks on waits."""

    def __init__(
        self, observations: list[WorldObservation] | tuple[WorldObservation, ...]
    ):
        if not observations:
            raise ValueError("at least one observation is required")
        self._observations = deque(observations)
        self._current = observations[0]
        self.waited_ticks = 0

    def observe(self) -> WorldObservation:
        if self._observations:
            self._current = self._observations.popleft()
        return self._current

    def wait(self, ticks: int) -> None:
        if ticks < 0:
            raise ValueError("ticks cannot be negative")
        self.waited_ticks += ticks
        self._current = self._current.model_copy(
            update={
                "tick": self._current.tick + ticks,
                "revision": self._current.revision + ticks,
            }
        )

    def push(self, observation: WorldObservation) -> None:
        self._observations.append(observation)
