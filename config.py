"""Defaults for everything that can be tuned. Personal values (which camera, which apps count as games,
the gesture keystroke, engine thresholds) belong in settings.toml, which is not committed: copy
settings.example.toml and edit it. The loader is at the bottom of this file."""

import os
import tomllib
from pathlib import Path

BASE_DIR = Path(__file__).parent
# PERCH_DB points the agent and the API at another database (tests, experiments).
DB_PATH = Path(os.environ.get("PERCH_DB") or BASE_DIR / "perch.db")
THUMBS_DIR = BASE_DIR / "thumbnails"
THUMB_SIZE = (640, 360)
# Long enough to build the labeling UI and label frames; labeled thumbnails are kept regardless.
THUMB_RETENTION_DAYS = 30
PRUNE_INTERVAL_S = 3600

CHROME_APP = "Google Chrome"

# The exact name of the camera to open, as macOS lists it (`python check.py` prints the names). Nothing is
# opened until this is set, so the wrong camera (a main phone, the built-in one) is never used by mistake.
CAMERA_NAME = ""
# A short name for where the camera is and how it is aimed, recorded on every session. Answers depend on
# the view, so accuracy is reported per setup. Change it whenever the camera moves; "" uses CAMERA_NAME.
CAMERA_SETUP = ""
# Frame size to ask the camera for, [width, height]; None takes what it gives. USB cameras often start at
# 640x480 and need asking for 1920x1080.
CAMERA_SIZE = None
# Too dark to record: mean brightness (0-255) below this for DARK_HOLD_S. Nothing is sent or saved, and
# the session ends as "dark" after CAMERA_LOST_S, like a missing camera but without the reminders. On the
# first real data every usable frame was 56 or brighter and the one dark frame was 6. A webcam that raises
# its gain in the dark may need this higher.
DARK_LEVEL = 25
DARK_HOLD_S = 10
CAMERA_RETRY_S = 3
CAMERA_STALL_S = 5
# The camera gone for longer than this (awake time) ends the session; shorter dropouts stay inside it.
CAMERA_LOST_S = 120

TICK_S = 0.5
HEARTBEAT_S = 25
FAST_INTERVAL_S = 2.5
FAST_WINDOW_S = 30
# The fast window closes early once this many frames in a row agree with the live mode: nothing is changing,
# so the rest of the window would be spent re-confirming it (58% of the first 2,010 frames). 0 keeps the
# whole window. A frame that disagrees with the mode (a change under way) keeps the window open.
FAST_SETTLE_FRAMES = 2
IDLE_THRESHOLD_S = 60
# Flipping between apps would otherwise send a frame per switch (13 of the first 22 real observations).
# A switch inside this window still gets its frame, once the window has passed.
APP_CHANGE_MIN_S = 2.5
# While the live mode is away, an empty desk needs fewer heartbeats. Motion still triggers at full speed.
AWAY_HEARTBEAT_S = 45
# While the camera can't see the chair (engine framing check), frames say nothing: send one this often,
# only to notice when it can see again, and ignore motion.
# No heartbeat may reach the engine's reset_gap_s (120 s): a longer silence reads as the Mac asleep and
# that time goes untracked.
BLIND_HEARTBEAT_S = 90

# Optional daily cap on Jev input tokens (local day); None means no cap. 48_000_000 is about $2.
# Past BUDGET_SLOW_AT of the cap the sampler slows down; past the cap it sends heartbeats only.
DAILY_TOKEN_BUDGET = None
BUDGET_SLOW_AT = 0.8
BUDGET_SLOW_FACTOR = 3  # fast interval and heartbeat are multiplied by this when slowing
OVER_BUDGET_HEARTBEAT_S = 90  # also the longest any heartbeat gets while slowing

# A normal answer takes ~150 ms. A hung request blocks every other send, so give up early.
JEV_TIMEOUT_S = 3

# EXPERIMENT: no monitor mask. The change score uses the whole frame, so screen content can trigger motion.
MOTION_THRESHOLD = 8.0
CHANGE_THUMB_SIZE = (64, 48)

# Synthetic data for building the engine and dashboard before real logs exist (see fake.py).
FAKE_DB_PATH = BASE_DIR / "fake.db"

# App → meaning map for the mode engine. Trusted only while the Mac has recent input.
GAME_APPS = {"Steam"}
CODING_APPS = {"Cursor", "Code", "Xcode", "Terminal", "iTerm2", "Ghostty", "Warp"}
CODING_DOMAINS = {"github.com", "gitlab.com", "stackoverflow.com", "leetcode.com"}

# Where the menu bar app serves the dashboard (the built copy in dashboard/dist).
DASHBOARD_PORT = 8765

# Gestures (gestures.py). Off until hand tracking has been checked from the real camera angle.
GESTURES_ENABLED = False
# Gesture → action. Gestures: Closed_Fist, Open_Palm, Pointing_Up, Thumb_Down, Thumb_Up, Victory, ILoveYou.
# Actions: play_pause, next_track, previous_track, mic_mute, volume_up, volume_down, keystroke.
# Pointing_Up is a raised index finger. "keystroke" presses GESTURE_KEYSTROKE.
GESTURE_ACTIONS = {"Thumb_Up": "play_pause"}
GESTURE_HOLD_S = 0.5  # the pose must be held this long
GESTURE_COOLDOWN_S = 2.0  # and at least this long must pass between two actions
GESTURE_MIN_SCORE = 0.6
GESTURE_FPS = 8
# Part of the frame the recognizer looks at, as fractions (x0, y0, x1, y1); None for the whole frame.
GESTURE_REGION = None
# For the "keystroke" action: (key, modifiers), e.g. the Toggle Mute keybind set in a voice chat app.
GESTURE_KEYSTROKE = ("m", ["command", "shift"])

# Notifications when nothing is being recorded (lifecycle.Watchdog). They wait until the Mac is in use.
NOTIFICATIONS = True
ALERT_CAMERA_S = 120  # the camera missing for this long
ALERT_PAUSED_S = 3600  # paused "until I resume" for this long
ALERT_PERMISSION_S = 15  # camera access still not allowed this long after starting
ALERT_JEV_FAILURES = 10  # this many failed Jev calls in a row
ALERT_REPEAT_S = 3600  # remind again this often while the problem lasts...
ALERT_MAX_REPEATS = 2  # ...but only this many times: a problem nobody acts on is probably deliberate
ALERT_AT_MAC_IDLE_S = 120  # "in use" means keyboard or mouse input within this long

# Focus sessions (lifecycle.Focus). A nudge comes after this long off the computer (phone, eating, gaming)...
FOCUS_NUDGE_S = 90
FOCUS_AWAY_NUDGE_S = 300  # ...or this long with the chair empty
FOCUS_NUDGE_REPEAT_S = 180  # and again this often while it lasts
FOCUS_STALE_S = 90  # no nudges once the last answered frame is older than this (camera gone)
FOCUS_SOUND = "Glass"  # a sound from /System/Library/Sounds for nudges and the end; "" for silent
FOCUS_MINUTES = [25, 50, 90]  # the lengths offered in the menu, besides "until I stop"

# How many labels the Label page counts towards. About 300 pins accuracy down to roughly ±3.5 points.
LABEL_TARGET = 300

# Overrides for engine.Params, by field name (settings.toml: an [engine] table).
ENGINE: dict = {}


# ---- settings.toml ----

# PERCH_SETTINGS points at another settings file (tests use an empty one).
SETTINGS_PATH = Path(os.environ.get("PERCH_SETTINGS") or BASE_DIR / "settings.toml")
# Derived or internal values that a settings file can't change.
_FIXED = {"BASE_DIR", "DB_PATH", "THUMBS_DIR", "FAKE_DB_PATH", "SETTINGS_PATH", "SETTINGS_PROBLEMS"}
SETTINGS_PROBLEMS: list[str] = []


def _coerce(name: str, default, value):
    """A TOML value in the shape of the default it replaces. TOML has no sets or tuples, so lists stand in."""
    number = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool)
    if default is None:
        return value
    if isinstance(default, set) and isinstance(value, list):
        return set(value)
    if isinstance(default, tuple) and isinstance(value, list):
        return tuple(value)
    if number(default) and number(value):
        return value
    if not isinstance(value, type(default)):
        raise TypeError(f"{name.lower()} should be {type(default).__name__}, not {type(value).__name__}")
    return value


def load_settings(path: Path, into: dict) -> list[str]:
    """Applies a settings file over the defaults in `into` and returns what was wrong with it. A bad value
    is reported and skipped rather than stopping the app: the default stays in force."""
    if not path.is_file():
        return []
    try:
        with open(path, "rb") as f:
            data = tomllib.load(f)
    except (OSError, tomllib.TOMLDecodeError) as e:
        return [f"{path.name} could not be read: {e}"]
    problems = []
    for key, value in data.items():
        name = key.upper()
        if name in _FIXED or not name.isupper() or name.startswith("_") or name not in into:
            problems.append(f"{path.name}: unknown setting '{key}'")
            continue
        try:
            into[name] = _coerce(name, into[name], value)
        except TypeError as e:
            problems.append(f"{path.name}: {e}")
    return problems


SETTINGS_PROBLEMS = load_settings(SETTINGS_PATH, globals())
for _problem in SETTINGS_PROBLEMS:
    print(f"settings: {_problem}")
