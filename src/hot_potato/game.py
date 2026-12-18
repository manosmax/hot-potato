"""Central game state: who holds the potato, how long it has burned, when it explodes.

Pure logic. Time is always passed in (seconds, monotonic), so it can be tested
without cameras, devices or sleeping.
"""

import random
from dataclasses import dataclass
from enum import Enum


class Direction(Enum):
    """Direction from the throwing player's own point of view."""

    LEFT = "left"
    RIGHT = "right"


class Phase(Enum):
    IDLE = "idle"
    PLAYING = "playing"
    EXPLODED = "exploded"


@dataclass(frozen=True)
class GameConfig:
    fuse_min_s: float = 20.0
    fuse_max_s: float = 60.0
    pass_cooldown_s: float = 1.0
    start_delay_s: float = 3.0  # countdown between pressing Space and the round


@dataclass(frozen=True)
class Event:
    kind: str  # "start" | "pass" | "explode"
    player: int
    elapsed: float
    progress: float
    target: int | None = None


class Game:
    """Players are indexed clockwise as seen from above, everyone facing inwards.

    Your left-hand neighbour is then the next player clockwise, so a LEFT throw
    goes to index + 1 and a RIGHT throw to index - 1.
    """

    def __init__(self, n_players: int, config: GameConfig = GameConfig(), rng=None):
        if n_players < 2:
            raise ValueError("need at least 2 players")
        if not 0 < config.fuse_min_s <= config.fuse_max_s:
            raise ValueError("need 0 < fuse_min_s <= fuse_max_s")
        self.n_players = n_players
        self.config = config
        self.rng = rng or random.Random()
        self.phase = Phase.IDLE
        self.round = 0
        self.holder: int | None = None
        self.fuse_s = 0.0
        self._started_at = 0.0
        self._last_pass_at: dict[int, float] = {}

    def start_round(self, now: float, holder: int | None = None) -> Event:
        if self.phase is Phase.PLAYING:
            raise RuntimeError("round already running")
        self.round += 1
        self.phase = Phase.PLAYING
        self.holder = self.rng.randrange(self.n_players) if holder is None else holder
        self.fuse_s = self.rng.uniform(self.config.fuse_min_s, self.config.fuse_max_s)
        self._started_at = now
        self._last_pass_at.clear()
        return Event("start", self.holder, 0.0, 0.0)

    def elapsed(self, now: float) -> float:
        return now - self._started_at

    def progress(self, now: float) -> float:
        """Fraction of the fuse burned, 0..1. This is what drives the vibration."""
        if self.phase is Phase.IDLE:
            return 0.0
        return min(1.0, max(0.0, self.elapsed(now) / self.fuse_s))

    def throw(self, player: int, direction: Direction, now: float) -> Event | None:
        """Try to pass the potato. Returns None if the throw does not count."""
        if self.phase is not Phase.PLAYING or player != self.holder:
            return None
        if self.elapsed(now) >= self.fuse_s:
            return None  # too late: the next update() explodes it
        last = self._last_pass_at.get(player)
        if last is not None and now - last < self.config.pass_cooldown_s:
            return None
        self._last_pass_at[player] = now
        step = 1 if direction is Direction.LEFT else -1
        self.holder = (player + step) % self.n_players
        return Event("pass", player, self.elapsed(now), self.progress(now), self.holder)

    def update(self, now: float) -> Event | None:
        """Explode the potato when the fuse runs out. Call this often."""
        if self.phase is Phase.PLAYING and self.elapsed(now) >= self.fuse_s:
            self.phase = Phase.EXPLODED
            return Event("explode", self.holder, self.elapsed(now), 1.0)
        return None
