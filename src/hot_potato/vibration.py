"""Maps fuse progress to vibration pulses that get stronger and more frequent."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Pulse:
    intensity: int  # 0..100
    duration_ms: int
    whole_hand: bool = False  # gloves: every motor instead of only the wrist


@dataclass(frozen=True)
class VibrationConfig:
    # Calm (start of fuse) -> urgent (just before the explosion)
    interval_start_s: float = 1.2
    interval_end_s: float = 0.16
    intensity_start: int = 25
    intensity_end: int = 85  # leaves headroom so the explosion feels stronger
    pulse_ms: int = 90
    explosion_intensity: int = 100
    explosion_ms: int = 1500


class PulseTrain:
    """Decides when the current holder's next pulse is due."""

    def __init__(self, config: VibrationConfig = VibrationConfig()):
        self.config = config
        self._last: float | None = None

    def interval(self, progress: float) -> float:
        # Geometric interpolation: pulse *rate* rises by a constant ratio, which is
        # perceived as a steady acceleration (linear would feel sudden at the end).
        c = self.config
        return c.interval_start_s * (c.interval_end_s / c.interval_start_s) ** progress

    def pulse(self, progress: float) -> Pulse:
        c = self.config
        level = c.intensity_start + (c.intensity_end - c.intensity_start) * progress
        return Pulse(round(level), c.pulse_ms)

    def restart(self) -> None:
        """Make the next tick fire at once, so a new holder feels the catch."""
        self._last = None

    def tick(self, now: float, progress: float) -> Pulse | None:
        if self._last is not None and now - self._last < self.interval(progress):
            return None
        self._last = now
        return self.pulse(progress)

    def explosion(self) -> Pulse:
        return Pulse(self.config.explosion_intensity, self.config.explosion_ms, whole_hand=True)
