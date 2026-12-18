"""Sends vibration commands to the players' devices.

Watches get JSON over UDP, with the wire format only in `UdpHaptics._encode`.
bHaptics gloves are in `gloves.py`. Any other device needs a class with the same
three methods.
"""

import json
import socket
from typing import Protocol

from .vibration import Pulse


class Haptics(Protocol):
    def vibrate(self, player: int, pulse: Pulse) -> None: ...
    def stop(self, player: int) -> None: ...
    def close(self) -> None: ...


class NullHaptics:
    """No devices: play with the on-screen indicator only."""

    def vibrate(self, player: int, pulse: Pulse) -> None: ...
    def stop(self, player: int) -> None: ...
    def close(self) -> None: ...


class HapticsGroup:
    """Sends every command to several kinds of device."""

    def __init__(self, members: list[Haptics]):
        self._members = members

    def vibrate(self, player: int, pulse: Pulse) -> None:
        for member in self._members:
            member.vibrate(player, pulse)

    def stop(self, player: int) -> None:
        for member in self._members:
            member.stop(player)

    def close(self) -> None:
        for member in self._members:
            member.close()


class UdpHaptics:
    """One JSON datagram per command, sent to each player's own address."""

    def __init__(self, addresses: list[tuple[str, int] | None]):
        self._addresses = addresses
        self._socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._seq = 0
        self._warned: set[int] = set()

    def vibrate(self, player: int, pulse: Pulse) -> None:
        self._send(player, {"cmd": "vibrate", "intensity": pulse.intensity,
                            "duration_ms": pulse.duration_ms})

    def stop(self, player: int) -> None:
        self._send(player, {"cmd": "stop"})

    def close(self) -> None:
        self._socket.close()

    def _encode(self, message: dict) -> bytes:
        return json.dumps(message).encode()

    def _send(self, player: int, message: dict) -> None:
        address = self._addresses[player]
        if address is None:
            return
        self._seq += 1
        try:
            self._socket.sendto(self._encode({"seq": self._seq, **message}), address)
        except OSError as error:  # a watch dropping off Wi-Fi must not end the game
            if player not in self._warned:
                self._warned.add(player)
                print(f"[haptics] cannot reach player {player + 1} at {address}: {error}")
