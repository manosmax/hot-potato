"""Finds out who wears which glove: buzz one at a time, ask who felt it, save it."""

import argparse
import re
import time
import tomllib
from collections.abc import Callable
from pathlib import Path

from .config import MAX_PLAYERS, MIN_PLAYERS, load
from .gloves import OFF, BlueZ, Glove, GloveError, frame
from .vibration import Pulse

BUZZ = Pulse(intensity=70, duration_ms=300)  # on the wrist, like the pulses in the game
BUZZES = 3


def buzz(bluez: BlueZ, address: str) -> None:
    try:
        for _ in range(BUZZES):
            bluez.write(address, frame(BUZZ))
            time.sleep(BUZZ.duration_ms / 1000)
            bluez.write(address, OFF)
            time.sleep(0.2)
    finally:
        bluez.write(address, OFF)


def match(gloves: list[Glove], names: list[str], buzz: Callable[[str], None],
          ask: Callable[[list[str]], str], say: Callable[[str], None] = print,
          ) -> list[str | None] | None:
    """Each player's glove address, or None if the user quits.

    `ask` gets the options to show and returns what the user typed.
    """
    matched: list[str | None] = [None] * len(names)
    for number, glove in enumerate(gloves, 1):
        if all(matched):
            break  # the rest are spares
        felt = False
        while not felt:
            say(f"Glove {number} of {len(gloves)}: {glove.name} {glove.address}")
            try:
                buzz(glove.address)
            except GloveError as error:
                say(f"Could not buzz it: {error}")
            while True:
                free = [f"{i} = {name}" for i, name in enumerate(names, 1)
                        if matched[i - 1] is None]
                answer = ask(["Who felt it?", *free, "s = spare", "Enter = buzz again",
                              "q = cancel"]).strip().lower()
                if answer == "q":
                    return None
                if answer == "":
                    break
                if answer == "s":
                    felt = True
                    break
                if answer.isdecimal() and 1 <= int(answer) <= len(names):
                    player = int(answer) - 1
                    if matched[player] is None:
                        matched[player] = glove.address
                        felt = True
                        break
                    say(f"{names[player]} already has a glove.")
                else:
                    say("Please choose one of the options.")
    return matched


def match_and_save(path: str | Path, names: list[str], ask: Callable[[list[str]], str],
                   say: Callable[[str], None] = print) -> bool:
    """The whole procedure, for the terminal and the game window. False if cancelled."""
    bluez = BlueZ()
    try:
        ready = []
        for glove in bluez.gloves():
            if not glove.connected:
                say(f"{glove.name} {glove.address}: not connected, skipped")
                continue
            ready.append(glove)
            try:
                say(f"{glove.name} {glove.address}: battery {bluez.battery(glove)}%")
            except GloveError:
                say(f"{glove.name} {glove.address}: battery unknown")
        if not ready:
            raise GloveError("No gloves connected. Switch them on and connect them in the "
                             "Bluetooth settings.")
        if len(ready) < len(names):
            say(f"Only {len(ready)} gloves for {len(names)} players!")
        say(f"Matching for {len(names)} players. Everyone put on one glove.")
        if ask(["Enter = start", "q = cancel"]).strip().lower() == "q":
            return False
        matched = match(ready, names, lambda address: buzz(bluez, address), ask, say)
    finally:
        bluez.close()
    if matched is None:
        return False
    path = Path(path)
    path.write_text(with_gloves(path.read_text(encoding="utf-8"), matched), encoding="utf-8")
    say("Saved:")
    for name, address in zip(names, matched):
        say(f"{name}: {address or 'no glove'}")
    return True


def with_gloves(text: str, gloves: list[str | None]) -> str:
    """config.toml's text with the gloves of the first players replaced.

    Players who are not taking part keep theirs, unless someone else has it now.
    """
    for player in tomllib.loads(text)["players"][len(gloves):]:
        glove = player.get("glove")
        gloves = [*gloves, None if glove in gloves else glove]
    lines, player, in_player = [], -1, False
    for line in text.splitlines(keepends=True):
        if line.lstrip().startswith("["):
            in_player = re.match(r"\s*\[\[\s*players\s*\]\]", line) is not None
            lines.append(line)
            if in_player:
                player += 1
                if player < len(gloves) and gloves[player]:
                    if not line.endswith("\n"):
                        lines.append("\n")
                    lines.append(f'glove = "{gloves[player]}"\n')
        elif not (in_player and re.match(r"\s*glove\s*=", line)):
            lines.append(line)
    result = "".join(lines)
    if [p.get("glove") for p in tomllib.loads(result)["players"]] != gloves:
        raise ValueError("could not update the players in the config file")
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description="Match each glove to the player wearing it")
    parser.add_argument("--config", default="config.toml")
    parser.add_argument("--players", type=int, choices=range(MIN_PLAYERS, MAX_PLAYERS + 1),
                        help="number of players (default: player_count in the config)")
    args = parser.parse_args()
    names = [p.name for p in load(args.config, args.players).players]
    try:
        saved = match_and_save(args.config, names, lambda options: input("  ".join(options) + ": "))
    except GloveError as error:
        raise SystemExit(str(error))
    except (KeyboardInterrupt, EOFError):
        print()
        saved = False
    if not saved:
        print("Nothing saved.")


if __name__ == "__main__":
    main()
