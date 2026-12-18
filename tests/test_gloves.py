import time
import tomllib
from pathlib import Path

import pytest

from hot_potato import app
from hot_potato.config import load
from hot_potato.gloves import OFF, Glove, GloveError, GloveHaptics, frame
from hot_potato.match_gloves import match, with_gloves
from hot_potato.vibration import Pulse, PulseTrain

NAMES = ["Ann", "Bob", "Cat"]


def glove(address):
    return Glove(address, "TactGlove (L)", True, "/path", "/motor", None)


class FakeBlueZ:
    def __init__(self):
        self.writes = []
        self.missing = set()

    def write(self, address, data):
        if address in self.missing:
            raise GloveError("not connected")
        self.writes.append((address, data, time.monotonic()))

    def request_connect(self, address):
        self.missing.discard(address)

    def close(self): ...

    def sent(self, address):
        return [data for a, data, _ in self.writes if a == address]


def wait_for(condition, timeout=2.0):
    end = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < end, "timed out"
        time.sleep(0.005)


def test_frames_use_the_wrist_and_the_explosion_the_whole_hand():
    assert frame(Pulse(40, 90)) == bytes([0] * 5 + [40] + [0] * 14)
    assert frame(PulseTrain().explosion()) == bytes([100] * 8 + [0] * 12)


def test_pulse_reaches_only_the_holder_and_switches_itself_off():
    bluez = FakeBlueZ()
    haptics = GloveHaptics(["A", None, "C"], bluez)
    wait_for(lambda: len(bluez.writes) == 2)  # both checked at the start
    bluez.writes.clear()
    haptics.vibrate(1, Pulse(50, 50))  # no glove: skipped
    haptics.vibrate(2, Pulse(50, 50))
    wait_for(lambda: len(bluez.writes) == 2)
    (a, on, started), (b, off, ended) = bluez.writes
    assert a == b == "C" and on == frame(Pulse(50, 50)) and off == OFF
    assert 0.045 <= ended - started < 0.2
    haptics.close()


def test_closing_mid_explosion_stops_the_motors():
    bluez = FakeBlueZ()
    haptics = GloveHaptics(["A"], bluez)
    haptics.vibrate(0, PulseTrain().explosion())
    haptics.close()
    assert bluez.sent("A")[-2:] == [frame(PulseTrain().explosion()), OFF]


def test_lost_glove_does_not_disturb_the_others_and_comes_back(monkeypatch):
    monkeypatch.setattr("hot_potato.gloves.RETRY_S", 0.05)
    bluez = FakeBlueZ()
    bluez.missing.add("A")
    haptics = GloveHaptics(["A", "B"], bluez)
    haptics.vibrate(1, Pulse(50, 20))
    wait_for(lambda: frame(Pulse(50, 20)) in bluez.sent("B"))
    wait_for(lambda: bluez.sent("A") == [OFF])  # reconnected
    haptics.vibrate(0, Pulse(50, 20))
    wait_for(lambda: frame(Pulse(50, 20)) in bluez.sent("A"))
    haptics.close()


def run_match(answers, count=4):
    buzzed, answers = [], iter(answers)
    result = match([glove(f"G{i}") for i in range(1, count + 1)], NAMES, buzzed.append,
                   lambda options: next(answers))
    return result, buzzed


def test_match_with_a_spare_a_repeat_and_typos():
    # G1 to Bob after a second buzz; G2 spare; G3: Bob is taken, 9 is nobody, then Ann
    result, buzzed = run_match(["", "2", "s", "2", "9", "1", "3"])
    assert result == ["G3", "G1", "G4"]
    assert buzzed == ["G1", "G1", "G2", "G3", "G4"]


def test_match_stops_when_everyone_has_a_glove_and_q_cancels():
    assert run_match(["1", "2", "3"]) == (["G1", "G2", "G3"], ["G1", "G2", "G3"])
    assert run_match(["1", "q"])[0] is None


def saved_gloves(text):
    return [p.get("glove") for p in tomllib.loads(text)["players"]]


def test_saving_changes_only_the_glove_lines():
    text = Path("config.toml").read_text(encoding="utf-8")
    none = with_gloves(text, [None] * 4)
    saved = with_gloves(none, ["A", None, "C", "D"])
    assert saved_gloves(saved) == ["A", None, "C", "D"]
    assert with_gloves(saved, [None] * 4) == none


def test_players_not_taking_part_keep_their_glove_unless_it_was_reused():
    text = with_gloves(Path("config.toml").read_text(encoding="utf-8"), ["A", "B", "C", "D"])
    assert saved_gloves(with_gloves(text, ["B", "D"])) == ["B", "D", "C", None]


def test_two_players_cannot_share_a_glove(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text('[[players]]\nname="A"\nglove="X"\n[[players]]\nname="B"\nglove="X"\n')
    with pytest.raises(ValueError, match="same glove"):
        load(path)


def test_g_matches_the_gloves_for_the_players_chosen_in_the_game(tmp_path, monkeypatch):
    class FourGloves(FakeBlueZ):
        def gloves(self):
            return [glove(a) for a in ("G1", "G2", "G3", "G4")]

        def battery(self, glove):
            return 80

    path = tmp_path / "config.toml"
    path.write_text("player_count = 3\n"
                    + "".join(f'[[players]]\nname = "{n}"\n' for n in "ABCD"))
    # 4 players, G, start, G1 to B, x is ignored, G2 to A, G3 to D, G4 to C, back, quit
    typed = iter("4g\r2x143\rq")
    monkeypatch.setattr(app.cv2, "waitKey", lambda ms: 255 if ms == 1 else ord(next(typed)))
    for name in ("imshow", "namedWindow", "destroyAllWindows"):
        monkeypatch.setattr(app.cv2, name, lambda *args: None)
    monkeypatch.setattr("hot_potato.match_gloves.BlueZ", FourGloves)
    monkeypatch.setattr("hot_potato.gloves.BlueZ", FakeBlueZ)
    monkeypatch.setattr("hot_potato.match_gloves.time.sleep", lambda s: None)
    monkeypatch.setattr("sys.argv", ["hot-potato", "--config", str(path), "--no-camera"])
    monkeypatch.chdir(tmp_path)
    app.main()
    assert next(typed, "done") == "done"
    assert [p.glove for p in load(path).players] == ["G2", "G1", "G4", "G3"]
