# Hot Potato

**A haptic party game controlled by body movement.** Built as an interactive
technologies project with **MediaPipe pose tracking**, **OpenCV** webcam capture and
**vibrotactile feedback** on **bHaptics TactGloves** (Bluetooth LE) or smartwatches (UDP).

2 to 4 players stand in a circle. One of them holds an invisible, virtual potato.
They cannot see it, they **feel** it: their wrist vibrates in pulses that get stronger
and faster as the hidden fuse burns down. A quick sideways flick of the hand, picked up
by a webcam, **throws** the potato to the neighbour on that side. Whoever holds it when
it explodes loses the round.

The fuse length is random (20-60 s) and never shown, so the vibration is the only clue
to how dangerous the potato has become. The research question behind the game is
whether players can judge that danger through touch alone; every throw is logged so
this can be evaluated.

---

## Contents

1. [Equipment and libraries](#equipment-and-libraries)
2. [Quick start (no special hardware)](#quick-start-no-special-hardware)
3. [Playing with a webcam](#playing-with-a-webcam)
4. [Haptic devices](#haptic-devices)
5. [Controls and command-line options](#controls-and-command-line-options)
6. [Configuration](#configuration)
7. [How the system works](#how-the-system-works)
8. [Evaluation data](#evaluation-data)
9. [Tests](#tests)
10. [Troubleshooting](#troubleshooting)
11. [Project structure](#project-structure)

---

## Equipment and libraries

| | What | Used for | Required? |
| --- | --- | --- | --- |
| Hardware | Any computer (Linux, macOS or Windows) | runs the game | yes |
| | Webcam (built-in or USB; 720p at 30 fps recommended) | sees the players' throws | no: the keyboard can stand in |
| | [bHaptics TactGlove](https://www.bhaptics.com/) (one per player) | vibration on the wrist, whole hand on explosion | no, **Linux only** |
| | Smartwatch or phone running a small UDP listener | vibration on the wrist | no: a simulator is included |
| Software | [Python](https://www.python.org/) 3.11 or 3.12 | language | yes (installed automatically by uv) |
| | [uv](https://docs.astral.sh/uv/) | installs Python and the dependencies | recommended |
| | [MediaPipe](https://ai.google.dev/edge/mediapipe/solutions/vision/pose_landmarker) Pose Landmarker | 3D body landmarks from the camera image | yes |
| | [OpenCV](https://opencv.org/) | camera capture, game window, drawing | yes (comes with MediaPipe) |
| | [NumPy](https://numpy.org/) | gesture maths | yes (comes with MediaPipe) |
| | [jeepney](https://jeepney.readthedocs.io/) | talks to Linux Bluetooth (BlueZ) over D-Bus | only for the gloves |
| | [pytest](https://pytest.org/) | tests | only for development |

The game works at every level of equipment: keyboard only, then add a webcam, then add
vibration devices.

---

## Quick start (no special hardware)

This runs the whole game in a few minutes with only a keyboard. The vibrations are
printed in a second terminal instead of being felt.

### 1. Install uv

uv installs the right Python version and every dependency in an isolated folder, so
nothing on the system is changed.

- **Linux / macOS:** `curl -LsSf https://astral.sh/uv/install.sh | sh`
- **Windows (PowerShell):** `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"`

Open a new terminal afterwards so that the `uv` command is found.

### 2. Download and install

```sh
git clone https://github.com/manosmax/hot-potato.git
cd hot-potato
uv sync                                    # Python 3.12 + all dependencies into .venv/
uv run python scripts/download_models.py   # the two MediaPipe pose models (~15 MB)
```

### 3. Play with the keyboard

Open **two terminals** in the `hot-potato` folder.

**Terminal 1** pretends to be three smartwatches and prints every vibration it receives:

```sh
uv run hot-potato-watch 5005 5006 5007
```

**Terminal 2** starts the game without a camera, with the hidden information shown:

```sh
uv run hot-potato --no-camera --debug
```

In the game window, press **Space** to start a round. After a 3 second countdown one
player gets the potato. Press **A** / **D** to throw it left / right. Watch terminal 1:
the holder's pulses become stronger and closer together until the explosion
(a 100 % pulse of 1500 ms). Press **Space** for the next round, **Q** to quit.

Terminal 1 shows something like this (port = player, bar = intensity):

```
5005  ######                     25% 90 ms
5005  ######                     25% 90 ms
5005  -- stop --
5006  #######                    29% 90 ms
...
5007  ####################       83% 90 ms
5007  #########################  100% 1500 ms
```

---

## Playing with a webcam

### Test your movements first (one person)

```sh
uv run hot-potato --practice
```

Stand 2-3 m in front of the camera so that at least your upper body including both
shoulders is visible. Flick a hand quickly to your left or right, about the length of
a forearm. Each recognised throw shows `< LEFT` or `RIGHT >` on screen and is printed
in the terminal with its distance and speed. The line at the top shows your strongest
recent movement next to the thresholds a throw needs, which helps with tuning
(see [`[gesture]`](#gesture)).

"Left" and "right" are always **the player's own** left and right, even though the
picture on screen is mirrored.

### The full game

```sh
uv run hot-potato-watch 5005 5006 5007    # terminal 1, if no real vibration devices are used
uv run hot-potato                         # terminal 2
```

1. Players stand side by side in an arc facing the camera, with some space between
   them, and stay roughly in place during the game.
2. The window shows *Players in view: 2/3* and so on. Once everyone is visible, each
   player's name is drawn over them. `Player 1` is the person on the **right** of the
   (mirrored) screen, the next one to their left is `Player 2`, etc.
3. Press **Space**. The positions are now fixed and a 3 s countdown starts.
4. The holder throws with a hand movement. A throw to your left goes to the player on
   your left. With 2 players, either direction goes to the other player.
5. If players move to different spots, press **R** between rounds to locate them again.

Leave `--debug` off during real play: it shows the fuse and every pulse on screen,
which gives the game away.

### Single camera or one camera per player

- **One shared camera** (default, every player has the same `camera` in
  `config.toml`): players stand in an arc as described above.
- **One camera per player** (every player has a different `camera`): each camera
  films one person, so players can stand in a real circle. List the players
  **clockwise as seen from above**.

`camera` is a webcam index (`0` is the first webcam, `1` the second, ...) or the path
of a video file, which is played in a loop. That is handy for testing without
people.

---

## Haptic devices

Every vibration is sent to every kind of device configured for that player, so
watches and gloves can be combined.

### Smartwatch / phone over Wi-Fi (UDP)

Each player has an `address` (`host:port`) in `config.toml`. For every pulse the game
sends one JSON datagram to that address:

```json
{"seq": 7, "cmd": "vibrate", "intensity": 60, "duration_ms": 90}
{"seq": 8, "cmd": "stop"}
```

| Field | Meaning |
| --- | --- |
| `seq` | increasing message number (UDP may reorder or drop messages) |
| `cmd` | `vibrate`, or `stop` when the potato leaves this player |
| `intensity` | vibration strength, 0-100 |
| `duration_ms` | how long to vibrate |

Any device that can receive UDP and vibrate can be used: write a small app that
listens on a port and calls the vibration API. `hot-potato-watch` (in
`src/hot_potato/fake_watch.py`) is a 30-line reference implementation that prints
instead of vibrating. To use real watches, put their IP addresses and ports in
`config.toml`; the computer and the watches must be on the same network.

A player without an `address` simply gets no watch messages. An unreachable watch only
prints a warning, it never stops the game.

### bHaptics TactGloves over Bluetooth (Linux)

The gloves are driven directly through Linux's Bluetooth stack (BlueZ); the official
bHaptics Player software is **not** needed. Only the wrist motor pulses during the
game; for the explosion the whole hand vibrates.

1. Switch the gloves on and pair them once in the normal Bluetooth settings
   (they appear as `TactGlove ...`).
2. Everyone puts on one glove. Then run

   ```sh
   uv run hot-potato-gloves
   ```

   or press **G** between rounds in the game. Each glove buzzes three times in turn;
   type the number of the player who felt it (or `s` for a spare glove).
3. The result is saved as `glove = "..."` in `config.toml`. Repeat this only when
   people swap gloves.

A glove that disconnects is reconnected automatically in the background. Keep the
bHaptics Player closed on phones and other computers nearby, as it may take over the
gloves.

---

## Controls and command-line options

### Keys in the game window

| Key | Action |
| --- | --- |
| **Space** | start a round after a 3 s countdown (with one camera: once all players are in view) |
| **A** / **D** | throw left / right for the current holder (always works, also with a camera) |
| **R** | locate the players again, if they moved (cancels the countdown) |
| **2** / **3** / **4** | change the number of players, between rounds |
| **G** | match the gloves to the players, between rounds |
| **Q** or **Esc** | quit |

### Commands

| Command | What it does |
| --- | --- |
| `uv run hot-potato` | the game |
| `uv run hot-potato-watch PORT ...` | simulated watches, one per port |
| `uv run hot-potato-gloves` | match gloves to players (Linux) |
| `uv run python scripts/download_models.py` | download the pose models |
| `uv run pytest` | run the tests |

### Options of `hot-potato`

| Option | Effect |
| --- | --- |
| `--no-camera` | keyboard only, no webcam or pose models needed |
| `--no-devices` | send no vibrations at all |
| `--debug` | show the fuse progress, pose fps and each pulse on screen |
| `--practice` | one person in front of the camera: test and tune the throws |
| `--players N` | play with N (2-4) players this time, instead of `player_count` |
| `--config FILE` | use another configuration file (default `config.toml`) |

---

## Configuration

Everything that can be adjusted is in [`config.toml`](config.toml), with comments.
The game reads it at start-up and writes back only two things: `player_count`
(when 2/3/4 is pressed) and the glove addresses (after matching).

### Players

```toml
player_count = 3            # the first 3 players listed below take part

[[players]]
name = "Player 1"           # shown on screen and in the logs
address = "127.0.0.1:5005"  # watch (optional)
camera = 0                  # webcam index or video file
# glove = "AA:BB:CC:DD:EE:FF"  written by hot-potato-gloves (optional)
```

Either all players share one camera, or each has a different one.

### `[game]`

| Key | Default | Meaning |
| --- | --- | --- |
| `fuse_min_s`, `fuse_max_s` | 20, 60 | the fuse is a random length between these (seconds) |
| `start_delay_s` | 3 | countdown after Space |
| `pass_cooldown_s` | 1 | after a throw, the same player cannot throw again this soon |

### `[vibration]`

| Key | Default | Meaning |
| --- | --- | --- |
| `interval_start_s` → `interval_end_s` | 1.2 → 0.16 | time between pulses, fresh fuse → about to explode |
| `intensity_start` → `intensity_end` | 25 → 85 | pulse strength (0-100) over the same span |
| `pulse_ms` | 90 | length of each pulse |
| `explosion_intensity`, `explosion_ms` | 100, 1500 | the final "boom" |

### `[gesture]`

| Key | Default | Meaning |
| --- | --- | --- |
| `window_s` | 0.30 | a throw must happen within this time |
| `min_distance_m` | 0.28 | how far the wrist must move sideways (metres) |
| `min_speed_mps` | 1.5 | how fast (metres per second) |
| `min_visibility` | 0.5 | ignore landmarks MediaPipe is less sure about than this |

Throws not recognised? Lower `min_distance_m` / `min_speed_mps`. Throws recognised
that were not meant? Raise them. `--practice` shows the measured values.

---

## How the system works

### Data flow

```mermaid
flowchart LR
    CAM["Webcam(s)"] -->|frames| VIS["vision.py<br/>MediaPipe Pose<br/>(background thread)"]
    VIS -->|"3D wrist + shoulder<br/>landmarks"| GES["gestures.py<br/>ThrowDetector"]
    GES -->|"throw left / right"| APP["app.py<br/>main loop"]
    KEY["Keyboard"] -->|"A / D, Space ..."| APP
    APP <--> GAME["game.py<br/>rules, fuse, holder"]
    APP -->|"fuse progress 0..1"| VIB["vibration.py<br/>PulseTrain"]
    VIB -->|"pulse: strength, length"| HAP["haptics.py"]
    HAP -->|"JSON over UDP"| WATCH["Smartwatches /<br/>hot-potato-watch"]
    HAP --> GLV["gloves.py"]
    GLV -->|"Bluetooth LE<br/>(BlueZ, D-Bus)"| GLOVE["bHaptics<br/>TactGloves"]
    APP -->|events| LOG["eventlog.py<br/>logs/session-*.csv"]
```

The main loop repeats every few milliseconds. Each time it takes any throws the
camera thread has found, advances the game clock, sends a pulse if one is due, draws
the window and reads the keyboard. Camera capture, pose estimation and Bluetooth each
run on their own thread, so a slow device never freezes the game.

### Game rules (`game.py`)

Pure logic without camera, window or devices; time is passed in, which makes it fully
testable. Players are numbered clockwise as seen from above, everyone facing the
centre, so a throw to your **left** goes to player `i + 1` and a throw to your
**right** to player `i - 1` (wrapping around). Only the holder can throw, at most once
per `pass_cooldown_s`, and the loser of a round starts the next one.

### From fuse to vibration (`vibration.py`)

The fuse progress *p* (0 = just lit, 1 = explodes) sets each pulse:

- **strength** rises linearly: `25 + (85 - 25) · p` %
- **time between pulses** falls geometrically: `1.2 s · (0.16 / 1.2)^p`

The geometric curve makes the pulse rate rise by the same ratio every second, which
feels like a steady acceleration; a linear curve would feel calm for a long time and
then suddenly frantic. The highest regular strength stays at 85 % so the 100 %
explosion feels distinctly stronger. The new holder gets a pulse immediately, so they
feel the catch.

### Recognising a throw (`gestures.py`)

MediaPipe provides 33 body landmarks per person in **world coordinates** (metres,
centred on the hips). For each frame the detector:

1. Takes both wrists **relative to the midpoint of the shoulders**, so walking or
   swaying the whole body does not count as a throw.
2. Measures the movement **along the line from the right to the left shoulder**,
   i.e. the player's own left/right, independent of where the camera stands.
3. Reports a throw when, within the last 0.30 s, a wrist moved at least 0.28 m
   sideways, at least 1.5 m/s, and more sideways than up or down.

Depth (distance from the camera) estimated from a single camera is noisy and can jump
by 0.4 m during a fast movement. So when the player roughly faces the camera, only the
movement within the image plane is used, corrected for how far the body is turned.

### Making tracking fast enough (`vision.py`)

A flick of the hand lasts about 0.2 s, so it needs to be sampled at close to the
camera's 30 fps. Finding several people at once runs at only 10-15 fps on a laptop CPU.
The system therefore works in two stages:

1. **Before a round** the multi-person *lite* model finds everyone once, and the image
   is divided into one vertical strip per player.
2. **During a round** only the current holder can throw, so only the holder's strip
   (plus a margin for swinging arms) is analysed with the more accurate single-person
   *full* model, at about 30 fps. Pose detection that drifts onto a neighbour is
   ignored.

Each camera thread keeps only the newest frame, so a slow analysis step never builds
up a delay.

### Device layer (`haptics.py`, `gloves.py`)

All devices offer the same three operations: `vibrate(player, pulse)`, `stop(player)`
and `close()`. Watches receive JSON over UDP; gloves receive a 20-byte frame with one
strength value (0-100) per motor over Bluetooth LE, written through BlueZ's D-Bus
interface. A glove motor keeps running until it is set to 0, so a background thread
switches it off when each pulse ends. Adding another device type only needs a new
class with these three methods.

---

## Evaluation data

Every run writes `logs/session-YYYYMMDD-HHMMSS.csv` with one row per event:

| Column | Meaning |
| --- | --- |
| `time` | wall clock time |
| `round` | round number |
| `event` | `start`, `pass` or `explode` |
| `player` | who started, threw, or lost |
| `target` | who received the potato (`pass` only) |
| `elapsed_s` | seconds since the round started |
| `progress` | how much of the fuse had burned (0 to 1) |
| `fuse_s` | the round's hidden fuse length |

If players can sense the danger through vibration, they should hold the potato for
shorter times as `progress` rises. This can be compared with questionnaire answers
collected after playing.

---

## Tests

```sh
uv run pytest
```

51 tests cover the game rules, gesture recognition, the vibration schedule, the
event log, configuration handling and the glove protocol. They need no camera, no
Bluetooth and no network.

---

## Troubleshooting

| Problem | Solution |
| --- | --- |
| `cannot open camera 0` | Another program is using the webcam, or the index is wrong: try `camera = 1` in `config.toml`. On macOS, allow camera access for the terminal (System Settings → Privacy & Security → Camera). |
| `models/pose_landmarker_... is missing` | Run `uv run python scripts/download_models.py`. |
| *Players in view* stays below the number of players | Everyone's shoulders must be visible. Step back, add light, or leave more space between players. |
| Throws not recognised / recognised by accident | Use `--practice` and adjust `[gesture]` in `config.toml`. |
| Nothing appears in `hot-potato-watch` | Start it **before** the game, with the same ports as the `address` entries. |
| `cannot reach the Bluetooth service` | The gloves need Linux with BlueZ. On other systems leave out the `glove` entries. |
| Gloves not found | Pair and connect them in the Bluetooth settings first; close the bHaptics Player on other devices. |
| `uv: command not found` | Open a new terminal after installing uv. |

Without uv, a normal virtual environment also works (Python 3.11 or 3.12):

```sh
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -e . pytest
python scripts/download_models.py
hot-potato --no-camera --debug
```

---

## Project structure

```
hot-potato/
├── config.toml               players, devices and all tuning values
├── pyproject.toml            package metadata and dependencies
├── uv.lock                   exact dependency versions
├── scripts/
│   └── download_models.py    fetches the MediaPipe models into models/
├── src/hot_potato/
│   ├── app.py                main loop, window, keys, practice mode
│   ├── game.py               rules: holder, fuse, cooldown, explosion
│   ├── vibration.py          fuse progress → pulse strength and timing
│   ├── gestures.py           wrist landmarks → throw left / right
│   ├── vision.py             cameras and MediaPipe on background threads
│   ├── haptics.py            device interface, UDP watches
│   ├── gloves.py             bHaptics gloves over Bluetooth (BlueZ)
│   ├── match_gloves.py       finds out who wears which glove
│   ├── fake_watch.py         watch simulator for testing
│   ├── eventlog.py           CSV log for the evaluation
│   └── config.py             reads and checks config.toml
├── tests/                    pytest suite
├── models/                   pose models (downloaded, not in git)
└── logs/                     session logs (created when playing, not in git)
```
