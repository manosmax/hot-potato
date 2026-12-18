import numpy as np
import pytest

from hot_potato.game import Direction
from hot_potato.gestures import ThrowDetector


def stream(distance, duration, yaw=0.0, fps=30, wrist=16, up=0.0, body=0.0, vis=1.0, depth=0.0):
    """Throws seen when a wrist moves `distance` m to the player's left in `duration` s.

    yaw turns the whole person relative to the camera; body moves everything.
    """
    cos, sin = np.cos(yaw), np.sin(yaw)
    turn = np.array([[cos, 0, sin], [0, 1, 0], [-sin, 0, cos]])
    detector, seen = ThrowDetector(), []
    for frame in range(int(fps * (duration + 1))):
        t = frame / fps
        done = np.clip((t - 0.5) / duration, 0, 1)
        xyz = np.zeros((33, 3))
        xyz[11], xyz[12] = (0.17, -0.5, 0), (-0.17, -0.5, 0)
        xyz[15], xyz[16] = (0.2, -0.1, -0.2), (-0.2, -0.1, -0.2)
        xyz[wrist] += (distance * done, -up * done, 0)
        xyz += (body * done, 0, 0)
        visibility = np.ones(33)
        visibility[wrist] = vis
        seen_by_camera = xyz @ turn.T
        seen_by_camera[wrist, 2] -= depth * done  # error along the camera's line of sight
        result = detector.update(t, seen_by_camera, visibility)
        if result:
            seen.append(result)
    return seen


@pytest.mark.parametrize("wrist", [15, 16])
@pytest.mark.parametrize("yaw", [0, np.pi / 6, np.pi / 2, np.pi])  # facing, turned, side-on, back
@pytest.mark.parametrize("fps", [15, 30])
def test_quick_flick_is_seen_once_in_the_players_own_direction(wrist, yaw, fps):
    assert stream(0.5, 0.2, yaw, fps, wrist) == [Direction.LEFT]
    assert stream(-0.5, 0.2, yaw, fps, wrist) == [Direction.RIGHT]


def test_noisy_depth_does_not_hide_a_throw():
    # MediaPipe reported a 0.4 m depth jump during a purely sideways movement
    for yaw in (0, 0.25, -0.25):
        assert stream(-0.35, 0.2, yaw, depth=0.4) == [Direction.RIGHT]
        assert stream(0.35, 0.2, yaw, depth=0.4) == [Direction.LEFT]


@pytest.mark.parametrize("move", [
    dict(distance=0.5, duration=1.0),  # slow
    dict(distance=0.15, duration=0.1),  # too short
    dict(distance=0.3, duration=0.2, up=0.6),  # mostly raising the hand
    dict(distance=0.0, duration=0.2, body=0.5),  # whole body stepping sideways
    dict(distance=0.5, duration=0.2, vis=0.2),  # wrist hidden
])
def test_other_movements_are_not_throws(move):
    assert stream(**move) == []
