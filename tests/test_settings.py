import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

import config

DEFAULTS = {"CAMERA_NAME": "", "GAME_APPS": {"Steam"}, "HEARTBEAT_S": 25, "MOTION_THRESHOLD": 8.0,
            "GESTURE_KEYSTROKE": ("m", ["command", "shift"]), "DAILY_TOKEN_BUDGET": None, "NOTIFICATIONS": True,
            "ENGINE": {}, "BASE_DIR": Path("/somewhere")}


def load(tmp_path, text):
    path = tmp_path / "settings.toml"
    path.write_text(text)
    into = dict(DEFAULTS)
    return into, config.load_settings(path, into)


def test_settings_override_defaults_in_the_shape_of_the_default(tmp_path):
    into, problems = load(tmp_path, """
camera_name = "Desk Camera"
game_apps = ["osu!", "Steam"]
heartbeat_s = 22.5
motion_threshold = 12
gesture_keystroke = ["d", ["command"]]
daily_token_budget = 48000000
notifications = false
[engine]
tau_s = 20
""")
    assert problems == []
    assert into["CAMERA_NAME"] == "Desk Camera" and into["GAME_APPS"] == {"osu!", "Steam"}
    assert into["HEARTBEAT_S"] == 22.5 and into["MOTION_THRESHOLD"] == 12
    assert into["GESTURE_KEYSTROKE"] == ("d", ["command"]) and into["DAILY_TOKEN_BUDGET"] == 48000000
    assert into["NOTIFICATIONS"] is False and into["ENGINE"] == {"tau_s": 20}


def test_bad_settings_are_reported_and_the_default_stays(tmp_path):
    into, problems = load(tmp_path, """
camera_name = 5
camra_name = "typo"
base_dir = "/tmp"
notifications = "yes"
""")
    assert len(problems) == 4
    assert into["CAMERA_NAME"] == "" and into["BASE_DIR"] == Path("/somewhere") and into["NOTIFICATIONS"] is True


def test_missing_or_broken_file(tmp_path):
    assert config.load_settings(tmp_path / "none.toml", dict(DEFAULTS)) == []
    into, problems = load(tmp_path, "camera_name = ")
    assert len(problems) == 1 and "could not be read" in problems[0] and into == DEFAULTS


def test_the_test_run_ignores_the_developers_own_settings():
    assert config.CAMERA_NAME == "" and config.SETTINGS_PROBLEMS == []
