"""Detects a quick sideways wrist movement from a stream of pose landmarks.

Works on MediaPipe *world* landmarks (metres, 3D). Wrist motion is measured
relative to the shoulders and projected on the player's own right-to-left
shoulder axis, so "left" means the player's left wherever the camera stands, and
walking or swaying does not count as a throw.
"""

from collections import deque
from dataclasses import dataclass

import numpy as np

from .game import Direction

LEFT_SHOULDER, RIGHT_SHOULDER, LEFT_WRIST, RIGHT_WRIST = 11, 12, 15, 16
FACING = 0.6  # |cos| of the shoulder angle: turned less than ~53 degrees from the camera


@dataclass(frozen=True)
class GestureConfig:
    window_s: float = 0.30  # a throw must happen within this time
    min_distance_m: float = 0.28
    min_speed_mps: float = 1.5
    min_visibility: float = 0.5


@dataclass(frozen=True)
class Move:
    """Strongest sideways wrist movement in the current window, throw or not."""

    distance_m: float = 0.0  # positive = towards the player's left
    speed_mps: float = 0.0


@dataclass(frozen=True)
class _Sample:
    t: float
    wrist: np.ndarray  # relative to the shoulder midpoint
    axis: np.ndarray  # unit vector pointing to the player's left

    def sideways_to(self, later: "_Sample") -> float:
        """Metres moved towards the player's left between this sample and a later one."""
        delta = later.wrist - self.wrist
        if abs(self.axis[0]) >= FACING:
            # Depth guessed from one camera can jump 0.4 m during a throw, so use
            # only image-plane motion, corrected for how far the player is turned.
            return float(delta[0] / self.axis[0])
        return float(delta @ self.axis)  # side-on: depth is all there is


class ThrowDetector:
    """One per player. Feed it every frame; returns a Direction when a throw is seen."""

    def __init__(self, config: GestureConfig = GestureConfig()):
        self.config = config
        self._history = {LEFT_WRIST: deque(), RIGHT_WRIST: deque()}
        self.move = Move()  # for display and tuning only

    def reset(self) -> None:
        for history in self._history.values():
            history.clear()

    def update(self, t: float, xyz: np.ndarray, visibility: np.ndarray) -> Direction | None:
        """xyz: (33, 3) world landmarks, visibility: (33,)."""
        c = self.config
        across = xyz[LEFT_SHOULDER] - xyz[RIGHT_SHOULDER]
        width = np.linalg.norm(across)
        self.move = Move()
        if width < 1e-3 or min(visibility[[LEFT_SHOULDER, RIGHT_SHOULDER]]) < c.min_visibility:
            self.reset()
            return None
        centre = (xyz[LEFT_SHOULDER] + xyz[RIGHT_SHOULDER]) / 2

        best = 0.0
        for wrist, history in self._history.items():
            if visibility[wrist] < c.min_visibility:
                history.clear()  # never measure across a gap
                continue
            history.append(_Sample(t, xyz[wrist] - centre, across / width))
            while t - history[0].t > c.window_s:
                history.popleft()
            self.move = max(self.move, self._strongest(history), key=lambda m: abs(m.distance_m))
            moved = self._throw_distance(history)
            if abs(moved) > abs(best):
                best = moved

        if best == 0.0:
            return None
        self.reset()
        return Direction.LEFT if best > 0 else Direction.RIGHT

    @staticmethod
    def _strongest(history: deque) -> Move:
        now = history[-1]
        moves = [(s.sideways_to(now), now.t - s.t) for s in list(history)[:-1]]
        if not moves:
            return Move()
        peak = max((d for d, _ in moves), key=abs)
        # Time only the movement itself, not the stillness before it.
        seconds = min(t for d, t in moves if d * peak > 0 and abs(d) >= 0.9 * abs(peak)) if peak else 1
        return Move(peak, abs(peak) / max(seconds, 1e-3))

    def _throw_distance(self, history: deque) -> float:
        """Signed metres moved to the player's left, or 0 if it is not a throw."""
        c = self.config
        now = history[-1]
        best = 0.0
        for start in list(history)[:-1]:
            # Uses the axis from the start of the move: throwing twists the shoulders.
            sideways = start.sideways_to(now)
            mostly_sideways = abs(sideways) > abs(now.wrist[1] - start.wrist[1])
            fast = abs(sideways) >= c.min_speed_mps * (now.t - start.t)
            if abs(sideways) >= c.min_distance_m and fast and mostly_sideways:
                if abs(sideways) > abs(best):
                    best = sideways
        return best
