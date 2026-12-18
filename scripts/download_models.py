"""Downloads the two MediaPipe pose models into models/. Works on Linux, macOS and Windows.

    uv run python scripts/download_models.py
"""

import urllib.request
from pathlib import Path

BASE = "https://storage.googleapis.com/mediapipe-models/pose_landmarker"
MODELS = ["pose_landmarker_lite", "pose_landmarker_full"]


def main() -> None:
    folder = Path(__file__).resolve().parent.parent / "models"
    folder.mkdir(exist_ok=True)
    for name in MODELS:
        target = folder / f"{name}.task"
        if target.is_file() and target.stat().st_size > 0:
            print(f"{target.name} already there")
            continue
        url = f"{BASE}/{name}/float16/latest/{name}.task"
        print(f"downloading {url}")
        partial = target.with_suffix(".part")
        urllib.request.urlretrieve(url, partial)
        partial.replace(target)
        print(f"  saved {target} ({target.stat().st_size / 1e6:.1f} MB)")


if __name__ == "__main__":
    main()
