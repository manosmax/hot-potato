"""Hot Potato: main loop, keyboard controls and on-screen display."""

import argparse
import math
import queue
import time
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path

import cv2
import numpy as np

from .config import MAX_PLAYERS, MIN_PLAYERS, Config, load, playable_counts, with_player_count
from .eventlog import EventLog
from .game import Direction, Event, Game, Phase
from .gestures import Move
from .haptics import Haptics, HapticsGroup, NullHaptics, UdpHaptics
from .vibration import PulseTrain

WINDOW = "Hot Potato"
MATCH_GLOVES = "match gloves"
WHITE, RED, YELLOW = (255, 255, 255), (60, 60, 255), (0, 220, 255)


class Session:
    """Connects the game rules to the devices and the log. No camera or window."""

    def __init__(self, config: Config, haptics: Haptics, log: EventLog | None = None):
        self.config = config
        self.haptics = haptics
        self.log = log
        self.game = Game(len(config.players), config.game)
        self.pulses = PulseTrain(config.vibration)
        self.last_pulse_at = float("-inf")
        self.starts_at: float | None = None  # set while counting down to a round

    def start_countdown(self, now: float) -> None:
        if self.starts_at is None:  # pressing Space again does not restart it
            self.starts_at = now + self.config.game.start_delay_s

    def cancel_countdown(self) -> None:
        self.starts_at = None

    def start(self, now: float) -> None:
        self.starts_at = None
        loser = self.game.holder if self.game.phase is Phase.EXPLODED else None
        self._record(self.game.start_round(now, loser))
        self.pulses.restart()

    def throw(self, player: int, direction: Direction, now: float) -> bool:
        event = self.game.throw(player, direction, now)
        if event is None:
            return False
        self.haptics.stop(event.player)
        self.pulses.restart()
        self._record(event)
        return True

    def tick(self, now: float) -> None:
        if self.starts_at is not None and now >= self.starts_at:
            self.start(now)
        event = self.game.update(now)
        if event is not None:
            self.haptics.vibrate(event.player, self.pulses.explosion())
            self._record(event)
        elif self.game.phase is Phase.PLAYING:
            pulse = self.pulses.tick(now, self.game.progress(now))
            if pulse is not None:
                self.haptics.vibrate(self.game.holder, pulse)
                self.last_pulse_at = now

    def _record(self, event: Event) -> None:
        if self.log is not None:
            self.log.write(self.game.round, event, self.game.fuse_s)


def put_text(view, line: str, position: tuple[int, int], colour=WHITE, size=1.0) -> None:
    for thickness, c in ((5, (0, 0, 0)), (2, colour)):  # dark outline for contrast
        cv2.putText(view, line, position, cv2.FONT_HERSHEY_SIMPLEX, size, c, thickness)


def draw(session: Session, vision, now: float, debug: bool,
         counts: Sequence[int] = (), can_match: bool = False) -> np.ndarray:
    frame = None if vision is None else vision.preview
    view = np.zeros((720, 1280, 3), np.uint8) if frame is None else frame.copy()
    height, width = view.shape[:2]
    game, names = session.game, [p.name for p in session.config.players]

    def text(line: str, y: int, colour=WHITE, size=1.0):
        put_text(view, line, (20, y), colour, size)

    if session.starts_at is not None:
        text(f"Starting in {max(1, math.ceil(session.starts_at - now))}", 50, YELLOW, 1.3)
    elif game.phase is Phase.PLAYING:
        text(f"{names[game.holder]} has the potato", 50, YELLOW, 1.3)
        if debug and now - session.last_pulse_at < 0.09:
            cv2.circle(view, (width - 60, 60), 35, RED, -1)
    elif game.phase is Phase.EXPLODED:
        text(f"BOOM! {names[game.holder]} loses round {game.round}", 50, RED, 1.3)
    else:
        text(f"Ready: {len(names)} players", 50, WHITE, 1.3)

    if vision is not None and not vision.located:
        text(f"Players in view: {vision.people_seen}/{len(names)}", 100, YELLOW)
    if debug:
        line = f"fuse {game.progress(now):.0%} of {game.fuse_s:.1f}s"
        text(line if vision is None else f"{line}   pose {vision.fps:.0f} fps", 140, WHITE, 0.8)
    if game.phase is not Phase.PLAYING:
        setup = []
        if len(counts) > 1:
            setup.append(f"{'/'.join(map(str, counts))} change number of players")
        if can_match:
            setup.append("G match gloves")
        text("   ".join(setup), height - 55, WHITE, 0.7)
    text("SPACE start   A/D throw left/right   R relocate players   Q quit",
         height - 20, WHITE, 0.7)
    return view


def run(config: Config, haptics: Haptics, log: EventLog, use_camera: bool, debug: bool,
        counts: Sequence[int] = (), can_match: bool = False) -> int | str | None:
    """Play until the user quits (None), picks a number of players or MATCH_GLOVES."""
    session = Session(config, haptics, log)
    vision = None
    if use_camera:
        from .vision import VisionWorker  # slow import, not needed for --no-camera

        vision = VisionWorker(config)
    try:
        while True:
            if vision is not None:
                if vision.error is not None:
                    raise vision.error
                while True:
                    try:
                        throw = vision.throws.get_nowait()
                    except queue.Empty:
                        break
                    session.throw(throw.player, throw.direction, time.monotonic())

            session.tick(time.monotonic())
            playing = session.game.phase is Phase.PLAYING
            if vision is not None:
                vision.watch(session.game.holder if playing else None)

            cv2.imshow(WINDOW, draw(session, vision, time.monotonic(), debug, counts,
                                    can_match))
            key = cv2.waitKey(5) & 0xFF
            if key in (ord("q"), 27):
                return None
            if key == ord("g") and can_match and not playing:
                return MATCH_GLOVES
            count = key - ord("0")
            if not playing and count in counts and count != len(config.players):
                view = np.zeros((720, 1280, 3), np.uint8)
                put_text(view, f"Setting up for {count} players...", (20, 50), YELLOW, 1.3)
                cv2.imshow(WINDOW, view)
                cv2.waitKey(1)
                return count
            if key == ord(" ") and not playing:
                if vision is None or vision.locate_players():
                    session.start_countdown(time.monotonic())
            elif key == ord("r") and not playing and vision is not None:
                session.cancel_countdown()
                vision.forget_players()
            elif key in (ord("a"), ord("d")) and playing:
                direction = Direction.LEFT if key == ord("a") else Direction.RIGHT
                session.throw(session.game.holder, direction, time.monotonic())
    finally:
        if session.game.holder is not None and session.game.phase is Phase.PLAYING:
            haptics.stop(session.game.holder)
        if vision is not None:
            vision.close()


def practice(config: Config, player: int) -> None:
    """One person, no potato: check tracking and tune the throw thresholds."""
    from .vision import VisionWorker

    vision = VisionWorker(replace(config, players=[config.players[player]]))
    vision.watch(0)
    need = config.gesture
    counts = {Direction.LEFT: 0, Direction.RIGHT: 0}
    shown, last_throw_at = None, float("-inf")
    peak, peak_at = Move(), float("-inf")
    cv2.namedWindow(WINDOW, cv2.WINDOW_NORMAL)
    try:
        while True:
            if vision.error is not None:
                raise vision.error
            now = time.monotonic()
            # Hold the strongest recent movement on screen long enough to read it.
            move = vision.move
            if now - peak_at > 2.0 or abs(move.distance_m) > abs(peak.distance_m):
                peak, peak_at = move, now
            while not vision.throws.empty():
                throw = vision.throws.get()
                if now - last_throw_at < config.game.pass_cooldown_s:
                    continue  # same rule as in the game
                shown, last_throw_at = throw.direction, now
                counts[shown] += 1
                print(f"throw {shown.value:<5}  {abs(throw.move.distance_m):.2f} m  "
                      f"{throw.move.speed_mps:.1f} m/s", flush=True)

            frame = vision.preview
            view = np.zeros((720, 1280, 3), np.uint8) if frame is None else frame.copy()
            height, width = view.shape[:2]
            if frame is None:
                put_text(view, "Waiting for the camera...", (20, 50))
            elif vision.tracking:
                put_text(view, f"Tracking  {vision.fps:.0f} fps", (20, 50), (90, 230, 90))
            else:
                put_text(view, "Can't see you: show both shoulders", (20, 50), RED)
            put_text(view, f"strongest move {abs(peak.distance_m):.2f} m at {peak.speed_mps:.1f} m/s"
                     f"   (throw needs {need.min_distance_m:.2f} m at {need.min_speed_mps:.1f} m/s)",
                     (20, 95), WHITE, 0.8)
            put_text(view, f"left {counts[Direction.LEFT]}   right {counts[Direction.RIGHT]}"
                     "   Q quit", (20, height - 20), WHITE, 0.8)
            if shown is not None and now - last_throw_at < config.game.pass_cooldown_s:
                label = "< LEFT" if shown is Direction.LEFT else "RIGHT >"
                x = 40 if shown is Direction.LEFT else width - 400
                put_text(view, label, (x, height // 2), YELLOW, 3.0)

            cv2.imshow(WINDOW, view)
            if cv2.waitKey(5) & 0xFF in (ord("q"), 27):
                return
    finally:
        vision.close()
        cv2.destroyAllWindows()


def open_devices(config: Config) -> Haptics:
    watches = UdpHaptics([p.address for p in config.players])
    if not any(p.glove for p in config.players):
        return watches
    from .gloves import GloveHaptics  # needs Linux Bluetooth, so only when used

    for player in config.players:
        if player.glove is None:
            print(f"{player.name} has no glove: run hot-potato-gloves "
                  f"--players {len(config.players)}")

    return HapticsGroup([watches, GloveHaptics([p.glove for p in config.players])])


def main() -> None:
    parser = argparse.ArgumentParser(description="Hot Potato with pose tracking and haptics")
    parser.add_argument("--config", default="config.toml")
    parser.add_argument("--players", type=int, choices=range(MIN_PLAYERS, MAX_PLAYERS + 1),
                        help="number of players (default: player_count in the config)")
    parser.add_argument("--no-camera", action="store_true", help="throw with the keyboard only")
    parser.add_argument("--no-devices", action="store_true", help="do not send vibrations")
    parser.add_argument("--debug", action="store_true",
                        help="show fuse progress and pulses (spoils the game for players)")
    parser.add_argument("--practice", action="store_true",
                        help="one person in front of the camera: test tracking and throws")
    args = parser.parse_args()

    config = load(args.config, args.players)
    if args.practice:
        practice(config, player=0)
        return
    counts = playable_counts(args.config)
    cv2.namedWindow(WINDOW, cv2.WINDOW_NORMAL)
    try:
        while True:
            # Another number of players needs its own tracking, gloves and log.
            choice = play(config, args, counts)
            if choice is None:
                return
            count = len(config.players)
            if choice == MATCH_GLOVES:
                match_gloves_on_screen(args.config, config)
            else:
                count = choice
                path = Path(args.config)  # remembered, also for hot-potato-gloves
                path.write_text(with_player_count(path.read_text(encoding="utf-8"), count),
                                encoding="utf-8")
            config = load(args.config, count)
    finally:
        cv2.destroyAllWindows()


def match_gloves_on_screen(path: str, config: Config) -> None:
    """hot-potato-gloves, but in the game window and for the players chosen there."""
    from .gloves import GloveError
    from .match_gloves import match_and_save

    lines: list[str] = []

    def show(options: Sequence[str] = ()) -> None:
        view = np.zeros((720, 1280, 3), np.uint8)
        for i, line in enumerate([*lines, "", *options]):
            put_text(view, line, (20, 50 + 42 * i), WHITE if i < len(lines) else YELLOW, 0.9)
        cv2.imshow(WINDOW, view)

    def say(line: str) -> None:
        lines.append(line)
        show()
        cv2.waitKey(1)

    def ask(options: list[str]) -> str:
        show(options)
        allowed = {option[0] for option in options if option[1:3] == " ="}
        while True:
            key = cv2.waitKey(20) & 0xFF
            answer = {27: "q", 10: "", 13: ""}.get(key, chr(key).lower())
            if answer in allowed or answer == "":
                lines.clear()
                return answer

    try:
        if not match_and_save(path, [p.name for p in config.players], ask, say):
            return
    except GloveError as error:
        say(str(error))
    ask(["Enter = back to the game"])


def play(config: Config, args: argparse.Namespace, counts: Sequence[int]) -> int | str | None:
    haptics = NullHaptics() if args.no_devices else open_devices(config)
    log = EventLog("logs", [p.name for p in config.players])
    choice = None
    try:
        choice = run(config, haptics, log, not args.no_camera, args.debug, counts,
                     can_match=not args.no_devices)
        return choice
    finally:
        haptics.close()
        log.close()
        if choice is not None and log.empty:
            log.path.unlink()  # only the setup was changed
        else:
            print(f"events saved to {log.path}")


if __name__ == "__main__":
    main()
