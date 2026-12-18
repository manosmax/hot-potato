"""Camera capture and MediaPipe pose tracking, on background threads.

Multi-person pose runs at only ~10-15 fps on a laptop CPU, too slow to catch a
0.2 s flick. So it is used just once, to locate the players. During a round only
the potato holder can throw, so only the holder's part of the image is analysed,
with the much faster single-person mode.
"""

import queue
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import cv2
import mediapipe as mp
import numpy as np
from mediapipe.tasks.python import BaseOptions, vision

from .config import Config
from .game import Direction
from .gestures import LEFT_SHOULDER, LEFT_WRIST, RIGHT_SHOULDER, RIGHT_WRIST, Move, ThrowDetector

CROP_MARGIN = 0.35  # extra room for swinging arms, as a fraction of the slot width


@dataclass(frozen=True)
class Throw:
    player: int
    direction: Direction
    move: Move


class Camera:
    """Keeps only the newest frame, so slow processing never builds up lag."""

    def __init__(self, source: int | str, width: int, height: int, fps: int):
        self._capture = cv2.VideoCapture(source)
        if not self._capture.isOpened():
            raise RuntimeError(f"cannot open camera {source!r}")
        self._is_file = isinstance(source, str) and Path(source).is_file()
        if self._is_file:
            fps = self._capture.get(cv2.CAP_PROP_FPS) or fps
        else:
            # MJPG: most webcams cannot do 720p at 30 fps uncompressed
            self._capture.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter.fourcc(*"MJPG"))
            self._capture.set(cv2.CAP_PROP_FRAME_WIDTH, width)
            self._capture.set(cv2.CAP_PROP_FRAME_HEIGHT, height)
            self._capture.set(cv2.CAP_PROP_FPS, fps)
            # With a single buffer the camera has nowhere to put every second frame: 15 fps
            self._capture.set(cv2.CAP_PROP_BUFFERSIZE, 2)
        self._frame_s = 1 / fps
        self._latest: tuple[int, float, np.ndarray] | None = None
        self._running = True
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _run(self) -> None:
        number = 0
        while self._running:
            ok, frame = self._capture.read()
            if not ok:
                if self._is_file:  # loop recordings
                    self._capture.set(cv2.CAP_PROP_POS_FRAMES, 0)
                time.sleep(0.01)
                continue
            number += 1
            self._latest = (number, time.monotonic(), frame)
            if self._is_file:
                time.sleep(self._frame_s)

    def latest(self) -> tuple[int, float, np.ndarray] | None:
        return self._latest

    def close(self) -> None:
        self._running = False
        self._thread.join(timeout=2)
        self._capture.release()


class PoseModel:
    def __init__(self, model_path: str, max_people: int):
        if not Path(model_path).is_file():
            raise FileNotFoundError(f"{model_path} is missing, see 'Setup' in README.md")
        self._landmarker = vision.PoseLandmarker.create_from_options(
            vision.PoseLandmarkerOptions(
                base_options=BaseOptions(model_asset_path=model_path),
                running_mode=vision.RunningMode.VIDEO,
                num_poses=max_people,
            )
        )
        self._last_ms = -1

    def detect(self, frame: np.ndarray, t: float):
        self._last_ms = max(self._last_ms + 1, int(t * 1000))  # must strictly increase
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
        return self._landmarker.detect_for_video(image, self._last_ms)

    def close(self) -> None:
        self._landmarker.close()


def split_into_slots(centres: list[float]) -> list[tuple[float, float]]:
    """Divide the image width between players, at the midpoints between neighbours."""
    centres = sorted(centres)
    middles = [(a + b) / 2 for a, b in zip(centres, centres[1:])]
    return list(zip([0.0, *middles], [*middles, 1.0]))


def crop_bounds(slot: tuple[float, float]) -> tuple[float, float]:
    margin = CROP_MARGIN * (slot[1] - slot[0])
    return max(0.0, slot[0] - margin), min(1.0, slot[1] + margin)


class VisionWorker:
    """Locates players when idle; watches the holder for throws during a round."""

    def __init__(self, config: Config):
        self._config = config
        self._n = len(config.players)
        sources = [p.camera for p in config.players]
        self.shared_camera = self._n > 1 and len(set(sources)) == 1
        v = config.vision
        self._cameras = {s: Camera(s, v.width, v.height, v.fps) for s in dict.fromkeys(sources)}

        self.throws: queue.SimpleQueue[Throw] = queue.SimpleQueue()
        self.error: Exception | None = None
        self.preview: np.ndarray | None = None  # latest annotated frame, mirrored
        self.fps = 0.0
        self.tracking = False  # is the watched player visible right now?
        self.move = Move()

        self._lock = threading.Lock()
        self._holder: int | None = None
        self._centres: list[float] = []
        self._slots = None if self.shared_camera else [(0.0, 1.0)] * self._n
        self._running = True
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    # --- called from the main thread ---

    @property
    def people_seen(self) -> int:
        return len(self._centres)

    @property
    def located(self) -> bool:
        return self._slots is not None

    def locate_players(self) -> bool:
        """Fix each player's place in the image. Needs everyone visible right now."""
        with self._lock:
            if self.shared_camera and len(self._centres) == self._n:
                self._slots = split_into_slots(self._centres)
            return self._slots is not None

    def forget_players(self) -> None:
        with self._lock:
            if self.shared_camera:
                self._slots = None

    def watch(self, player: int | None) -> None:
        with self._lock:
            self._holder = player

    def close(self) -> None:
        self._running = False
        self._thread.join(timeout=5)
        for camera in self._cameras.values():
            camera.close()

    # --- worker thread ---

    def _run(self) -> None:
        try:
            self._loop()
        except Exception as error:  # handed to the main thread, which re-raises it
            self.error = error

    def _loop(self) -> None:
        v, players = self._config.vision, self._config.players
        locate = PoseModel(v.locate_model, self._n) if self.shared_camera else None
        track = [PoseModel(v.track_model, 1) for _ in players]
        detector = ThrowDetector(self._config.gesture)
        previous_holder = None
        seen_frame = None
        while self._running:
            with self._lock:
                holder, slots = self._holder, self._slots
            if holder != previous_holder:
                # A throw must start after the potato arrives, not before.
                detector.reset()
                previous_holder = holder

            source = players[holder or 0].camera
            latest = self._cameras[source].latest()
            if latest is None or seen_frame == (source, latest[0]):
                time.sleep(0.002)
                continue
            seen_frame = (source, latest[0])
            _, t, frame = latest

            started = time.monotonic()
            if holder is not None and slots is not None:
                self._track(track[holder], detector, holder, slots[holder], frame, t)
            elif locate is not None and slots is None:
                self._locate(locate, frame, t)
            else:
                self.preview = cv2.flip(frame, 1)
                continue
            self.fps = 0.9 * self.fps + 0.1 / max(1e-3, time.monotonic() - started)

        for model in filter(None, [locate, *track]):
            model.close()

    def _locate(self, model: PoseModel, frame: np.ndarray, t: float) -> None:
        poses = model.detect(frame, t).pose_landmarks
        centres = sorted((p[LEFT_SHOULDER].x + p[RIGHT_SHOULDER].x) / 2 for p in poses)
        with self._lock:
            self._centres = centres
        view = cv2.flip(frame, 1)  # mirror first, so the names stay readable
        height, width = view.shape[:2]
        for player, x in zip(self._config.players, centres):
            (text_width, _), _ = cv2.getTextSize(player.name, cv2.FONT_HERSHEY_SIMPLEX, 1, 2)
            position = (int((1 - x) * width) - text_width // 2, height // 2)
            for thickness, colour in ((6, (0, 0, 0)), (2, (0, 255, 255))):
                cv2.putText(view, player.name, position, cv2.FONT_HERSHEY_SIMPLEX, 1,
                            colour, thickness)
        self.preview = view

    def _track(self, model, detector, player, slot, frame, t) -> None:
        height, width = frame.shape[:2]
        left, right = (int(x * width) for x in crop_bounds(slot))
        result = model.detect(np.ascontiguousarray(frame[:, left:right]), t)
        view = frame.copy()
        cv2.rectangle(view, (left, 0), (right - 1, height - 1), (0, 200, 255), 2)
        self.tracking, self.move = False, Move()
        if not result.pose_landmarks:
            self.preview = cv2.flip(view, 1)
            detector.reset()
            return

        pose = result.pose_landmarks[0]
        to_px = lambda p: (int(left + p.x * (right - left)), int(p.y * height))
        centre = (to_px(pose[LEFT_SHOULDER])[0] + to_px(pose[RIGHT_SHOULDER])[0]) / 2 / width
        if not slot[0] <= centre <= slot[1]:
            self.preview = cv2.flip(view, 1)
            detector.reset()  # the crop margin caught a neighbour, not the holder
            return
        for wrist in (LEFT_WRIST, RIGHT_WRIST):
            cv2.circle(view, to_px(pose[wrist]), 12, (0, 255, 0), 3)
        self.preview = cv2.flip(view, 1)

        world = result.pose_world_landmarks[0]
        xyz = np.array([(p.x, p.y, p.z) for p in world])
        visibility = np.array([p.visibility for p in world])
        direction = detector.update(t, xyz, visibility)
        self.tracking, self.move = True, detector.move
        if direction is not None:
            self.throws.put(Throw(player, direction, detector.move))
