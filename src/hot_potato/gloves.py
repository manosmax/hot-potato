"""Drives bHaptics TactGloves directly over Bluetooth, through Linux's BlueZ.

No bHaptics Player is needed. The gloves must be paired with this computer once, in
the normal Bluetooth settings. The message format comes from the open-source
SenseShift project: one byte (0-100) per motor, and a motor runs until it is set to 0.
"""

import queue
import threading
import time
from dataclasses import dataclass

from jeepney import DBusAddress, DBusErrorResponse, MessageFlag, new_method_call
from jeepney.io.blocking import open_dbus_connection
from jeepney.wrappers import unwrap_msg

from .vibration import Pulse

MOTOR_UUID = "6e400002-b5a3-f393-e0a9-e50e24dcca9e"
BATTERY_UUID = "6e400008-b5a3-f393-e0a9-e50e24dcca9e"
DEVICE = "org.bluez.Device1"
CHARACTERISTIC = "org.bluez.GattCharacteristic1"

FRAME_SIZE = 20
WRIST = 5  # 0-4 are the fingertips, thumb first; 6 and 7 are in the palm
MOTORS = 8
OFF = bytes(FRAME_SIZE)
RETRY_S = 2.0


class GloveError(Exception):
    pass


def frame(pulse: Pulse) -> bytes:
    level = max(0, min(100, pulse.intensity))
    motors = range(MOTORS) if pulse.whole_hand else (WRIST,)
    return bytes(level if i in motors else 0 for i in range(FRAME_SIZE))


@dataclass(frozen=True)
class Glove:
    address: str
    name: str
    connected: bool
    path: str
    motor_path: str | None
    battery_path: str | None


class BlueZ:
    """The few Bluetooth calls the gloves need. Use from one thread at a time."""

    def __init__(self):
        try:
            self._bus = open_dbus_connection(bus="SYSTEM")
        except OSError as error:
            raise GloveError(f"cannot reach the Bluetooth service: {error}") from error
        self._motor_paths: dict[str, str] = {}

    def gloves(self) -> list[Glove]:
        """Every TactGlove paired with this computer, switched on or not."""
        (objects,) = self._call("/", "org.freedesktop.DBus.ObjectManager", "GetManagedObjects")
        found = []
        for path, interfaces in objects.items():
            device = {key: value for key, (_, value) in interfaces.get(DEVICE, {}).items()}
            if not device.get("Paired") or not device.get("Name", "").startswith("TactGlove"):
                continue
            characteristics = {
                other[CHARACTERISTIC]["UUID"][1]: child
                for child, other in objects.items()
                if child.startswith(path + "/") and CHARACTERISTIC in other
            }
            found.append(Glove(device["Address"], device["Name"], device["Connected"], path,
                               characteristics.get(MOTOR_UUID), characteristics.get(BATTERY_UUID)))
        return sorted(found, key=lambda glove: glove.address)

    def battery(self, glove: Glove) -> int | None:
        if glove.battery_path is None:
            return None
        (value,) = self._call(glove.battery_path, CHARACTERISTIC, "ReadValue", "a{sv}", ({},))
        return value[0] if value else None

    def write(self, address: str, data: bytes) -> None:
        if address not in self._motor_paths:
            glove = next((g for g in self.gloves() if g.address == address), None)
            if glove is None:
                raise GloveError("not paired with this computer")
            if not glove.connected or glove.motor_path is None:
                raise GloveError("not connected, is it switched on?")
            self._motor_paths[address] = glove.motor_path
        try:
            self._call(self._motor_paths[address], CHARACTERISTIC, "WriteValue", "aya{sv}",
                       (data, {"type": ("s", "command")}))
        except GloveError:
            del self._motor_paths[address]  # look it up again after a reconnect
            raise

    def request_connect(self, address: str) -> None:
        """Ask for a connection without waiting: it can take many seconds."""
        glove = next((g for g in self.gloves() if g.address == address), None)
        if glove is None or glove.connected:
            return
        message = new_method_call(DBusAddress(glove.path, "org.bluez", DEVICE), "Connect")
        message.header.flags |= MessageFlag.no_reply_expected
        try:
            self._bus.send(message)
        except OSError as error:
            raise GloveError(str(error)) from error

    def close(self) -> None:
        self._bus.close()

    def _call(self, path, interface, method, signature=None, body=()):
        message = new_method_call(DBusAddress(path, "org.bluez", interface), method,
                                  signature, body)
        try:
            return unwrap_msg(self._bus.send_and_get_reply(message, timeout=1.0))
        except DBusErrorResponse as error:
            raise GloveError(f"{error.name}: {error.data}") from error
        except OSError as error:  # includes timeouts and a lost D-Bus connection
            raise GloveError(str(error) or type(error).__name__) from error


class GloveHaptics:
    """One glove per player. Bluetooth runs on its own thread, so the game never waits."""

    def __init__(self, addresses: list[str | None], bluez: BlueZ | None = None):
        self._addresses = addresses
        self._bluez = bluez or BlueZ()
        self._commands: queue.SimpleQueue[tuple[str, bytes, float] | None] = queue.SimpleQueue()
        self._lost = {a: 0.0 for a in addresses if a}  # address -> time of the next attempt
        self._warned: set[str] = set()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def vibrate(self, player: int, pulse: Pulse) -> None:
        self._send(player, frame(pulse), pulse.duration_ms / 1000)

    def stop(self, player: int) -> None:
        self._send(player, OFF, 0.0)

    def close(self) -> None:
        self._commands.put(None)
        self._thread.join(timeout=5)
        self._bluez.close()

    def _send(self, player: int, data: bytes, duration_s: float) -> None:
        address = self._addresses[player]
        if address is not None:
            self._commands.put((address, data, duration_s))

    # --- worker thread ---

    def _run(self) -> None:
        stop_at: dict[str, float] = {}
        while True:
            now = time.monotonic()
            for address in [a for a, t in stop_at.items() if t <= now]:
                del stop_at[address]
                self._write(address, OFF)
            for address in [a for a, t in self._lost.items() if t <= now]:
                self._recover(address)

            wake = min([*stop_at.values(), *self._lost.values()], default=None)
            try:
                command = self._commands.get(
                    timeout=None if wake is None else max(0.0, wake - time.monotonic()))
            except queue.Empty:
                continue
            if command is None:
                break
            address, data, duration_s = command
            self._write(address, data)
            if data == OFF:
                stop_at.pop(address, None)
            else:
                stop_at[address] = time.monotonic() + duration_s
        for address in filter(None, self._addresses):  # never leave a motor running
            self._write(address, OFF)

    def _write(self, address: str, data: bytes) -> None:
        if address in self._lost:
            return
        try:
            self._bluez.write(address, data)
        except GloveError as error:  # a glove dropping out must not end the game
            self._lose(address, error)

    def _recover(self, address: str) -> None:
        try:
            self._bluez.write(address, OFF)
        except GloveError as error:
            self._lose(address, error)
            try:
                self._bluez.request_connect(address)
            except GloveError:
                pass  # tried again at the next attempt
        else:
            del self._lost[address]
            self._warned.discard(address)
            print(f"[gloves] {self._who(address)} ready", flush=True)

    def _lose(self, address: str, error: GloveError) -> None:
        self._lost[address] = time.monotonic() + RETRY_S
        if address not in self._warned:
            self._warned.add(address)
            print(f"[gloves] {self._who(address)}: {error} (still trying)", flush=True)

    def _who(self, address: str) -> str:
        return f"player {self._addresses.index(address) + 1}'s glove {address}"
