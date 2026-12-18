"""Loads config.toml."""

import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from .game import GameConfig
from .gestures import GestureConfig
from .vibration import VibrationConfig

MIN_PLAYERS, MAX_PLAYERS = 2, 4


@dataclass(frozen=True)
class Player:
    name: str
    address: tuple[str, int] | None = None
    camera: int | str = 0  # device index, or a video file/stream URL
    glove: str | None = None  # Bluetooth address, set by hot-potato-gloves


@dataclass(frozen=True)
class VisionConfig:
    # Multi-person model finds the players once; single-person one tracks the holder.
    locate_model: str = "models/pose_landmarker_lite.task"
    track_model: str = "models/pose_landmarker_full.task"
    width: int = 1280
    height: int = 720
    fps: int = 30


@dataclass(frozen=True)
class Config:
    players: list[Player]
    game: GameConfig = field(default_factory=GameConfig)
    vibration: VibrationConfig = field(default_factory=VibrationConfig)
    gesture: GestureConfig = field(default_factory=GestureConfig)
    vision: VisionConfig = field(default_factory=VisionConfig)


def playable_counts(path: str | Path) -> list[int]:
    """The numbers of players this config file can be used with."""
    counts = []
    for count in range(MIN_PLAYERS, MAX_PLAYERS + 1):
        try:
            load(path, count)
        except ValueError:
            continue
        counts.append(count)
    return counts


def with_player_count(text: str, count: int) -> str:
    """config.toml's text with another player_count; all else stays as it is."""
    result, found = re.subn(r"(?m)^player_count\s*=\s*\d+", f"player_count = {count}", text,
                            count=1)
    if not found:
        result = f"player_count = {count}\n\n{text}"
    if tomllib.loads(result).get("player_count") != count:
        raise ValueError("could not update player_count in the config file")
    return result


def _address(text: str | None) -> tuple[str, int] | None:
    if not text:
        return None
    host, _, port = text.rpartition(":")
    if not host or not port.isdigit():
        raise ValueError(f"address must look like 192.168.1.20:5005, got {text!r}")
    return host, int(port)


def load(path: str | Path, player_count: int | None = None) -> Config:
    """player_count overrides the one in the file; without either, everyone plays."""
    with open(path, "rb") as file:
        raw = tomllib.load(file)
    players = [
        Player(p["name"], _address(p.get("address")), p.get("camera", 0), p.get("glove") or None)
        for p in raw["players"]
    ]
    if player_count is None:
        player_count = raw.get("player_count", len(players))
    if player_count not in range(MIN_PLAYERS, MAX_PLAYERS + 1):
        raise ValueError(f"the game is for {MIN_PLAYERS} to {MAX_PLAYERS} players, "
                         f"not {player_count}")
    if player_count > len(players):
        raise ValueError(f"{player_count} players wanted, but {path} lists only {len(players)}")
    players = players[:player_count]
    cameras = {p.camera for p in players}
    if len(cameras) not in (1, len(players)):
        raise ValueError("use either one camera for everyone or a different one per player")
    gloves = [p.glove for p in players if p.glove]
    if len(set(gloves)) != len(gloves):
        raise ValueError("two players have the same glove, run hot-potato-gloves again")
    return Config(
        players,
        GameConfig(**raw.get("game", {})),
        VibrationConfig(**raw.get("vibration", {})),
        GestureConfig(**raw.get("gesture", {})),
        VisionConfig(**raw.get("vision", {})),
    )
