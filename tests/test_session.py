import csv
import json
import socket

import pytest

from hot_potato import app
from hot_potato.app import Session
from hot_potato.config import Config, Player, load, playable_counts, with_player_count
from hot_potato.eventlog import EventLog
from hot_potato.game import Direction, Game, GameConfig
from hot_potato.haptics import UdpHaptics
from hot_potato.vibration import PulseTrain


class Recorder:
    def __init__(self):
        self.calls = []

    def vibrate(self, player, pulse):
        self.calls.append((player, pulse))

    def stop(self, player):
        self.calls.append((player, "stop"))

    def close(self): ...


def config():
    return Config([Player("A"), Player("B"), Player("C")], GameConfig(10, 10))


def test_pulses_get_stronger_and_closer_together():
    train = PulseTrain()
    steps = [i / 10 for i in range(11)]
    intervals = [train.interval(p) for p in steps]
    levels = [train.pulse(p).intensity for p in steps]
    assert intervals == sorted(intervals, reverse=True)
    assert levels == sorted(levels)
    assert min(intervals) * 1000 > train.config.pulse_ms  # pulses never merge
    assert train.explosion().intensity > max(levels)


def test_full_round_vibrates_only_the_holder_and_ends_with_the_explosion(tmp_path):
    recorder = Recorder()
    log = EventLog(tmp_path, ["A", "B", "C"])
    session = Session(config(), recorder, log)
    session.start(0.0)
    first = session.game.holder
    for step in range(1, 1001):
        now = step / 100
        if step == 400:
            session.tick(now)
            assert session.throw(first, Direction.LEFT, now)
            before = len(recorder.calls)
        session.tick(now)
        if step == 400:  # the receiver feels it immediately
            assert recorder.calls[before][0] == (first + 1) % 3
    log.close()

    second = (first + 1) % 3
    switch = recorder.calls.index((first, "stop"))
    assert {p for p, _ in recorder.calls[:switch]} == {first}
    assert {p for p, _ in recorder.calls[switch + 1:]} == {second}
    assert recorder.calls[-1] == (second, session.pulses.explosion())

    rows = list(csv.DictReader(open(log.path)))
    assert [r["event"] for r in rows] == ["start", "pass", "explode"]
    assert rows[1]["progress"] == "0.400"


def test_round_starts_three_seconds_after_space():
    recorder = Recorder()
    session = Session(config(), recorder)
    session.start_countdown(10.0)
    session.start_countdown(12.0)  # a second press changes nothing
    session.tick(12.9)
    assert session.game.holder is None and recorder.calls == []
    session.tick(13.0)
    assert session.game.holder is not None and session.starts_at is None
    assert len(recorder.calls) == 1  # the holder feels it at once


def test_cancelled_countdown_never_starts():
    session = Session(config(), Recorder())
    session.start_countdown(0.0)
    session.cancel_countdown()
    session.tick(5.0)
    assert session.game.holder is None


def test_udp_command_reaches_the_right_watch():
    watch = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    watch.bind(("127.0.0.1", 0))
    watch.settimeout(2)
    haptics = UdpHaptics([None, watch.getsockname()])
    haptics.vibrate(0, PulseTrain().pulse(0))  # no device: silently skipped
    haptics.vibrate(1, PulseTrain().explosion())
    message = json.loads(watch.recv(1024))
    assert message == {"seq": 1, "cmd": "vibrate", "intensity": 100, "duration_ms": 1500}
    haptics.close()
    watch.close()


def test_shipped_config_works_for_two_to_four_players():
    assert 2 <= len(load("config.toml").players) <= 4
    for count in (2, 3, 4):
        assert len(load("config.toml", count).players) == count
    for count in (0, 1, 5):
        with pytest.raises(ValueError, match="2 to 4"):
            load("config.toml", count)


def test_player_count_comes_from_the_file_unless_overridden(tmp_path):
    path = tmp_path / "config.toml"
    players = "".join(f'[[players]]\nname = "{n}"\n' for n in "ABC")
    path.write_text("player_count = 2\n" + players)
    assert [p.name for p in load(path).players] == ["A", "B"]
    assert len(load(path, 3).players) == 3
    with pytest.raises(ValueError, match="lists only 3"):
        load(path, 4)
    path.write_text(players)
    assert len(load(path).players) == 3


def test_only_possible_player_counts_are_offered(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text("".join(f'[[players]]\nname = "{n}"\n' for n in "ABC"))
    assert playable_counts(path) == [2, 3]


def test_saving_the_player_count_keeps_the_rest():
    text = 'player_count = 3  # note\n[[players]]\nname = "A"\n'
    assert with_player_count(text, 2) == text.replace("= 3", "= 2")
    assert with_player_count("[game]\n", 4).endswith("[game]\n")


def test_number_keys_change_the_players_but_not_during_a_round(tmp_path, monkeypatch):
    # Space starts at once; 4 is ignored during the round, then Q quits
    path = tmp_path / "config.toml"
    path.write_text("[game]\nstart_delay_s = 0\n"
                    + "".join(f'[[players]]\nname = "{n}"\n' for n in "ABCD"))
    keys = iter(["2", None, " ", None, "4", "a", "q"])  # None: the key wait while switching
    monkeypatch.setattr(app.cv2, "waitKey", lambda ms: ord(next(keys) or "\xff"))
    for name in ("imshow", "namedWindow", "destroyAllWindows"):
        monkeypatch.setattr(app.cv2, name, lambda *args: None)
    monkeypatch.setattr("sys.argv", ["hot-potato", "--config", str(path), "--no-camera",
                                     "--no-devices"])
    monkeypatch.chdir(tmp_path)
    app.main()
    assert next(keys, "done") == "done"
    assert len(load(path).players) == 2  # remembered
    (log,) = (tmp_path / "logs").glob("*.csv")  # the unused 4-player log is gone
    start, thrown = csv.DictReader(open(log))
    assert start["event"] == "start" and {thrown["player"], thrown["target"]} == {"A", "B"}


def test_with_two_players_both_directions_reach_the_other():
    game = Game(2, GameConfig(10, 10, 0))
    game.start_round(0.0, holder=0)
    assert game.throw(0, Direction.LEFT, 1.0).target == 1
    assert game.throw(1, Direction.LEFT, 2.0).target == 0
    assert game.throw(0, Direction.RIGHT, 3.0).target == 1
