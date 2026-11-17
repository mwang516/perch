"""Setup check: what Perch needs before it can record, and what is still missing.

    python check.py

Exits with status 1 when something required is missing. Nothing is changed and nothing is sent anywhere.
"""

import os
import subprocess
import sys
from dataclasses import fields
from pathlib import Path

from dotenv import dotenv_values

import config

LAUNCHD_LABEL = "com.perch.agent"


def checks() -> list[tuple[str, str, str]]:
    """(level, what, detail) rows; level is "ok", "missing" (required) or "note" (optional)."""
    out = []

    def add(ok: bool, what: str, good: str, bad: str, required: bool = True) -> None:
        out.append(("ok" if ok else "missing" if required else "note", what, good if ok else bad))

    path = config.SETTINGS_PATH
    add(path.is_file(), "Settings file", str(path),
        f"none at {path}. Copy settings.example.toml to settings.toml and set camera_name.")
    for problem in config.SETTINGS_PROBLEMS:
        out.append(("missing", "Settings file", problem))
    from engine import Params

    known = {f.name for f in fields(Params)}
    for name in sorted(set(config.ENGINE) - known):
        out.append(("missing", "Settings file", f"[engine] has no threshold called '{name}'"))

    from camera import authorized, list_cameras

    names = list_cameras()
    seen = ", ".join(f'"{n}"' for n in names) or "none"
    if not config.CAMERA_NAME:
        add(False, "Camera", "", f"camera_name is not set. Cameras visible now: {seen}")
    else:
        add(config.CAMERA_NAME in names, "Camera", f'"{config.CAMERA_NAME}" is connected',
            f'"{config.CAMERA_NAME}" is not connected right now. Visible: {seen}', required=False)
    add(authorized(), "Camera access", "allowed for the app running this check",
        "not allowed for the app running this check (System Settings > Privacy & Security > Camera). "
        "Perch.app asks for its own access the first time it starts.", required=False)

    key = os.environ.get("TYPESAFE_API_KEY") or dotenv_values(config.BASE_DIR / ".env").get("TYPESAFE_API_KEY")
    add(bool(key), "Jev API key", "TYPESAFE_API_KEY is set",
        f"TYPESAFE_API_KEY is not set. Put TYPESAFE_API_KEY=... in {config.BASE_DIR / '.env'}")

    add((config.BASE_DIR / "dashboard" / "dist" / "index.html").is_file(), "Dashboard", "built",
        "not built. Run: npm --prefix dashboard install && npm --prefix dashboard run build", required=False)

    installed = subprocess.run(["launchctl", "print", f"gui/{os.getuid()}/{LAUNCHD_LABEL}"],
                               capture_output=True).returncode == 0
    add(installed, "Menu bar app", "installed, starts at login",
        "not installed. Run alwayson/install.sh for the menu bar app, or `python desk.py` in a terminal.",
        required=False)

    if config.GESTURES_ENABLED:
        import gestures

        add(Path(gestures.MODEL_PATH).is_file(), "Gestures", f"on: {config.GESTURE_ACTIONS}",
            "on, but the hand model is missing. Run: python gestures.py --download")
    else:
        out.append(("ok", "Gestures", "off"))
    return out


def main() -> int:
    rows = checks()
    mark = {"ok": "ok     ", "missing": "MISSING", "note": "note   "}
    for level, what, detail in rows:
        print(f"{mark[level]}  {what:14} {detail}")
    missing = sum(level == "missing" for level, _, _ in rows)
    print()
    print("Ready to record." if not missing else f"{missing} thing(s) to fix before Perch can record.")
    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main())
