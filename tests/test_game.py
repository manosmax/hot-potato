import random

import pytest

from hot_potato.game import Direction, Game, GameConfig, Phase

L, R = Direction.LEFT, Direction.RIGHT


def playing(holder=0, n=3, fuse=20.0):
    game = Game(n, GameConfig(fuse, fuse, 1.0))
    game.start_round(100.0, holder)
    return game


def test_left_goes_clockwise_right_goes_back_and_both_wrap():
    game = playing(holder=2)
    assert game.throw(2, L, 101).target == 0
    assert game.throw(0, R, 102).target == 2


def test_only_the_holder_can_throw():
    game = playing(holder=0)
    assert game.throw(1, L, 101) is None
    assert game.holder == 0


def test_cooldown_ignores_the_passer_but_not_the_receiver():
    game = playing(holder=0)
    assert game.throw(0, L, 101.0)
    assert game.throw(1, R, 101.3)  # receiver may return it straight away
    assert game.throw(0, L, 101.9) is None  # passer still cooling down
    assert game.throw(0, L, 102.0)


def test_explodes_once_on_the_holder_and_ignores_late_throws():
    game = playing(holder=1, fuse=10)
    assert game.update(109.9) is None
    assert game.throw(1, L, 110.0) is None
    event = game.update(110.0)
    assert (event.kind, event.player) == ("explode", 1)
    assert game.phase is Phase.EXPLODED
    assert game.update(111) is None


def test_passing_does_not_reset_the_fuse():
    game = playing(holder=0, fuse=10)
    game.throw(0, L, 105)
    assert game.progress(105) == pytest.approx(0.5)


def test_fuse_is_random_within_limits():
    game = Game(3, GameConfig(5, 8), random.Random(1))
    fuses = []
    for i in range(50):
        game.start_round(i * 100)
        fuses.append(game.fuse_s)
        game.update(i * 100 + 50)
    assert all(5 <= f <= 8 for f in fuses)
    assert max(fuses) - min(fuses) > 2
