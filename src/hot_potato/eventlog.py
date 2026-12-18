"""Writes every game event to a CSV file for the evaluation."""

import csv
from datetime import datetime
from pathlib import Path

from .game import Event

COLUMNS = ["time", "round", "event", "player", "target", "elapsed_s", "progress", "fuse_s"]


class EventLog:
    def __init__(self, folder: str | Path, names: list[str]):
        Path(folder).mkdir(parents=True, exist_ok=True)
        self.path = Path(folder) / f"session-{datetime.now():%Y%m%d-%H%M%S}.csv"
        self.empty = True
        self._names = names
        self._file = open(self.path, "w", newline="")
        self._writer = csv.writer(self._file)
        self._writer.writerow(COLUMNS)

    def write(self, round_number: int, event: Event, fuse_s: float) -> None:
        self.empty = False
        target = "" if event.target is None else self._names[event.target]
        self._writer.writerow([
            datetime.now().isoformat(timespec="milliseconds"), round_number, event.kind,
            self._names[event.player], target,
            f"{event.elapsed:.3f}", f"{event.progress:.3f}", f"{fuse_s:.3f}",
        ])
        self._file.flush()  # keep the data even if the program is killed

    def close(self) -> None:
        self._file.close()
