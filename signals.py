import subprocess
from urllib.parse import urlparse

from AppKit import NSWorkspace
from Quartz import (
    CGEventSourceSecondsSinceLastEventType,
    kCGAnyInputEventType,
    kCGEventSourceStateCombinedSessionState,
)

_CHROME_URL_SCRIPT = """
tell application "Google Chrome"
    if (count of windows) is 0 then return ""
    if mode of front window is "incognito" then return ""
    return URL of active tab of front window
end tell
"""


def frontmost_app() -> str | None:
    app = NSWorkspace.sharedWorkspace().frontmostApplication()
    return app.localizedName() if app else None


def idle_seconds() -> float:
    return CGEventSourceSecondsSinceLastEventType(kCGEventSourceStateCombinedSessionState, kCGAnyInputEventType)


def chrome_domain() -> str | None:
    try:
        out = subprocess.run(["osascript", "-e", _CHROME_URL_SCRIPT], capture_output=True, text=True, timeout=2)
    except subprocess.TimeoutExpired:
        return None
    host = urlparse(out.stdout.strip()).hostname
    return host.removeprefix("www.") if host else None


def notify(title: str, message: str, sound: str = "") -> None:
    """A macOS notification. Through osascript, because the menu bar app runs as a plain Python process
    inside Perch.app and has no bundle of its own to post notifications from. `sound` names a system sound."""
    script = ("on run argv\nif item 3 of argv is \"\" then\ndisplay notification (item 2 of argv) with title (item 1 of argv)\n"
              "else\ndisplay notification (item 2 of argv) with title (item 1 of argv) sound name (item 3 of argv)\n"
              "end if\nend run")
    try:
        subprocess.Popen(["osascript", "-e", script, title, message, sound],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        pass
